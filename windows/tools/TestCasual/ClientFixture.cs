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

        private void OnCasualPanelPressed()
        {
            if (Harmony.Prefix(nameof(OnCasualPanelPressed), this)) DeckSelections++;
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
        public bool messageIsLocKey = true;
        public string acceptButtonKeyOverride = string.Empty;
        public string thirdOptionButtonKeyOverride = string.Empty;
        public bool HasResult;
        public EResult PopupResult;
    }

    internal sealed class PopupPanel
    {
        public PopupControl Control { get; } = new();
        public int Errors { get; private set; }
        public void ShowPopupGeneric(PopupData data) => Control.Show(data);
        public void ClosePopup(PopupData data) => Control.CurrentPopupData = null;
        public void ShowAcceptPopup(string title, string message, bool uber, bool titleKey, bool messageKey) => Errors++;
    }

    internal sealed class PopupControl
    {
        public PopupData CurrentPopupData;
        private readonly object m_ButtonsPanel = null;
        private readonly Dictionary<PopupData.EResult, Binding> m_Bindings = new();

        private void CleanupBindings()
        {
            Harmony.Prefix(nameof(CleanupBindings));
            m_Bindings.Clear();
        }

        private void UpdateButtonPanel()
        {
            CleanupBindings();
            foreach (var result in CurrentPopupData.ValidResults) m_Bindings.Add(result, new());
            Harmony.Postfix(nameof(UpdateButtonPanel), this);
        }

        private void HandleDialogResult(PopupData.EResult result)
        {
            object[] input = [this, result, null];
            if (Harmony.Prefix(nameof(HandleDialogResult), input) && !CurrentPopupData.HasResult)
            {
                CurrentPopupData.HasResult = true;
                CurrentPopupData.PopupResult = result;
            }
            Harmony.Postfix(nameof(HandleDialogResult), input[2]);
        }

        public void Show(PopupData data)
        {
            CurrentPopupData = data;
            UpdateButtonPanel();
        }

        public Pair Pair(PopupData.EResult result) => m_Bindings[result].Pair;
        public void Click(PopupData.EResult result) => HandleDialogResult(result);
    }

    internal sealed class Binding
    {
        public Pair Pair = new();
    }

    internal sealed class Pair
    {
        public Button Button = new();
        public Button Label = new();
        public string Text;
        public void SetText(string text, bool raw) => Text = raw ? text : null;
    }

    internal sealed class Button
    {
        public bool Enabled = true;
        public void SetEnabled(bool value) => Enabled = value;
    }
}
