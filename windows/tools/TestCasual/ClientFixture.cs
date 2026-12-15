// Only the names and event boundaries consumed by the reflection hooks are
// represented here. The real client and Harmony detours need an in-game check.
using System.Reflection;

namespace HarmonyLib
{
    internal sealed class HarmonyMethod(MethodInfo method)
    {
        public MethodInfo Method => method;
    }

    internal sealed class Harmony
    {
        public Dictionary<string, (MethodInfo Prefix, MethodInfo Postfix)> Hooks { get; } = new();
        public static Harmony Instance { get; private set; }

        public void Patch(MethodBase original, HarmonyMethod prefix, HarmonyMethod postfix, HarmonyMethod transpiler,
                          HarmonyMethod finalizer)
        {
            Instance = this;
            Hooks.Add(original.Name, (prefix?.Method, postfix?.Method));
        }

        public static bool Prefix(string method, params object[] args) =>
            (bool)(Instance.Hooks[method].Prefix?.Invoke(null, args) ?? true);

        public static void Postfix(string method, params object[] args) =>
            Instance.Hooks[method].Postfix?.Invoke(null, args);
    }
}

namespace GwentUnity
{
    using CrimsonUI;
    using HarmonyLib;

    internal enum GameType { quick, ranked, practice }
    internal enum MatchmakingState { Initializing, Found, Canceled }

    internal sealed class GwentUIManager
    {
        public static GwentUIManager Instance { get; } = new();
        public PopupPanel PopupManager { get; } = new();
    }

    internal sealed class AppMainMenuMultiplayerState
    {
        public int DeckSelections { get; private set; }
        public int StockFriendTileActions { get; private set; }

        private void OnInvitePanePressed()
        {
            if (Harmony.Prefix(nameof(OnInvitePanePressed))) StockFriendTileActions++;
        }

        public void OpenFriendTile() => OnInvitePanePressed();

        private void OnCasualPanelPressed()
        {
            if (Harmony.Prefix(nameof(OnCasualPanelPressed), this))
            {
                if (GwentUIManager.Instance.PopupManager.Control.ParentLayer != null)
                    throw new InvalidOperationException("The choice still owns input at deck selection.");
                DeckSelections++;
            }
        }

        private void OnLeaveState(int next) => Harmony.Prefix(nameof(OnLeaveState), this);

        public bool Open()
        {
            var count = DeckSelections;
            OnCasualPanelPressed();
            return count != DeckSelections;
        }

        public void Leave() => OnLeaveState(0);
    }

    internal sealed class BaseMatchmakingState
    {
        public GameType GameType;
        public bool m_LeavingToGame;
        public MatchmakingState CurrentState { get; set; }
        public int Cancelled { get; private set; }
        public AppMatchSetupState Setup { get; set; }

        private void StartMatchmaking(GameType type) { }
        private void CheckForUpdate() { }

        public void CancelMatchmaking()
        {
            if (CurrentState != MatchmakingState.Initializing)
                throw new InvalidOperationException("The client only takes the local cancel branch in Initializing.");
            CurrentState = MatchmakingState.Canceled;
            Cancelled++;
            Setup.Cancelled();
        }
    }

    internal sealed class AppMatchSetupState
    {
        public BaseMatchmakingState m_MatchmakingState;
        private MatchSetupPanel m_MatchSetupPanel;
        public int DeckPicker { get; private set; }
        public int StockDeckReady { get; private set; }

        private void HandleChangeDeckRequested() => DeckPicker++;

        private void HandleMatchmakingCancelled()
        {
            if (Harmony.Prefix(nameof(HandleMatchmakingCancelled), this)) StockDeckReady++;
        }

        private void HandlePanelVisibilityChanged(MatchSetupPanel panel, int visible)
        {
            if (Harmony.Prefix(nameof(HandlePanelVisibilityChanged), this, panel, visible)) StockDeckReady++;
        }

        public void Show(MatchSetupPanel panel)
        {
            m_MatchSetupPanel = panel;
            HandlePanelVisibilityChanged(panel, 0);
        }
        public void Cancelled() => HandleMatchmakingCancelled();
    }

    internal sealed class MatchSetupPanel
    {
        public bool Neutral { get; private set; }
        public bool MainButtonVisible { get; set; }
        public Parchment MenuStateParchment { get; } = new();
        public void ShowNeutralFactionBackground() => Neutral = true;
        public void HideMainButton() => MainButtonVisible = false;
    }

    internal sealed class Parchment
    {
        public bool SearchAnimationPending { get; set; }
        public void StopAllCoroutines() => SearchAnimationPending = false;
    }
}

namespace CrimsonUI
{
    using HarmonyLib;

    internal sealed class PopupData
    {
        public enum EResult { Accept, Cancel, ThirdOption }
        public List<EResult> ValidResults = new();
        public string title = string.Empty;
        public bool titleIsLocKey = true;
        public string message = string.Empty;
        public bool messageIsLocKey = true;
        public string acceptButtonKeyOverride = string.Empty;
        public string thirdOptionButtonKeyOverride = string.Empty;
        public string cancelButtonKeyOverride = string.Empty;
        public bool HasResult;
        public EResult PopupResult;
    }

    internal sealed class PopupPanel
    {
        private readonly PopupControl m_Control = new();
        public PopupControl Control => m_Control;
        public int Errors { get; private set; }
        public void ShowPopupGeneric(PopupData data) => Control.Show(data);
        public void ClosePopup(PopupData data)
        {
            data.HasResult = true;
            if (ReferenceEquals(Control.CurrentPopupData, data))
                Control.Hide(true, false);
        }
        public void ShowAcceptPopup(string title, string message, bool uber, bool titleKey, bool messageKey) => Errors++;
    }

    internal sealed class PopupControl
    {
        private sealed class MessageLabel
        {
            public string Text;
            public void SetRawText(string text) => Text = text;
        }
        private readonly MessageLabel m_MessageLabel = new();
        public string Message => m_MessageLabel.Text;
        public PopupData CurrentPopupData;
        public object ParentLayer { get; private set; }
        public bool Hiding { get; private set; }
        public bool StockLayoutRestored => m_ButtonsPanel.gameObject.GetComponent(typeof(UnityEngine.UI.HorizontalLayoutGroup)) != null &&
            m_ButtonsPanelParent.gameObject.GetComponent(typeof(UnityEngine.UI.LayoutElement)) is UnityEngine.UI.LayoutElement { preferredHeight: 40f };
        public float ButtonPanelHeight => ((UnityEngine.UI.LayoutElement)m_ButtonsPanelParent.gameObject.GetComponent(typeof(UnityEngine.UI.LayoutElement))).preferredHeight;
        private readonly InputButtonContainer m_ButtonsPanel = new();
        private readonly ButtonSlot m_ButtonsPanelParent = new();
        private readonly Dictionary<PopupData.EResult, Binding> m_Bindings = new();

        private void CleanupBindings()
        {
            Harmony.Prefix(nameof(CleanupBindings), this);
            m_Bindings.Clear();
        }

        private void ConfigurePopup()
        {
            foreach (var result in CurrentPopupData.ValidResults)
            {
                var key = result switch
                {
                    PopupData.EResult.Accept => CurrentPopupData.acceptButtonKeyOverride,
                    PopupData.EResult.ThirdOption => CurrentPopupData.thirdOptionButtonKeyOverride,
                    _ => CurrentPopupData.cancelButtonKeyOverride
                };
                m_Bindings.Add(result, new() { Pair = m_ButtonsPanel.AddPairBinding(key, 0, null, 0, -1, false, true) });
            }
            Harmony.Postfix(nameof(ConfigurePopup), this);
        }

        private void HandleVisible() => Harmony.Postfix(nameof(HandleVisible), this);

        private void HandleDialogResult(PopupData.EResult result)
        {
            if (CurrentPopupData != null && Harmony.Prefix(nameof(HandleDialogResult), this, result))
            {
                CurrentPopupData.HasResult = true;
                CurrentPopupData.PopupResult = result;
                Hide(false, false);
            }
        }

        public void Show(PopupData data)
        {
            CurrentPopupData = data;
            ParentLayer = new object();
            ConfigurePopup();
            HandleVisible();
        }

        public void Hide(bool immediate, bool forceImmediate)
        {
            Hiding = true;
            if (!forceImmediate) return;
            CleanupBindings();
            ParentLayer = null;
            CurrentPopupData = null;
            Hiding = false;
        }

        public Pair Pair(PopupData.EResult result) => m_Bindings[result].Pair;
        public void Click(PopupData.EResult result) => HandleDialogResult(result);
    }

    internal sealed class Binding
    {
        public Pair Pair;
    }

    internal sealed class Pair
    {
        public Button Button = new();
        public Button Label = new();
        public string Text;
    }

    internal sealed class InputButtonContainer
    {
        public UnityEngine.GameObject gameObject { get; } = new();
        private readonly Prefab m_ButtonPrefab = new();
        public InputButtonContainer() => gameObject.AddComponent(typeof(UnityEngine.UI.HorizontalLayoutGroup));
        public Pair AddPairBinding(string key, int input, Action callback, int eventType, int sibling, bool raw, bool wait)
        {
            object[] args = [key, raw];
            Harmony.Prefix(nameof(AddPairBinding), args);
            return new Pair { Text = (bool)args[1] ? key : "stock localization" };
        }
        public void SetDirty() { }
    }

    internal sealed class ButtonSlot
    {
        public UnityEngine.GameObject gameObject { get; } = new();
        public ButtonSlot() => ((UnityEngine.UI.LayoutElement)gameObject.AddComponent(typeof(UnityEngine.UI.LayoutElement))).preferredHeight = 40f;
    }

    internal sealed class Prefab
    {
        public ButtonRect transform { get; } = new();
    }

    internal sealed class ButtonRect
    {
        public ButtonSize rect { get; } = new();
    }

    internal sealed class ButtonSize
    {
        public float height => 40f;
    }

    internal sealed class Button
    {
        public bool Enabled = true;
        public void SetEnabled(bool value) => Enabled = value;
    }
}


namespace UnityEngine
{
    internal class Object
    {
        internal GameObject Owner;
        public static void DestroyImmediate(Object component, bool allowDestroyingAssets) => component.Owner.Remove(component);
    }

    internal sealed class GameObject
    {
        private readonly List<Object> components = new();
        public Object GetComponent(Type type) => components.Find(component => type.IsInstanceOfType(component));
        public Object AddComponent(Type type)
        {
            if (typeof(UI.LayoutGroup).IsAssignableFrom(type) && GetComponent(typeof(UI.LayoutGroup)) != null)
                return null;
            var component = (Object)Activator.CreateInstance(type, nonPublic: true);
            component.Owner = this;
            components.Add(component);
            return component;
        }
        internal void Remove(Object component) => components.Remove(component);
    }
}

namespace UnityEngine.UI
{
    internal enum TextAnchor { MiddleCenter }
    internal class LayoutGroup : Object
    {
        public object padding { get; set; }
        public TextAnchor childAlignment { get; set; }
        public float spacing { get; set; }
        public bool childControlWidth { get; set; }
        public bool childControlHeight { get; set; }
        public bool childForceExpandWidth { get; set; }
        public bool childForceExpandHeight { get; set; }
        public bool enabled { get; set; } = true;
    }

    internal sealed class HorizontalLayoutGroup : LayoutGroup { }
    internal sealed class VerticalLayoutGroup : LayoutGroup { }
    internal sealed class LayoutElement : Object
    {
        public float preferredHeight { get; set; }
    }
}
