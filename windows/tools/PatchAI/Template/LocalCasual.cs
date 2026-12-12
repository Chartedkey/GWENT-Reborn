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
    private static object s_LayoutOwner;
    private static object s_Vertical;
    private static Type s_OriginalLayoutType;
    private static string[] s_OriginalLayoutProperties;
    private static object[] s_OriginalLayoutValues;
    private static object s_ButtonSlotSize;
    private static float s_OriginalSlotHeight;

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
            Patch(harmony, Method(setup, "HandlePanelVisibilityChanged", 2), "MatchSetupVisiblePrefix", null);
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
        var lan = LanCall("CanInvite") is bool ready && ready;
        var label = LanCall("InviteStatus") as string;
        Call(ai, "SetText", new object[] { "Play vs AI", true });
        Call(friend, "SetText", new object[] { label ?? "Play with Friend", true });
        Call(cancel, "SetText", new object[] { "Cancel", true });
        var button = Get(friend, "Button");
        if (button != null)
            Call(button, "SetEnabled", new object[] { lan });
        var glyph = Get(friend, "Label");
        if (glyph != null)
            Call(glyph, "SetEnabled", new object[] { lan });
        StackButtons(__instance);
    }

    private static void StackButtons(object popup)
    {
        var panel = Get(popup, "m_ButtonsPanel");
        if (panel == null || s_LayoutOwner != null)
            return;
        try
        {
            var horizontalType = Type.GetType("UnityEngine.UI.HorizontalLayoutGroup, UnityEngine.UI", true);
            var verticalType = Type.GetType("UnityEngine.UI.VerticalLayoutGroup, UnityEngine.UI", true);
            var owner = GetProperty(panel, "gameObject");
            var horizontal = owner.GetType().GetMethod("GetComponent", new[] { typeof(Type) })
                .Invoke(owner, new object[] { horizontalType });
            if (horizontal == null || !(bool)GetProperty(horizontal, "enabled"))
                return;
            var names = new[] { "padding", "childAlignment", "spacing",
                "childControlWidth", "childControlHeight", "childForceExpandWidth", "childForceExpandHeight" };
            var values = new object[names.Length];
            for (int i = 0; i < names.Length; i++)
                values[i] = GetProperty(horizontal, names[i]);

            // Unity permits only one LayoutGroup per GameObject. This is the
            // popup's instantiated container. Preserve its stock properties for
            // subsequent popups and leave its original children in place.
            DestroyComponent(horizontal);
            s_LayoutOwner = owner;
            s_OriginalLayoutType = horizontalType;
            s_OriginalLayoutProperties = names;
            s_OriginalLayoutValues = values;
            s_Vertical = AddComponent(owner, verticalType);
            SetProperty(s_Vertical, "padding", values[0]);
            SetProperty(s_Vertical, "childAlignment", values[1]);
            SetProperty(s_Vertical, "spacing", 10f);
            SetProperty(s_Vertical, "childControlWidth", values[3]);
            SetProperty(s_Vertical, "childControlHeight", values[4]);
            SetProperty(s_Vertical, "childForceExpandWidth", false);
            SetProperty(s_Vertical, "childForceExpandHeight", false);
            Call(panel, "ForceLayoutRebuild", new object[0]);

            // The outer native popup auto-sizes from the ButtonPanelParent
            // LayoutElement. A nested layout group alone does not resize it.
            var slot = GetProperty(Get(popup, "m_ButtonsPanelParent"), "gameObject");
            var elementType = Type.GetType("UnityEngine.UI.LayoutElement, UnityEngine.UI", true);
            s_ButtonSlotSize = slot.GetType().GetMethod("GetComponent", new[] { typeof(Type) })
                .Invoke(slot, new object[] { elementType });
            s_OriginalSlotHeight = (float)GetProperty(s_ButtonSlotSize, "preferredHeight");
            var preferred = (float)GetProperty(s_Vertical, "preferredHeight");
            var buttonRect = GetProperty(GetProperty(Get(panel, "m_ButtonPrefab"), "transform"), "rect");
            var rowHeight = (float)GetProperty(buttonRect, "height");
            // Reserve the additional two rows even while the asset loader is
            // keeping the native buttons hidden from the layout calculation.
            var threeRows = s_OriginalSlotHeight + 2 * (rowHeight + 10f);
            SetProperty(s_ButtonSlotSize, "preferredHeight", preferred > threeRows ? preferred : threeRows);
        }
        catch (Exception error)
        {
            RestoreLayout();
            s_Log("Reborn Casual: stock popup layout retained: " + error);
        }
    }

    private static void RestoreLayout()
    {
        var owner = s_LayoutOwner;
        if (owner == null)
            return;
        s_LayoutOwner = null;
        try
        {
            if (s_Vertical != null)
                DestroyComponent(s_Vertical);
            if (s_ButtonSlotSize != null)
                SetProperty(s_ButtonSlotSize, "preferredHeight", s_OriginalSlotHeight);
            var horizontal = AddComponent(owner, s_OriginalLayoutType);
            for (int i = 0; i < s_OriginalLayoutProperties.Length; i++)
                SetProperty(horizontal, s_OriginalLayoutProperties[i], s_OriginalLayoutValues[i]);
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not restore native popup layout: " + error);
        }
        finally
        {
            s_Vertical = null;
            s_OriginalLayoutType = null;
            s_OriginalLayoutProperties = null;
            s_OriginalLayoutValues = null;
            s_ButtonSlotSize = null;
        }
    }

    private static object AddComponent(object owner, Type type)
    {
        var result = owner.GetType().GetMethod("AddComponent", new[] { typeof(Type) })
            .Invoke(owner, new object[] { type });
        if (result == null)
            throw new InvalidOperationException("The popup layout component could not be added.");
        return result;
    }

    private static void DestroyComponent(object component)
    {
        var unityObject = Type.GetType("UnityEngine.Object, UnityEngine.CoreModule", true);
        unityObject.GetMethod("DestroyImmediate", new[] { unityObject, typeof(bool) })
            .Invoke(null, new object[] { component, false });
    }

    private static bool ResultPrefix(object __instance, object __0, out object __state)
    {
        __state = null;
        if (s_Choice == null || !ReferenceEquals(s_Choice, Get(__instance, "CurrentPopupData")))
            return true;
        if (__0.ToString() == "ThirdOption" && !Equals(LanCall("CanInvite"), true))
            return false;
        __state = s_Choice;
        return true;
    }

    private static void ResultPostfix(object __state)
    {
        if (__state == null || !ReferenceEquals(s_Choice, __state) || !(bool)Get(__state, "HasResult"))
            return;
        var menu = s_Menu;
        var choice = Get(__state, "PopupResult").ToString();
        ClearChoice();
        if (choice == "ThirdOption")
        {
            LanCall("Invite");
            return;
        }
        if (choice != "Accept")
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

    private static object LanCall(string name)
    {
        if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP")))
            return null;
        try
        {
            foreach (var assembly in AppDomain.CurrentDomain.GetAssemblies())
            {
                if (assembly.GetName().Name != "RebornLan")
                    continue;
                var lan = assembly.GetType("RebornLan.Client", false);
                var method = lan == null ? null : lan.GetMethod(name, BindingFlags.Public | BindingFlags.Static);
                return ReferenceEquals(method, null) ? null : method.Invoke(null, new object[0]);
            }
            return null;
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: LAN invitation unavailable: " + error.GetType().Name);
            return null;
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

    private static bool MatchSetupVisiblePrefix(object __instance, object __0, object __1)
    {
        // The native panel reports its first fully visible state as zero.
        if (Convert.ToInt32(__1) != 0 || !IsCasualSetup(__instance))
            return true;
        OpenDeckPicker(__instance, __0);
        return false;
    }

    private static bool DeckPickerPrefix(object __instance)
    {
        if (!IsCasualSetup(__instance))
            return true;
        var panel = Get(__instance, "m_MatchSetupPanel");
        // Native matchmaking leaves its main button in place for DeckReady
        // to overwrite. The direct transition to PickDeck must remove it.
        Call(panel, "HideMainButton", new object[0]);
        // The search animation can outlive its state and overwrite the text
        // from PickDeck. Cancel pending animations on this widget first.
        Call(GetProperty(panel, "MenuStateParchment"), "StopAllCoroutines", new object[0]);
        OpenDeckPicker(__instance, panel);
        return false;
    }

    private static bool IsCasualSetup(object setup)
    {
        var match = Get(setup, "m_MatchmakingState");
        return match != null && Get(match, "GameType").ToString() == "quick";
    }

    private static void OpenDeckPicker(object setup, object panel)
    {
        Call(setup, "HandleChangeDeckRequested", new object[0]);
        Call(panel, "ShowNeutralFactionBackground", new object[0]);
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
