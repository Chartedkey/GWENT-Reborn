#nullable disable
using System.Collections;
using System.IO;
using System.Reflection;
using System.Text;

// Runs only in the first, pre-authentication Unity session selected by the
// Windows runtime. The launcher owns registration and persistent identity.
internal static class FirstLogin
{
    private const BindingFlags Members = BindingFlags.Public | BindingFlags.NonPublic |
        BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
    private static string s_Request;
    private static string s_Diagnostics;
    private static object s_Logger;
    private static Type s_ManagerType;
    private static Type s_UnityObject;
    private static MethodInfo s_UnityAlive;
    private static bool s_Russian;
    private static bool s_Started;
    private static bool s_Finished;
    private static bool s_Visible;
    private static DateTime s_Deadline;
    private static string s_Stage;
    private static object s_Popup;

    internal static void Install(object harmony, object logger)
    {
        s_Request = Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE");
        if (string.IsNullOrEmpty(s_Request))
            return;

        s_Logger = logger;
        s_Diagnostics = Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_DIAGNOSTICS");
        s_Russian = Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_LANGUAGE") == "ru";
        s_Deadline = DateTime.UtcNow.AddSeconds(90);
        var component = "Assembly-CSharp / UnityEngine.CoreModule";
        try
        {
            Stage("resolve-client");
            var connect = Type.GetType("GwentUnity.AppLogin.Connect, Assembly-CSharp", true);
            var engagement = connect.Assembly.GetType("GwentUnity.AppLogin.UserEngagement", true);
            var control = connect.Assembly.GetType("CrimsonUI.PopupControl", true);
            s_ManagerType = connect.Assembly.GetType("GwentUnity.GwentUIManager", true);
            s_UnityObject = Type.GetType("UnityEngine.Object, UnityEngine.CoreModule", true);
            s_UnityAlive = s_UnityObject.GetMethod("op_Implicit", Members, null, new[] { s_UnityObject }, null);
            if (s_UnityAlive == null)
                throw new MissingMethodException(s_UnityObject.FullName, "op_Implicit");
            component = "GwentUnity.AppLogin.Connect.StartLogin()";
            Patch(harmony, Method(connect, "StartLogin", 0), "BlockLogin", null);
            component = "GwentUnity.AppLogin.UserEngagement.OnEnterState(Int32)";
            Patch(harmony, Method(engagement, "OnEnterState", 1), null, "BeginWelcome");
            component = "CrimsonUI.PopupControl.HandleDialogResult(EResult)";
            Patch(harmony, Method(control, "HandleDialogResult", 1), "ValidateResult", "FinishResult");
            component = "CrimsonUI.PopupControl.HandleVisible()";
            Patch(harmony, Method(control, "HandleVisible", 0), null, "PopupVisible");
            component = "CrimsonUI.PopupControl.UpdateButtonPanel()";
            Patch(harmony, Method(control, "UpdateButtonPanel", 0), null, "LabelButtons");
            Stage("wait-login-screen");
        }
        catch (Exception error)
        {
            Fail(component, error);
        }
    }

    private static void Patch(object harmony, MethodInfo target, string prefix, string postfix)
    {
        var type = harmony.GetType();
        var hookType = type.Assembly.GetType("HarmonyLib.HarmonyMethod", true);
        Method(type, "Patch", 5).Invoke(harmony, new object[] { target,
            prefix == null ? null : Activator.CreateInstance(hookType, new object[] { Method(typeof(FirstLogin), prefix, -1) }),
            postfix == null ? null : Activator.CreateInstance(hookType, new object[] { Method(typeof(FirstLogin), postfix, -1) }),
            null, null });
    }

    private static void BeginWelcome()
    {
        if (s_Started || s_Finished)
            return;
        s_Started = true;
        Stage("wait-popup-manager");
    }

    private static bool BlockLogin()
    {
        BeginWelcome();
        return false;
    }

    internal static void Update()
    {
        if (s_Request == null || s_Finished || s_Visible)
            return;
        var component = "CrimsonUI.PopupPanel";
        try
        {
            if (DateTime.UtcNow >= s_Deadline)
                throw new TimeoutException("The native welcome dialog did not become visible.");
            if (!s_Started || s_Popup != null)
                return;
            component = "GwentUnity.GwentUIManager.Instance";
            // The original manager hides the static Instance property of
            // CrimsonUIManager with a different return type.
            var manager = Property(s_ManagerType, "Instance").GetValue(null, null);
            if (!Alive(manager))
                return;
            component = "GwentUnity.GwentUIManager.PopupManager";
            var panel = Property(s_ManagerType, "PopupManager").GetValue(manager, null);
            if (!Alive(panel))
                return;
            component = "CrimsonUI.PopupPanel.m_Control";
            var control = Get(panel, "m_Control");
            if (!Alive(control))
            {
                Stage("wait-popup-control");
                return;
            }
            component = "CrimsonUI.PopupControl.m_InputFieldControl";
            if (!Alive(Get(control, "m_InputFieldControl")) || Get(control, "m_Bindings") == null)
            {
                Stage("wait-input-control");
                return;
            }

            component = "CrimsonUI.InputFieldPopupData";
            var data = Activator.CreateInstance(s_ManagerType.Assembly.GetType(component, true));
            Set(data, "title", T("Добро пожаловать в GWENT", "Welcome to GWENT"));
            Set(data, "titleIsLocKey", false);
            Set(data, "message", T("Введите никнейм для локального профиля.", "Enter a nickname for your local profile."));
            Set(data, "messageIsLocKey", false);
            Set(data, "InitialText", "");
            Set(data, "isUber", true);
            var results = (IList)Get(data, "ValidResults");
            results.Add(Result(data, "Accept"));
            results.Add(Result(data, "Cancel"));
            s_Popup = data;
            component = "CrimsonUI.PopupPanel.ShowPopupGeneric(PopupData)";
            Stage("submit-popup");
            Method(panel.GetType(), "ShowPopupGeneric", 1).Invoke(panel, new[] { data });
        }
        catch (Exception error)
        {
            Fail(component, error);
        }
    }

    private static bool Alive(object instance) => instance != null &&
        (!s_UnityObject.IsInstanceOfType(instance) || (bool)s_UnityAlive.Invoke(null, new[] { instance }));

    private static void PopupVisible(object __instance)
    {
        try
        {
            if (IsWelcome(__instance) && !s_Finished)
            {
                s_Visible = true;
                Stage("popup-visible");
            }
        }
        catch (Exception error)
        {
            Fail("CrimsonUI.PopupControl.HandleVisible()", error);
        }
    }

    private static void LabelButtons(object __instance)
    {
        try
        {
            if (!IsWelcome(__instance))
                return;
            var bindings = (IDictionary)Get(__instance, "m_Bindings");
            Label(bindings, "Accept", T("Создать профиль", "Create profile"));
            Label(bindings, "Cancel", T("Отмена", "Cancel"));
        }
        catch (Exception error)
        {
            // The stock controls still work if only the custom labels fail.
            Report("CrimsonUI.PopupControl.UpdateButtonPanel()", error, false);
        }
    }

    private static void Label(IDictionary bindings, string result, string title)
    {
        var pair = Get(bindings[Result(s_Popup, result)], "Pair");
        Method(pair.GetType(), "SetText", 2).Invoke(pair, new object[] { title, true });
    }

    private static bool ValidateResult(object __instance, object __0, out object __state)
    {
        __state = null;
        try
        {
            if (s_Finished || !IsWelcome(__instance))
                return true;
            var result = __0.ToString();
            if (result != "Accept" && result != "Cancel")
                return false;
            if (result == "Accept")
            {
                var input = Get(__instance, "m_InputFieldControl");
                var name = (string)Property(input.GetType(), "Text").GetValue(input, null);
                if (ValidateName(name) == null)
                {
                    Set(s_Popup, "message", T(
                        "Введите от 1 до 40 символов. Используйте латиницу, кириллицу, цифры, пробел, дефис или подчёркивание.",
                        "Enter 1–40 characters. Use Latin or Cyrillic letters, digits, spaces, hyphens or underscores."));
                    Method(__instance.GetType(), "RefreshPopUpText", 0).Invoke(__instance, null);
                    Stage("nickname-rejected");
                    return false;
                }
            }
            __state = s_Popup;
            return true;
        }
        catch (Exception error)
        {
            Fail("CrimsonUI.InputFieldControl.Text / PopupControl.RefreshPopUpText()", error);
            return false;
        }
    }

    private static void FinishResult(object __state)
    {
        try
        {
            if (__state == null || s_Finished || !(bool)Get(__state, "HasResult"))
                return;
            if (Get(__state, "PopupResult").ToString() == "Accept")
            {
                var name = ValidateName((string)Get(__state, "ResultText"));
                if (name == null)
                    throw new InvalidOperationException("The native popup returned an invalid nickname.");
                var pending = s_Request + ".pending";
                File.WriteAllText(pending, name);
                File.Move(pending, s_Request);
                Stage("nickname-confirmed");
            }
            else
                Stage("cancelled");
            Quit();
            s_Finished = true;
        }
        catch (Exception error)
        {
            Fail("CrimsonUI.PopupControl.HandleDialogResult() / profile request", error);
        }
    }

    // Keep this policy in sync with validate_first_login_name in FirstLoginSetup.py.
    internal static string ValidateName(string input)
    {
        if (input == null)
            return null;
        var name = input.Trim(new[] { ' ' });
        if (name.Length < 1 || name.Length > 40)
            return null;
        var containsLetterOrDigit = false;
        foreach (var character in name)
        {
            if ((character >= 'A' && character <= 'Z') || (character >= 'a' && character <= 'z') ||
                (character >= 'А' && character <= 'я') || character == 'Ё' || character == 'ё' ||
                (character >= '0' && character <= '9'))
                containsLetterOrDigit = true;
            else if (character != ' ' && character != '-' && character != '_')
                return null;
        }
        return containsLetterOrDigit ? name : null;
    }

    private static void Stage(string stage)
    {
        if (s_Stage == stage)
            return;
        s_Stage = stage;
        Append("stage=" + stage);
    }

    private static void Append(string text)
    {
        try
        {
            if (!string.IsNullOrEmpty(s_Diagnostics))
                File.AppendAllText(s_Diagnostics, DateTime.UtcNow.ToString("o") + " " + text + Environment.NewLine);
        }
        catch (Exception)
        {
            MelonError("Could not write the permanent first-login diagnostics.");
        }
    }

    private static void Report(string component, Exception error, bool critical)
    {
        var detail = error.ToString();
        // Keep member signatures, stack and inner exceptions. Remove typed
        // text and local paths from the exception before either log receives it.
        detail = Redact(detail, Path.GetDirectoryName(s_Request));
        detail = Redact(detail, s_Diagnostics);
        detail = Redact(detail, Environment.GetEnvironmentVariable("USERPROFILE"));
        detail = Redact(detail, Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_ROOT"));
        var text = "stage=" + s_Stage + " component=" + component + Environment.NewLine + detail;
        Append(text);
        if (critical)
            MelonError(text);
    }

    private static string Redact(string text, string value)
    {
        if (string.IsNullOrEmpty(value))
            return text;
        var result = new StringBuilder();
        var start = 0;
        var offset = text.IndexOf(value, start, StringComparison.OrdinalIgnoreCase);
        while (offset >= 0)
        {
            result.Append(text, start, offset - start).Append("[private]");
            start = offset + value.Length;
            offset = text.IndexOf(value, start, StringComparison.OrdinalIgnoreCase);
        }
        return result.Append(text, start, text.Length - start).ToString();
    }

    private static void MelonError(string text)
    {
        try
        {
            if (s_Logger != null)
            {
                s_Logger.GetType().GetMethod("Error", Members, null, new[] { typeof(string) }, null)
                    .Invoke(s_Logger, new object[] { "Reborn first login: " + text });
            }
        }
        catch (Exception)
        {
            Console.Error.WriteLine("Reborn first login: " + text);
        }
    }

    private static void Fail(string component, Exception error)
    {
        if (s_Finished)
            return;
        s_Finished = true;
        Report(component, error, true);
        try { File.WriteAllText(s_Request + ".failed", "Native profile dialog failed."); }
        catch (Exception markerError) { Report("first-login failure marker", markerError, true); }
        try { Quit(); }
        catch (Exception quitError) { Report("UnityEngine.Application.Quit()", quitError, true); }
    }

    private static void Quit()
    {
        var application = Type.GetType("UnityEngine.Application, UnityEngine.CoreModule", true);
        Method(application, "Quit", 0).Invoke(null, null);
    }

    private static string T(string russian, string english) => s_Russian ? russian : english;
    private static bool IsWelcome(object control) =>
        s_Popup != null && ReferenceEquals(s_Popup, Get(control, "CurrentPopupData"));
    private static object Result(object data, string name) =>
        Enum.Parse(Field(data.GetType(), "PopupResult").FieldType, name);
    private static object Get(object instance, string name) => Field(instance.GetType(), name).GetValue(instance);
    private static void Set(object instance, string name, object value) => Field(instance.GetType(), name).SetValue(instance, value);

    private static FieldInfo Field(Type type, string name)
    {
        for (var current = type; current != null; current = current.BaseType)
        {
            var field = current.GetField(name, Members);
            if (field != null)
                return field;
        }
        throw new MissingFieldException(type.FullName, name);
    }

    private static PropertyInfo Property(Type type, string name)
    {
        for (var current = type; current != null; current = current.BaseType)
        {
            var property = current.GetProperty(name, Members);
            if (property != null)
                return property;
        }
        throw new MissingMemberException(type.FullName, name);
    }

    private static MethodInfo Method(Type type, string name, int count)
    {
        foreach (var method in type.GetMethods(Members))
            if (method.Name == name && (count < 0 || method.GetParameters().Length == count))
                return method;
        throw new MissingMethodException(type.FullName, name);
    }
}
