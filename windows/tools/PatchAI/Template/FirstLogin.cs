#nullable disable
using System.Collections;
using System.IO;
using System.Reflection;

// Runs only in the first, pre-authentication Unity session selected by the
// Windows runtime. The launcher owns registration and persistent identity.
internal static class FirstLogin
{
    private const BindingFlags Members = BindingFlags.Public | BindingFlags.NonPublic |
        BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
    private static string s_Request;
    private static bool s_Russian;
    private static bool s_Started;
    private static bool s_Finished;
    private static object s_Popup;

    internal static void Install(object harmony)
    {
        s_Request = Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_FILE");
        if (string.IsNullOrEmpty(s_Request))
            return;

        s_Russian = Environment.GetEnvironmentVariable("REBORN_FIRST_LOGIN_LANGUAGE") == "ru";
        try
        {
            var connect = Type.GetType("GwentUnity.AppLogin.Connect, Assembly-CSharp", true);
            var engagement = connect.Assembly.GetType("GwentUnity.AppLogin.UserEngagement", true);
            var control = connect.Assembly.GetType("CrimsonUI.PopupControl", true);
            Patch(harmony, Method(connect, "StartLogin", 0), "BlockLogin", null);
            Patch(harmony, Method(engagement, "OnEnterState", 1), null, "BeginWelcome");
            Patch(harmony, Method(control, "UpdateButtonPanel", 0), null, "LabelButtons");
            Patch(harmony, Method(control, "HandleDialogResult", 1), "ValidateResult", "FinishResult");
        }
        catch (Exception error)
        {
            Fail(error);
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

    private static void BeginWelcome() => s_Started = true;
    private static bool BlockLogin()
    {
        s_Started = true;
        return false;
    }

    internal static void Update()
    {
        if (!s_Started || s_Popup != null || s_Finished)
            return;
        try
        {
            var managerType = Type.GetType("GwentUnity.GwentUIManager, Assembly-CSharp", true);
            var manager = managerType.GetProperty("Instance").GetValue(null, null);
            if (manager == null)
                return;
            var panel = managerType.GetProperty("PopupManager").GetValue(manager, null);
            if (panel == null)
                return;

            var data = Activator.CreateInstance(managerType.Assembly.GetType("CrimsonUI.InputFieldPopupData", true));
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
            Method(panel.GetType(), "ShowPopupGeneric", 1).Invoke(panel, new[] { data });
        }
        catch (Exception error)
        {
            Fail(error);
        }
    }

    private static void LabelButtons(object __instance)
    {
        if (!IsWelcome(__instance))
            return;
        try
        {
            var bindings = (IDictionary)Get(__instance, "m_Bindings");
            Label(bindings, "Accept", T("Создать профиль", "Create profile"));
            Label(bindings, "Cancel", T("Отмена", "Cancel"));
        }
        catch (Exception error)
        {
            Fail(error);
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
        if (!IsWelcome(__instance) || s_Finished)
            return true;
        var result = __0.ToString();
        if (result != "Accept" && result != "Cancel")
            return false;
        try
        {
            if (result == "Accept")
            {
                var input = Get(__instance, "m_InputFieldControl");
                var name = (string)input.GetType().GetProperty("Text").GetValue(input, null);
                if (ValidateName(name) == null)
                {
                    Set(s_Popup, "message", T(
                        "Введите от 1 до 40 символов. Используйте латиницу, кириллицу, цифры, пробел, дефис или подчёркивание.",
                        "Enter 1–40 characters. Use Latin or Cyrillic letters, digits, spaces, hyphens or underscores."));
                    Method(__instance.GetType(), "RefreshPopUpText", 0).Invoke(__instance, null);
                    return false;
                }
            }
            __state = s_Popup;
            return true;
        }
        catch (Exception error)
        {
            Fail(error);
            return false;
        }
    }

    private static void FinishResult(object __state)
    {
        if (__state == null || s_Finished || !(bool)Get(__state, "HasResult"))
            return;
        try
        {
            if (Get(__state, "PopupResult").ToString() == "Accept")
            {
                var name = ValidateName((string)Get(__state, "ResultText"));
                if (name == null)
                    throw new InvalidOperationException("The native popup returned an invalid nickname.");
                var pending = s_Request + ".pending";
                File.WriteAllText(pending, name);
                File.Move(pending, s_Request);
            }
            s_Finished = true;
            Quit();
        }
        catch (Exception error)
        {
            Fail(error);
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

    private static void Fail(Exception error)
    {
        s_Finished = true;
        Console.Error.WriteLine("Reborn first login: " + error.GetType().Name);
        try { File.WriteAllText(s_Request + ".failed", "Native profile dialog failed."); }
        finally { Quit(); }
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

    private static MethodInfo Method(Type type, string name, int count)
    {
        foreach (var method in type.GetMethods(Members))
            if (method.Name == name && (count < 0 || method.GetParameters().Length == count))
                return method;
        throw new MissingMethodException(type.FullName, name);
    }
}
