// W4.7.2. Bind an isolated presentation model to the original outcome carousel.
// It never goes through the player's notification, inventory or reward services.
using System;
using System.Net;
using System.Reflection;
using System.Threading;
using GwentGameplay;
using GameplayVisuals.Battle;
using GwentUnity;
using GwentVisuals;
using HarmonyLib;
using MelonLoader;
using Newtonsoft.Json.Linq;
using RedTools;
using UnityEngine;

namespace RebornLan
{
    internal static class ResultView
    {
        private static GOGNotification Notice(ContextTag tag, NotificationType type, JToken payload)
        {
            return new GOGNotification { Context = new GwentUnity.Context { Tag = tag },
                                         Type = type, PayloadData = payload };
        }

        internal static void Populate(MatchRewardData data, JObject view)
        {
            foreach (var tag in new [] { ContextTag.profile_progress_reward,
                                         ContextTag.tier_progress_reward, ContextTag.game_finish_reward })
            {
                var pack = (JObject)view["packs"][tag.ToString()];
                var promise = new JObject();
                foreach (string field in new [] { "currencies_added", "cards_added", "items_added" })
                    promise[field] = ((JArray)pack[field]).Count;
                if ((int)promise["currencies_added"] > 0)
                    data.RegisterCurrenciesAdded(Notice(tag, NotificationType.currencies_added, pack));
                if ((int)promise["cards_added"] > 0)
                    data.RegisterCardsAdded(Notice(tag, NotificationType.cards_added, pack));
                if ((int)promise["items_added"] > 0)
                    data.RegisterItemsAdded(Notice(tag, NotificationType.items_added, pack));
                data.RegisterRewardPromise(Notice(tag, NotificationType.reward_promise, promise));
            }
            data.RegisterProfileProgress(Notice(ContextTag.profile_progress_reward,
                                                NotificationType.profile_progress, view["progress"]));
            if (!data.MatchDataComplete) throw new InvalidOperationException("Incomplete W4 receipt");
        }
    }

    public sealed partial class Client
    {
        private sealed class PendingResult
        {
            internal AppGameOutcomeState State;
            internal string Report, Account, Winner;
            internal float Deadline, Retry;
            internal volatile bool Stop;
            internal volatile JObject Reply;
        }

        private static PendingResult pendingResult;
        private static AppGameOutcomeState displayed;
        private static string dailyLine;

        private static void InstallResults()
        {
            var hooks = new HarmonyLib.Harmony("com.chartedkey.gwent-reborn.results");
            try
            {
                Patch(hooks, typeof(AppGameOutcomeState), "OnLeaveState", "LeaveResults", null);
                Patch(hooks, typeof(AppGameOutcomeState), "SetupOutcomeScreenForRegularGame", null, "BeginResults");
            }
            catch (Exception e)
            {
                hooks.UnpatchSelf();
                MelonLogger.Warning("[W4] Results unavailable " + e.GetType().Name);
            }
        }

        private static string CasualReport(GameController controller)
        {
            // Casual and Practice use the same local battle type. Require the exact AI
            // recorder, its Casual marker and its controller, never the newest file.
            var type = AccessTools.TypeByName("GwentAI.Practice.PracticeAI");
            if (type == null) return null;
            var record = AccessTools.Field(type, "s_Record").GetValue(null);
            if (record == null || !ReferenceEquals(AccessTools.Field(record.GetType(), "m_Game").GetValue(record), controller)
                || AccessTools.Field(record.GetType(), "m_Casual").GetValue(record) == null
                || AccessTools.Field(record.GetType(), "m_Arena").GetValue(record) != null) return null;
            return (string)AccessTools.Property(type, "RecordFile").GetValue(null, null);
        }

        private static void BeginResults(AppGameOutcomeState __instance)
        {
            try
            {
                var state = __instance;
                var config = schedule;
                if (config == null || config["account"] == null || pendingResult != null ||
                    state.FlowPaused || state.RewardState != null ||
                    state.LevelState != null || (state.EndGameReason != EEndGameReason.Normal &&
                    state.EndGameReason != EEndGameReason.PlayerForfeit)) return;
                var profile = Singleton<ProfileManager>.Instance;
                string account = (string)config["account"];
                if (profile.CurrentUser == null || profile.CurrentUser.Id.ToString() != account) return;
                bool friend = state.GameInstance.IsMultiplayer;
                if (friend && (state.BattleInstance.Definition.BattleType != BattleDefinition.EBattleType.Friend ||
                               String.IsNullOrEmpty(matchId))) return;
                string report = friend ? "friend/" + matchId : CasualReport(state.GameController);
                if (String.IsNullOrEmpty(report)) return;
                float now = Time.realtimeSinceStartup;
                var ticket = new PendingResult { State = state, Report = report, Account = account,
                    Winner = state.Winner == EPlayerId.AllPlayers ? "draw" :
                        state.Winner == (friend ? EPlayerId.P1 : state.GameController.PlayerManager.LocalPlayerId)
                            ? "p1" : "p2",
                    Deadline = now + 4f, Retry = now + 1f };
                // GET triggers the existing history importer, including for a solo launcher.
                if (!friend) profile.UpdateUserProfile();
                if (!ThreadPool.QueueUserWorkItem(ReadResult, ticket)) return;
                pendingResult = ticket;
                // The pinned client increments its pause counter on false, releases on true.
                // Hold only the intro, never block Unity's update or networking threads.
                state.FlowPaused = false;
                Trace("w472_pending");
            }
            catch (Exception e) { MelonLogger.Warning("[W4] Result setup " + e.GetType().Name); }
        }

        private static void ReadResult(object value)
        {
            var ticket = (PendingResult)value;
            try
            {
                var request = new JObject { ["op"] = "w472.result", ["report"] = ticket.Report };
                for (int i = 0; i < 40 && !ticket.Stop; i++)
                {
                    var reply = Request(request);
                    if ((string)reply["account"] == ticket.Account && (string)reply["report"] == ticket.Report &&
                        (string)reply["result"]["winner"] == ticket.Winner)
                    {
                        ticket.Reply = reply;
                        return;
                    }
                    Thread.Sleep(100);
                }
            }
            catch (WebException e) { if (e.Response != null) e.Response.Close(); }
            catch (Exception) { } // Main thread handles the bounded fallback.
        }

        private static void LeaveResults(AppGameOutcomeState __instance)
        {
            if (pendingResult != null && pendingResult.State == __instance)
            {
                pendingResult.Stop = true;
                pendingResult = null;
            }
            displayed = null;
            dailyLine = null;
        }

        private static void UpdateResults()
        {
            var ticket = pendingResult;
            if (ticket == null) return;
            var state = ticket.State;
            var reply = ticket.Reply;
            float now = Time.realtimeSinceStartup;
            if (reply == null && now < ticket.Deadline)
            {
                if (now >= ticket.Retry)
                {
                    ticket.Retry = float.PositiveInfinity;
                    try { Singleton<ProfileManager>.Instance.UpdateUserProfile(); }
                    catch (Exception) { Trace("w472_retry_failed"); }
                }
                return;
            }
            ticket.Stop = true;
            pendingResult = null;
            try
            {
                if (reply == null) { Trace("w472_timeout"); return; }
                var profile = Singleton<ProfileManager>.Instance;
                if (profile.CurrentUser.Id.ToString() != ticket.Account || state.GameController == null ||
                    state.RewardState != null || state.LevelState != null) return;
                var manager = new MatchRewardManager();
                var data = new MatchRewardData(GwentApp.Logger, manager, ticket.Report);
                ResultView.Populate(data, reply);
                var rewards = AccessTools.DeclaredMethod(typeof(AppGameOutcomeState), "CreateRewardsState");
                var experience = AccessTools.DeclaredMethod(typeof(AppGameOutcomeState), "CreateExperienceState");
                if (rewards == null || experience == null) return;
                rewards.Invoke(state, null);
                state.RewardState.SetMatchRewardData(data);
                experience.Invoke(state, null);
                state.LevelState.SetMatchRewardData(data);
                int ore = 0;
                foreach (int award in (JArray)reply["quests"]) ore += award;
                if (ore > 0) dailyLine = "Ежедневные задания   +" + ore + " руды";
                displayed = state;
                if (ticket.Report.StartsWith("friend/", StringComparison.Ordinal))
                {
                    Trace("w49_ready");
                    profile.UpdateUserProfile();
                }
                Trace("w472_ready");
            }
            catch (Exception e) { MelonLogger.Warning("[W4] Result view " + e.GetType().Name); }
            finally
            {
                if (state.GameController != null && state.FlowPaused) state.FlowPaused = true;
            }
        }

        private static void DrawDaily()
        {
            if (displayed == null || dailyLine == null || !displayed.RewardState.UIRewards.gameObject.activeInHierarchy) return;
            float s = Mathf.Min(Screen.width / 1280f, Screen.height / 720f);
#if MAC_WINE
            if (Panel.Ready())
            {
                var old = GUI.color;
                try
                {
                    GUI.color = new Color(.035f, .065f, .06f, .96f);
                    GUI.DrawTexture(new Rect(Screen.width*.5f-190*s,Screen.height-107*s,380*s,36*s),Texture2D.whiteTexture);
                    Panel.Text(dailyLine, Screen.width*.5f-180*s, Screen.height-101*s, 360*s, s, Gold, true);
                }
                finally { GUI.color = old; }
                return;
            }
#endif
            var style = new GUIStyle(GUI.skin.box);
            style.fontSize = Mathf.RoundToInt(19*s);
            style.normal.textColor = Gold;
            style.alignment = TextAnchor.MiddleCenter;
            GUI.Box(new Rect(Screen.width*.5f-190*s,Screen.height-107*s,380*s,36*s),dailyLine,style);
        }
    }
}
