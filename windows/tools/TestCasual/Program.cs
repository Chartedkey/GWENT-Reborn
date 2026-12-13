using System.Reflection;
using CrimsonUI;
using GwentUnity;
using HarmonyLib;

AppDomain.CurrentDomain.AssemblyResolve += (_, request) =>
    new AssemblyName(request.Name).Name is "UnityEngine.UI" or "UnityEngine.CoreModule"
        ? typeof(PopupControl).Assembly : null;
var mod = Assembly.LoadFrom(Path.GetFullPath(args.Single()));
var hooks = mod.GetType("GwentAI.Practice.LocalCasual", throwOnError: true);
var match = mod.GetType("GwentAI.Practice.CasualMatch", throwOnError: true);
var ready = match.GetField("s_Active", BindingFlags.Static | BindingFlags.NonPublic);
var harmony = new Harmony();
var log = new List<string>();
Environment.SetEnvironmentVariable("GWENT_AI_CASUAL", "0");
Invoke("Install", harmony, (Action<string>)log.Add);
Require(harmony.Hooks.Count == 0, "opt-out leaves the client alone");
Environment.SetEnvironmentVariable("GWENT_AI_CASUAL", "1");
Invoke("Install", harmony, (Action<string>)log.Add);
Require(harmony.Hooks.Count == 12 && log.Count == 0, "native hooks resolve on install");

var menu = new AppMainMenuMultiplayerState();
var panel = GwentUIManager.Instance.PopupManager;
menu.OpenFriendTile();
Require(menu.StockFriendTileActions == 1, "the offline Friend Match tile keeps its original behavior");
Require(!menu.Open() && panel.Errors == 1, "failed AI initialization blocks Casual");
ready.SetValue(null, true);
Require(!menu.Open() && panel.Control.CurrentPopupData?.title == "Choose Opponent", "open mode choice: " + string.Join(" | ", log));
Require(panel.Control.Pair(PopupData.EResult.Accept).Text == "PLAY VS AI" &&
    panel.Control.Pair(PopupData.EResult.Cancel).Text == "CANCEL" &&
    !panel.Control.StockLayoutRestored && panel.Control.ButtonPanelHeight == 140f,
    "three native raw-text rows with room to fit");
var friend = panel.Control.Pair(PopupData.EResult.ThirdOption);
Require(friend.Text == "PLAY WITH FRIEND" && !friend.Button.Enabled && !friend.Label.Enabled, "friend is disabled");
panel.Control.Click(PopupData.EResult.ThirdOption);
Require(!panel.Control.CurrentPopupData.HasResult && menu.DeckSelections == 0, "friend input cannot dispatch");
panel.Control.Click(PopupData.EResult.Cancel);
Require(menu.DeckSelections == 0 && panel.Control.ParentLayer == null && !panel.Control.Hiding &&
    panel.Control.StockLayoutRestored, "cancel closes the popup and restores the native layout");
Require(!menu.Open(), "menu can be opened again");
panel.Control.Click(PopupData.EResult.Accept);
Require(menu.DeckSelections == 1, "play dispatches through the original deck picker exactly once");
panel.Control.Click(PopupData.EResult.Accept);
Require(menu.DeckSelections == 1, "duplicate acceptance cannot dispatch another action");
menu.Open();
menu.Leave();
Require(panel.Control.CurrentPopupData == null, "leaving the menu clears the popup");
menu.Open();
panel.Control.Click(PopupData.EResult.Accept);
Require(menu.DeckSelections == 2, "subsequent matches can select a deck");

var quick = new AppMatchSetupState();
var search = new BaseMatchmakingState { GameType = GameType.quick, Setup = quick };
quick.m_MatchmakingState = search;
var nativePicker = new MatchSetupPanel();
quick.Show(nativePicker);
Require(quick.DeckPicker == 1 && nativePicker.Neutral, "Casual always opens the native deck choice");
nativePicker.MainButtonVisible = true;
nativePicker.MenuStateParchment.SearchAnimationPending = true;
search.CancelMatchmaking();
Require(quick.DeckPicker == 2 && search.Cancelled == 1, "native search cancel goes to deck selection");
Require(!nativePicker.MainButtonVisible && !nativePicker.MenuStateParchment.SearchAnimationPending,
    "the old search button and animation cannot survive cancellation");
search.CurrentState = MatchmakingState.Found;
search.m_LeavingToGame = true;
Invoke("Recover", search);
Require(quick.DeckPicker == 3 && !search.m_LeavingToGame && panel.Errors == 2, "failed start resets partial battle and returns to deck selection");
Require(!(bool)Invoke("NetworkPrefix", search) && quick.DeckPicker == 4, "Casual cannot fall back to network matchmaking");
ready.SetValue(null, false);
Require(!(bool)Invoke("AvailabilityPrefix", search) && quick.DeckPicker == 5, "missing seat blocks remote config and search");

var other = new BaseMatchmakingState { GameType = GameType.ranked };
Require((bool)Invoke("NetworkPrefix", other) && (bool)Invoke("AvailabilityPrefix", other) && other.Cancelled == 0,
    "non-Casual matchmaking is unchanged");
var practice = new AppMatchSetupState();
practice.Cancelled();
Require(practice.StockDeckReady == 1 && practice.DeckPicker == 0, "Practice is unchanged");
var casual = mod.GetType("GwentAI.Practice.Casual");
var kind = casual.GetMethod("RecordKind");
Require(Equals(kind.Invoke(null, [false, true]), "casual") && Equals(kind.Invoke(null, [false, false]), "practice"),
    "existing history distinguishes Casual and Practice");
var step = casual.GetMethod("Next");
Require(step.Invoke(null, [true, true, 0.1, 3.0]).ToString() == "Wait" &&
        step.Invoke(null, [true, true, 25.0, 25.0]).ToString() == "Start" &&
        step.Invoke(null, [false, true, 25.0, 3.0]).ToString() == "Drop", "wait is bounded and cancellation wins");
Environment.SetEnvironmentVariable("REBORN_LAN_HTTP", "1");
ready.SetValue(null, true);
RebornLan.Client.Confirmed = true;
RebornLan.Client.Busy = true;
menu.Open();
friend = panel.Control.Pair(PopupData.EResult.ThirdOption);
Require(!friend.Button.Enabled && !friend.Label.Enabled && friend.Text == "PLAY WITH FRIEND", "busy guest cannot be invited: " + friend.Text + " " + string.Join(" | ", log));
panel.Control.Click(PopupData.EResult.ThirdOption);
Require(RebornLan.Client.Invites == 0, "busy guest dispatch blocked");
panel.Control.Click(PopupData.EResult.Cancel);
RebornLan.Client.Busy = false;
menu.Open();
friend = panel.Control.Pair(PopupData.EResult.ThirdOption);
Require(friend.Button.Enabled && friend.Label.Enabled, "confirmed session enables friend");
RebornLan.Client.BeforeInvite = () => Require(panel.Control.ParentLayer == null && !panel.Control.Hiding,
    "the choice fully releases input before dispatching an invitation");
panel.Control.Click(PopupData.EResult.ThirdOption);
Require(RebornLan.Client.Invites == 1 && menu.DeckSelections == 2, "friend uses the original adapter invitation path");
menu.OpenFriendTile();
Require(RebornLan.Client.Invites == 2 && menu.StockFriendTileActions == 1, "the PLAY tile uses the same LAN invitation path");
RebornLan.Client.Busy = true;
menu.OpenFriendTile();
Require(RebornLan.Client.Invites == 2 && menu.StockFriendTileActions == 1, "the PLAY tile cannot invite a busy peer");
RebornLan.Client.Busy = false;
menu.Open();
panel.Control.Click(PopupData.EResult.Accept);
Require(menu.DeckSelections == 3, "confirmed LAN session preserves Play vs AI");
Environment.SetEnvironmentVariable("REBORN_LAN_HTTP", null);
Require(log.Count == 0, "no hook errors");
Console.WriteLine("PASS: packaged Casual hooks, disabled friend, cancel, repeated selection, local recovery, bounded search and Practice isolation.");

object Invoke(string name, params object[] values) =>
    hooks.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic).Invoke(null, values);

static void Require(bool expected, string scenario)
{
    if (!expected) throw new InvalidOperationException(scenario);
}
