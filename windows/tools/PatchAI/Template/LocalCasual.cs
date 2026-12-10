#nullable disable
using System.Reflection;

// Merged into the pinned GwentAI.dll. Resolve the client UI at runtime so the
// build and its artifacts never need the original game's assemblies.
internal static class LocalCasual
{
    private const BindingFlags Members = BindingFlags.Public | BindingFlags.NonPublic |
        BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
    private static MethodInfo s_MenuAction;
    private static FieldInfo s_CasualReady;
    private static Action<string> s_Log;
    private static object s_Menu;
    private static object s_Choice;
    private static bool s_Confirmed;
    private static bool s_Installed;
    private static object s_Horizontal;
    private static object s_Vertical;

    internal static void Install(object harmony, Action<string> log)
    {
        if (Environment.GetEnvironmentVariable("GWENT_AI_CASUAL") != "1" || s_Installed)
            return;
        s_Log = log;
        try
        {
            var client = Type.GetType("GwentUnity.AppMainMenuMultiplayerState, Assembly-CSharp", true);
            var assembly = client.Assembly;
            var popup = assembly.GetType("CrimsonUI.PopupControl", true);
            var setup = assembly.GetType("GwentUnity.AppMatchSetupState", true);
            var matchmaking = assembly.GetType("GwentUnity.BaseMatchmakingState", true);
            var casual = typeof(LocalCasual).Assembly.GetType("GwentAI.Practice.CasualMatch", true);
            s_CasualReady = Field(casual, "s_Active");
            s_MenuAction = Method(client, "OnCasualPanelPressed", 0);

            // Install the network guard first, then the menu entry last.
            Patch(harmony, Method(matchmaking, "StartMatchmaking", 1), "NetworkPrefix", null);
            Patch(harmony, Method(matchmaking, "CheckForUpdate", 0), "AvailabilityPrefix", null);
            Patch(harmony, Method(setup, "HandleMatchmakingCancelled", 0), "DeckPickerPrefix", null);
            Patch(harmony, Method(popup, "UpdateButtonPanel", 0), null, "ButtonsPostfix");
            Patch(harmony, Method(popup, "CleanupBindings", 0), "RestoreLayout", null);
            Patch(harmony, Method(popup, "HandleDialogResult", 1), "ResultPrefix", "ResultPostfix");
            Patch(harmony, Method(client, "OnLeaveState", 1), "LeaveMenuPrefix", null);
            Patch(harmony, s_MenuAction, "MenuPrefix", null);
            s_Installed = true;
        }
        catch (Exception error)
        {
            log("Reborn Casual: could not install local menu: " + error);
        }
    }

    private static void Patch(object harmony, MethodInfo target, string prefix, string postfix)
    {
        var type = harmony.GetType();
        var hookType = type.Assembly.GetType("HarmonyLib.HarmonyMethod", true);
        var patch = Method(type, "Patch", 5);
        var before = prefix == null ? null : Activator.CreateInstance(hookType,
            new object[] { Method(typeof(LocalCasual), prefix, -1) });
        var after = postfix == null ? null : Activator.CreateInstance(hookType,
            new object[] { Method(typeof(LocalCasual), postfix, -1) });
        patch.Invoke(harmony, new object[] { target, before, after, null, null });
    }

    private static bool MenuPrefix(object __instance)
    {
        if (s_Confirmed)
            return true;
        if (s_Choice != null)
            return false;
        try
        {
            if (!s_Installed || !(bool)s_CasualReady.GetValue(null))
            {
                ShowError();
                return false;
            }
            var panel = PopupManager();
            var data = Activator.CreateInstance(panel.GetType().Assembly.GetType("CrimsonUI.PopupData", true));
            Set(data, "title", "Choose Opponent");
            Set(data, "titleIsLocKey", false);
            Set(data, "messageIsLocKey", false);
            // Placeholders use real stock keys until the native controls are bound.
            Set(data, "acceptButtonKeyOverride", "input_accept_simple_popup");
            Set(data, "thirdOptionButtonKeyOverride", "input_accept_simple_popup");
            var results = (System.Collections.IList)Get(data, "ValidResults");
            var resultType = Field(data.GetType(), "PopupResult").FieldType;
            results.Add(Enum.Parse(resultType, "Accept"));
            results.Add(Enum.Parse(resultType, "ThirdOption"));
            results.Add(Enum.Parse(resultType, "Cancel"));
            s_Menu = __instance;
            s_Choice = data;
            Call(panel, "ShowPopupGeneric", new[] { data });
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not show opponent selection: " + error);
            ClearChoice();
            ShowError();
        }
        return false;
    }

    private static void ButtonsPostfix(object __instance)
    {
        if (s_Choice == null || !ReferenceEquals(s_Choice, Get(__instance, "CurrentPopupData")))
            return;
        var bindings = (System.Collections.IDictionary)Get(__instance, "m_Bindings");
        var resultType = Field(s_Choice.GetType(), "PopupResult").FieldType;
        var ai = Get(bindings[Enum.Parse(resultType, "Accept")], "Pair");
        var friend = Get(bindings[Enum.Parse(resultType, "ThirdOption")], "Pair");
        var cancel = Get(bindings[Enum.Parse(resultType, "Cancel")], "Pair");
        Call(ai, "SetText", new object[] { "Play vs AI", true });
        Call(friend, "SetText", new object[] { "Play with Friend", true });
        Call(cancel, "SetText", new object[] { "Cancel", true });
        var button = Get(friend, "Button");
        if (button != null)
            Call(button, "SetEnabled", new object[] { false });
        var glyph = Get(friend, "Label");
        if (glyph != null)
            Call(glyph, "SetEnabled", new object[] { false });
        StackButtons(Get(__instance, "m_ButtonsPanel"));
    }

    private static void StackButtons(object panel)
    {
        if (panel == null || s_Horizontal != null)
            return;
        try
        {
            var horizontalType = Type.GetType("UnityEngine.UI.HorizontalLayoutGroup, UnityEngine.UI", true);
            var verticalType = Type.GetType("UnityEngine.UI.VerticalLayoutGroup, UnityEngine.UI", true);
            var gameObject = GetProperty(panel, "gameObject");
            var signature = new[] { typeof(Type) };
            var getComponent = gameObject.GetType().GetMethod("GetComponent", signature);
            var horizontal = getComponent.Invoke(gameObject, new object[] { horizontalType });
            if (horizontal == null || !(bool)GetProperty(horizontal, "enabled"))
                return;
            var vertical = getComponent.Invoke(gameObject, new object[] { verticalType });
            if (vertical == null)
                vertical = gameObject.GetType().GetMethod("AddComponent", signature)
                    .Invoke(gameObject, new object[] { verticalType });
            s_Horizontal = horizontal;
            s_Vertical = vertical;
            SetProperty(vertical, "padding", GetProperty(horizontal, "padding"));
            SetProperty(vertical, "childAlignment", GetProperty(horizontal, "childAlignment"));
            SetProperty(vertical, "spacing", 10f);
            SetProperty(vertical, "childForceExpandWidth", false);
            SetProperty(vertical, "childForceExpandHeight", false);
            SetProperty(horizontal, "enabled", false);
            SetProperty(vertical, "enabled", true);
            Call(panel, "ForceLayoutRebuild", new object[0]);
        }
        catch (Exception error)
        {
            RestoreLayout();
            s_Log("Reborn Casual: stock popup layout retained: " + error);
        }
    }

    private static void RestoreLayout()
    {
        if (s_Horizontal == null)
            return;
        var horizontal = s_Horizontal;
        var vertical = s_Vertical;
        s_Horizontal = null;
        s_Vertical = null;
        SetProperty(vertical, "enabled", false);
        SetProperty(horizontal, "enabled", true);
    }

    private static bool ResultPrefix(object __instance, object __0, out object __state)
    {
        __state = null;
        if (s_Choice == null || !ReferenceEquals(s_Choice, Get(__instance, "CurrentPopupData")))
            return true;
        if (__0.ToString() == "ThirdOption")
            return false;
        __state = s_Choice;
        return true;
    }

    private static void ResultPostfix(object __state)
    {
        if (__state == null || !ReferenceEquals(s_Choice, __state) || !(bool)Get(__state, "HasResult"))
            return;
        var menu = s_Menu;
        var play = Get(__state, "PopupResult").ToString() == "Accept";
        ClearChoice();
        if (!play)
            return;
        try
        {
            s_Confirmed = true;
            s_MenuAction.Invoke(menu, null);
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not open deck picker: " + error);
            ShowError();
        }
        finally
        {
            s_Confirmed = false;
        }
    }

    private static void LeaveMenuPrefix(object __instance)
    {
        if (!ReferenceEquals(s_Menu, __instance))
            return;
        var choice = s_Choice;
        ClearChoice();
        Call(PopupManager(), "ClosePopup", new[] { choice });
    }

    private static void ClearChoice()
    {
        s_Choice = null;
        s_Menu = null;
    }

    private static bool AvailabilityPrefix(object __instance)
    {
        if (Get(__instance, "GameType").ToString() != "quick" || (bool)s_CasualReady.GetValue(null))
            return true;
        Recover(__instance);
        return false;
    }

    private static bool NetworkPrefix(object __instance)
    {
        if (Get(__instance, "GameType").ToString() != "quick")
            return true;
        Recover(__instance);
        return false;
    }

    private static bool DeckPickerPrefix(object __instance)
    {
        if (Get(__instance, "m_gameType").ToString() != "quick")
            return true;
        Call(__instance, "HandleChangeDeckRequested", new object[0]);
        return false;
    }

    internal static void Recover(object matchmaking)
    {
        try
        {
            var state = Property(matchmaking.GetType(), "CurrentState");
            // Drive the game's local cancellation branch and discard any
            // partially created battle when leaving the search state.
            state.SetValue(matchmaking, Enum.Parse(state.PropertyType, "Initializing"), null);
            Set(matchmaking, "m_LeavingToGame", false);
            Call(matchmaking, "CancelMatchmaking", new object[0]);
            ShowError();
        }
        catch (Exception error)
        {
            if (s_Log != null)
                s_Log("Reborn Casual: could not return to deck selection: " + error);
        }
    }

    private static void ShowError()
    {
        try
        {
            Call(PopupManager(), "ShowAcceptPopup", new object[] { "Casual Match",
                "The local match could not start. Please try again.", false, false, false });
        }
        catch (Exception error)
        {
            if (s_Log != null)
                s_Log("Reborn Casual: could not show the error popup: " + error);
        }
    }

    private static object PopupManager()
    {
        var manager = Type.GetType("GwentUnity.GwentUIManager, Assembly-CSharp", true);
        return Property(manager, "Instance").GetValue(null, null) is object instance
            ? GetProperty(instance, "PopupManager") : throw new InvalidOperationException("The game UI is unavailable.");
    }

    private static object Get(object instance, string name) => Field(instance.GetType(), name).GetValue(instance);
    private static void Set(object instance, string name, object value) => Field(instance.GetType(), name).SetValue(instance, value);
    private static void SetProperty(object instance, string name, object value) =>
        Property(instance.GetType(), name).SetValue(instance, value, null);
    private static object GetProperty(object instance, string name) => Property(instance.GetType(), name).GetValue(instance, null);
    private static object Call(object instance, string name, object[] arguments) =>
        Method(instance.GetType(), name, arguments.Length).Invoke(instance, arguments);

    private static FieldInfo Field(Type type, string name)
    {
        for (var current = type; current is not null; current = current.BaseType)
        {
            var member = current.GetField(name, Members);
            if (member is not null)
                return member;
        }
        throw new MissingFieldException(type.FullName, name);
    }

    private static PropertyInfo Property(Type type, string name)
    {
        for (var current = type; current is not null; current = current.BaseType)
        {
            var member = current.GetProperty(name, Members);
            if (member is not null)
                return member;
        }
        throw new MissingMemberException(type.FullName, name);
    }

    private static MethodInfo Method(Type type, string name, int parameters)
    {
        for (var current = type; current is not null; current = current.BaseType)
        {
            foreach (var method in current.GetMethods(Members))
                if (method.Name == name && (parameters < 0 || method.GetParameters().Length == parameters))
                    return method;
        }
        throw new MissingMethodException(type.FullName, name);
    }
}
