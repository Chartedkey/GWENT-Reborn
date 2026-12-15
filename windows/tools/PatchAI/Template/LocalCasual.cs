#nullable disable
using System.Reflection;

// Merged into the pinned GwentAI.dll. Resolve the client UI at runtime so the
// build and its artifacts never need the original game's assemblies.
internal static class LocalCasual
{
    private const BindingFlags Members = BindingFlags.Public | BindingFlags.NonPublic |
        BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
    private const string AiLabel = "PLAY VS AI";
    private const string FriendLabel = "PLAY WITH FRIEND";
    private const string CancelLabel = "CANCEL";
    private static MethodInfo s_MenuAction;
    private static FieldInfo s_CasualReady;
    private static Action<string> s_Log;
    private static object s_Menu;
    private static object s_Choice;
    private static bool s_Confirmed;
    private static bool s_Closing;
    private static bool s_Configured;
    private static string s_Reason;
    private static int s_CheckedAt;
    private static object s_LayoutPopup;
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
        if (s_Installed) return;
        if (Environment.GetEnvironmentVariable("GWENT_AI_CASUAL") != "1")
        {
            log("[Casual] casual_env_missing");
            return;
        }
        log("[Casual] ai_loaded");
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

            // Fail closed with a visible error if a subsequent binding fails.
            Patch(harmony, s_MenuAction, "MenuPrefix", null);
            Patch(harmony, Method(matchmaking, "StartMatchmaking", 1), "NetworkPrefix", null);
            Patch(harmony, Method(matchmaking, "CheckForUpdate", 0), "AvailabilityPrefix", null);
            Patch(harmony, Method(setup, "HandleMatchmakingCancelled", 0), "DeckPickerPrefix", null);
            Patch(harmony, Method(setup, "HandlePanelVisibilityChanged", 2), "MatchSetupVisiblePrefix", null);
            var buttons = assembly.GetType("CrimsonUI.InputButtonContainer", true);
            Patch(harmony, Method(buttons, "AddPairBinding", 7), "RawLabelPrefix", null);
            Patch(harmony, Method(popup, "ConfigurePopup", 0), null, "ConfigurePostfix");
            Patch(harmony, Method(popup, "HandleVisible", 0), null, "VisiblePostfix");
            Patch(harmony, Method(popup, "CleanupBindings", 0), "RestoreLayout", null);
            Patch(harmony, Method(popup, "HandleDialogResult", 1), "ResultPrefix", null);
            Patch(harmony, Method(client, "OnLeaveState", 1), "LeaveMenuPrefix", null);
            Patch(harmony, Method(client, "OnInvitePanePressed", 0), "FriendTilePrefix", null);
            s_Installed = true;
            log("[Casual] ui_hooks_ok");
        }
        catch (Exception error)
        {
            log("[Casual] ui_hooks_failed");
            log("Reborn Casual: could not install local menu: " + error.GetType().Name);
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
            if (!s_Installed)
            {
                ShowError();
                return false;
            }
            var panel = PopupManager();
            var data = Activator.CreateInstance(panel.GetType().Assembly.GetType("CrimsonUI.PopupData", true));
            Set(data, "title", "Choose Opponent");
            Set(data, "titleIsLocKey", false);
            Set(data, "messageIsLocKey", false);
            Set(data, "message", Explanation(Reason()));
            Set(data, "acceptButtonKeyOverride", AiLabel);
            Set(data, "thirdOptionButtonKeyOverride", FriendLabel);
            Set(data, "cancelButtonKeyOverride", CancelLabel);
            var results = (System.Collections.IList)Get(data, "ValidResults");
            var resultType = Field(data.GetType(), "PopupResult").FieldType;
            results.Add(Enum.Parse(resultType, "Accept"));
            results.Add(Enum.Parse(resultType, "ThirdOption"));
            results.Add(Enum.Parse(resultType, "Cancel"));
            s_Menu = __instance;
            s_Choice = data;
            Call(panel, "ShowPopupGeneric", new[] { data });
            if (s_Choice != null) s_Log("[Casual] popup_open");
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not show opponent selection: " + error.GetType().Name);
            CloseFailedChoice();
        }
        return false;
    }

    private static void RawLabelPrefix(string __0, ref bool __5)
    {
        if (s_Choice != null && (__0 == AiLabel || __0 == FriendLabel || __0 == CancelLabel))
            __5 = true;
    }

    private static void ConfigurePostfix(object __instance)
    {
        if (s_Choice == null || !ReferenceEquals(s_Choice, Get(__instance, "CurrentPopupData")))
            return;
        try
        {
            Refresh(__instance, true);
            StackButtons(__instance);
            s_Configured = true;
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: opponent popup configuration failed: " + error.GetType().Name);
        }
    }

    private static string Reason() => LanCall("InviteStatus") as string ?? "adapter_not_installed";

    private static string Explanation(string reason)
    {
        if (reason == "ready") return "";
        if (reason == "room_active") return "Friend Match: an invitation or match is already active.";
        if (reason == "peer_busy") return "Friend Match: your friend is busy.";
        if (reason == "peer_offline") return "Waiting for your friend to reach the main menu.";
        if (reason == "local_presence_missing") return "Waiting for the LAN gateway to confirm your game.";
        return string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP"))
            ? "To play with a friend, connect to LAN in the launcher."
            : "LAN adapter unavailable. Check the launcher diagnostics.";
    }

    // Called on the Unity thread, including while the native popup owns input.
    // Only read the adapter's last snapshot. No HTTP, rebinding or new popup.
    internal static void Tick()
    {
        if (!s_Configured || s_Closing || s_Choice == null || s_LayoutPopup == null) return;
        if (unchecked((uint)(Environment.TickCount - s_CheckedAt)) < 250u) return;
        try
        {
            if (ReferenceEquals(s_Choice, Get(s_LayoutPopup, "CurrentPopupData")))
                Refresh(s_LayoutPopup, false);
        }
        catch (Exception)
        {
            s_Log("[Casual] ui_refresh_failed");
            CloseFailedChoice();
        }
    }

    private static void Refresh(object popup, bool force)
    {
        s_CheckedAt = Environment.TickCount;
        var reason = Reason();
        if (!force && reason == s_Reason) return;
        var bindings = (System.Collections.IDictionary)Get(popup, "m_Bindings");
        var resultType = Field(s_Choice.GetType(), "PopupResult").FieldType;
        var friend = Get(bindings[Enum.Parse(resultType, "ThirdOption")], "Pair");
        bool enabled = reason == "ready";
        Call(Get(friend, "Button"), "SetEnabled", new object[] { enabled });
        Call(Get(friend, "Label"), "SetEnabled", new object[] { enabled });
        string message = Explanation(reason);
        Set(s_Choice, "message", message);
        Call(Get(popup, "m_MessageLabel"), "SetRawText", new object[] { message });
        s_Reason = reason;
        s_Log("[Casual] " + reason);
    }

    private static void VisiblePostfix(object __instance)
    {
        if (!s_Configured && s_Choice != null && ReferenceEquals(s_Choice, Get(__instance, "CurrentPopupData")))
            CloseFailedChoice();
    }

    private static void CloseFailedChoice()
    {
        try
        {
            if (s_Choice != null)
                CloseChoice(PopupManager(), s_Choice);
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not close invalid opponent popup: " + error.GetType().Name);
        }
        finally
        {
            ClearChoice();
        }
        ShowError();
    }

    private static void StackButtons(object popup)
    {
        if (ReferenceEquals(s_LayoutPopup, popup))
            return;
        var panel = Get(popup, "m_ButtonsPanel");
        var horizontalType = Type.GetType("UnityEngine.UI.HorizontalLayoutGroup, UnityEngine.UI", true);
        var verticalType = Type.GetType("UnityEngine.UI.VerticalLayoutGroup, UnityEngine.UI", true);
        var owner = GetProperty(panel, "gameObject");
        var horizontal = GetComponent(owner, horizontalType);
        var names = new[] { "padding", "childAlignment", "spacing",
            "childControlWidth", "childControlHeight", "childForceExpandWidth", "childForceExpandHeight", "enabled" };
        var values = new object[names.Length];
        if (horizontal != null)
            for (int i = 0; i < names.Length; i++)
                values[i] = GetProperty(horizontal, names[i]);

        // Keep the stock buttons and their input bindings. Only replace their
        // container's layout, then restore it before the native popup is reused.
        var slot = GetProperty(Get(popup, "m_ButtonsPanelParent"), "gameObject");
        var elementType = Type.GetType("UnityEngine.UI.LayoutElement, UnityEngine.UI", true);
        var slotSize = GetComponent(slot, elementType);
        var originalHeight = (float)GetProperty(slotSize, "preferredHeight");
        var buttonRect = GetProperty(GetProperty(Get(panel, "m_ButtonPrefab"), "transform"), "rect");
        var rowHeight = (float)GetProperty(buttonRect, "height");
        if (rowHeight <= 0f)
            throw new InvalidOperationException("The native popup button has no height.");

        s_LayoutPopup = popup;
        s_LayoutOwner = owner;
        s_OriginalLayoutProperties = names;
        s_OriginalLayoutValues = values;
        s_ButtonSlotSize = slotSize;
        s_OriginalSlotHeight = originalHeight;
        if (horizontal != null)
        {
            DestroyComponent(horizontal);
            s_OriginalLayoutType = horizontalType;
        }
        s_Vertical = AddComponent(owner, verticalType);
        if (horizontal != null)
            SetProperty(s_Vertical, "padding", values[0]);
        var alignment = Property(verticalType, "childAlignment").PropertyType;
        SetProperty(s_Vertical, "childAlignment", Enum.Parse(alignment, "MiddleCenter"));
        SetProperty(s_Vertical, "spacing", 10f);
        SetProperty(s_Vertical, "childControlWidth", false);
        SetProperty(s_Vertical, "childControlHeight", false);
        SetProperty(s_Vertical, "childForceExpandWidth", false);
        SetProperty(s_Vertical, "childForceExpandHeight", false);
        SetProperty(slotSize, "preferredHeight", Math.Max(originalHeight, 3 * rowHeight + 20f));
        Call(panel, "SetDirty", new object[0]);
    }

    private static object GetComponent(object owner, Type type) =>
        owner.GetType().GetMethod("GetComponent", new[] { typeof(Type) }).Invoke(owner, new object[] { type });

    private static void RestoreLayout(object __instance)
    {
        if (!ReferenceEquals(s_LayoutPopup, __instance))
            return;
        try
        {
            if (s_Vertical != null)
                DestroyComponent(s_Vertical);
            SetProperty(s_ButtonSlotSize, "preferredHeight", s_OriginalSlotHeight);
            if (s_OriginalLayoutType is not null)
            {
                var horizontal = AddComponent(s_LayoutOwner, s_OriginalLayoutType);
                for (int i = 0; i < s_OriginalLayoutProperties.Length; i++)
                    SetProperty(horizontal, s_OriginalLayoutProperties[i], s_OriginalLayoutValues[i]);
            }
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: could not restore native popup layout: " + error.GetType().Name);
        }
        finally
        {
            s_LayoutPopup = null;
            s_LayoutOwner = null;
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

    private static bool ResultPrefix(object __instance, object __0)
    {
        var data = s_Choice;
        if (data == null || !ReferenceEquals(data, Get(__instance, "CurrentPopupData")))
            return true;
        if (s_Closing)
            return false;
        var choice = __0.ToString();
        if (choice == "ThirdOption" && !Equals(LanCall("CanInvite"), true))
            return false;

        var menu = s_Menu;
        try
        {
            s_Closing = true;
            Set(data, "PopupResult", __0);
            CloseChoice(PopupManager(), data);
            ClearChoice();
            if (choice == "ThirdOption")
            {
                if (!Equals(LanCall("Invite"), true)) ShowError();
            }
            else if (choice == "Accept")
            {
                if (!(bool)s_CasualReady.GetValue(null))
                {
                    ShowError();
                    return false;
                }
                s_Confirmed = true;
                s_MenuAction.Invoke(menu, null);
            }
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: opponent selection could not finish: " + error.GetType().Name);
            ClearChoice();
            ShowError();
        }
        finally
        {
            s_Confirmed = false;
            s_Closing = false;
        }
        return false;
    }

    private static void CloseChoice(object manager, object data)
    {
        var control = Get(manager, "m_Control");
        Call(manager, "ClosePopup", new[] { data });
        // ClosePopup normally only starts a fade. Finish this specific popup
        // before any action changes state. The client's Hidden handler
        // unbinds controls and detaches the popup from the input layer.
        if (ReferenceEquals(data, Get(control, "CurrentPopupData")))
            Call(control, "Hide", new object[] { true, true });
        if (Get(control, "CurrentPopupData") != null || GetProperty(control, "ParentLayer") != null)
            throw new InvalidOperationException("A native popup still owns the input layer.");
    }

    private static bool FriendTilePrefix()
    {
        if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP")))
            return true;
        if (!Equals(LanCall("Invite"), true))
            ShowMessage(Explanation(Reason()));
        return false;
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
                var method = lan is null ? null : lan.GetMethod(name, BindingFlags.Public | BindingFlags.Static);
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
        try
        {
            CloseChoice(PopupManager(), s_Choice);
        }
        catch (Exception error)
        {
            s_Log("Reborn Casual: closing opponent selection on menu exit failed: " + error.GetType().Name);
        }
        finally
        {
            ClearChoice();
        }
    }

    private static void ClearChoice()
    {
        s_Reason = null;
        s_Configured = false;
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
                s_Log("Reborn Casual: could not return to deck selection: " + error.GetType().Name);
        }
    }

    private static void ShowError() => ShowMessage(s_Installed
        ? "The local match could not start. Please try again."
        : "Casual menu hooks failed. Collect the launcher diagnostics.");

    private static void ShowMessage(string message)
    {
        try
        {
            Call(PopupManager(), "ShowAcceptPopup", new object[] { "Casual Match",
                message, false, false, false });
        }
        catch (Exception error)
        {
            if (s_Log != null)
                s_Log("Reborn Casual: could not show the error popup: " + error.GetType().Name);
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
