using System.Reflection;

namespace UnityEngine
{
    public static class Application
    {
        public static bool QuitCalled;
        public static void Quit() => QuitCalled = true;
    }
}

namespace HarmonyLib
{
    internal sealed class HarmonyMethod(MethodInfo method)
    {
        public MethodInfo Method => method;
    }

    internal sealed class Harmony
    {
        public static Dictionary<string, (MethodInfo Prefix, MethodInfo Postfix)> Hooks { get; } = new();

        public void Patch(MethodBase method, HarmonyMethod prefix, HarmonyMethod postfix, HarmonyMethod transpiler,
                          HarmonyMethod finalizer) => Hooks.Add(method.Name, (prefix?.Method, postfix?.Method));
    }
}

namespace GwentUnity.AppLogin
{
    internal sealed class Connect { private void StartLogin() { } }
    internal sealed class UserEngagement { private void OnEnterState(int previous) { } }
}

namespace GwentUnity
{
    using CrimsonUI;

    internal sealed class GwentUIManager
    {
        public static GwentUIManager Instance { get; } = new();
        public PopupPanel PopupManager { get; } = new();
    }
}

namespace CrimsonUI
{
    using HarmonyLib;

    internal class PopupData
    {
        public enum EResult { Accept, Cancel }
        public string title = "";
        public string message = "";
        public bool titleIsLocKey = false;
        public bool messageIsLocKey = false;
        public bool isUber = false;
        public EResult PopupResult;
        public bool HasResult;
        public readonly List<EResult> ValidResults = [];
    }

    internal sealed class InputFieldPopupData : PopupData
    {
        public string InitialText = "";
        public string ResultText;
    }

    internal sealed class PopupPanel
    {
        public PopupControl Control { get; } = new();
        public void ShowPopupGeneric(PopupData data) => Control.Show(data);
    }

    internal sealed class PopupControl
    {
        public PopupData CurrentPopupData;
        private sealed class Binding { public readonly ButtonPair Pair = new(); }
        private readonly Dictionary<PopupData.EResult, Binding> m_Bindings = new();
        private readonly InputFieldControl m_InputFieldControl = new();
        public string Text { set => m_InputFieldControl.Text = value; }
        public ButtonPair Pair(PopupData.EResult result) => m_Bindings[result].Pair;

        public void Show(PopupData data)
        {
            CurrentPopupData = data;
            m_Bindings.Clear();
            foreach (var result in data.ValidResults)
                m_Bindings.Add(result, new());
            UpdateButtonPanel();
        }
        private void UpdateButtonPanel() => Harmony.Hooks[nameof(UpdateButtonPanel)].Postfix.Invoke(null, [this]);
        private void RefreshPopUpText() { }
        private void HandleDialogResult(PopupData.EResult result)
        {
            var args = new object[] { this, result, null };
            var hooks = Harmony.Hooks[nameof(HandleDialogResult)];
            if ((bool)hooks.Prefix.Invoke(null, args))
            {
                CurrentPopupData.PopupResult = result;
                CurrentPopupData.HasResult = true;
                ((InputFieldPopupData)CurrentPopupData).ResultText = m_InputFieldControl.Text;
            }
            hooks.Postfix.Invoke(null, [args[2]]);
        }
        public void Click(PopupData.EResult result) => HandleDialogResult(result);
    }

    internal sealed class InputFieldControl { public string Text { get; set; } }
    internal sealed class ButtonPair
    {
        public string Text { get; private set; }
        public void SetText(string text, bool literal) => Text = text;
    }
}
