using System;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text;
using System.Threading;
using GwentGameplay;
using GwentUnity;
using GwentVisuals;
using HarmonyLib;
using MelonLoader;
using Newtonsoft.Json.Linq;
using RedTools;
using RedNetwork;
using UnityEngine;

[assembly: MelonInfo(typeof(RebornLan.Client), "Reborn LAN Core", "0.4.0", "GWENT Reborn")]
[assembly: MelonGame(null, null)]

namespace RebornLan
{
    public sealed class Client : MelonMod
    {
        private static volatile JObject status;
        private static volatile JObject receipt;
        private static volatile bool available;
        private static volatile bool installed;
        private static string endpoint;
        private static int polling;
        private static float nextPoll;
        private static string matchId;
        private static bool lastMenu;
        private bool announced;
        private static FieldInfo mask;

        public override void OnInitializeMelon()
        {
            int port;
            string token = Environment.GetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN");
            if (!int.TryParse(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP"), out port) ||
                port < 1 || port > 65535 || token == null || token.Length != 64)
                return;
            foreach (char c in token)
                if (!Uri.IsHexDigit(c)) return;

            var harmony = new HarmonyLib.Harmony("com.chartedkey.gwent-reborn.lan");
            try
            {
                var restoration = Type.GetType("GwentBetaRestorationMod.GameModeMask, GwentBetaRestorationMod", true);
                mask = restoration.GetField("SuppressServerMode", BindingFlags.Static | BindingFlags.Public);
                if (mask == null) throw new MissingFieldException("RestorationMod authority mask");
                endpoint = "http://127.0.0.1:" + port + "/" + token + "/control";
                Patch(harmony, typeof(PlayWithFriendController), "HandleGameInvitationReceived", "Incoming", null);
                Patch(harmony, typeof(AppPWFJoinLobbyState), "OnEnterState", "Entering", null);
                Patch(harmony, typeof(GwentApp), "ReturnToMenu", null, "ResetAuthority");
                Patch(harmony, typeof(AppPWFJoinLobbyState), "HandleLobbyNotFound", null, "ResetAuthority");
                Patch(harmony, typeof(AppPWFJoinLobbyState), "HandleGameDisrupted", null, "ResetAuthority");
                Patch(harmony, typeof(OnlineNetworkConnector), "HandleGameDisrupted", null, "ResetAuthority");
                Patch(harmony, typeof(AppGameOutcomeState), "GatherCombatResults", null, "Outcome");
                installed = true;
            }
            catch (Exception error)
            {
                harmony.UnpatchSelf();
                MelonLogger.Error("LAN core unavailable: " + error.GetType().Name);
            }
            if (installed) MatchTrace.Install();
        }

        private static void Patch(HarmonyLib.Harmony harmony, Type type, string method, string prefix, string postfix)
        {
            MethodInfo target = AccessTools.DeclaredMethod(type, method);
            if (ReferenceEquals(target, null)) throw new MissingMethodException(type.FullName, method);
            harmony.Patch(target, prefix == null ? null : new HarmonyMethod(AccessTools.DeclaredMethod(typeof(Client), prefix)),
                postfix == null ? null : new HarmonyMethod(AccessTools.DeclaredMethod(typeof(Client), postfix)));
        }

        private static bool AtMenu()
        {
            var app = ASingleton<GwentApp>.Instance;
            return app != null && app.Battle == null && !string.IsNullOrEmpty(endpoint);
        }

        public override void OnUpdate()
        {
            if (!installed) return;
            MatchTrace.Sample();
            bool menu = AtMenu();
            if (menu != lastMenu)
            {
                available = false;
                lastMenu = menu;
                nextPoll = 0;
            }
            if (Time.realtimeSinceStartup < nextPoll || Interlocked.Exchange(ref polling, 1) != 0) return;
            nextPoll = Time.realtimeSinceStartup + 1f;
            ThreadPool.QueueUserWorkItem(Poll, menu);
            if (!announced && status != null)
            {
                announced = true;
                MelonLogger.Msg("LAN gateway confirmed the local session.");
            }
        }

        private static void Poll(object state)
        {
            try
            {
                var response = Request(new JObject { ["op"] = "presence", ["state"] = (bool)state ? "menu" : "busy" });
                if (response["session"] == null)
                    throw new InvalidDataException("Gateway did not confirm the session.");
                status = response;
                available = true;
                JObject pending = receipt;
                if (pending != null)
                {
                    var result = Request(pending);
                    if (result["status"] != null || (string)result["error"] == "unknown_result")
                        receipt = null;
                }
            }
            catch
            {
                status = null;
                available = false;
            }
            finally { Interlocked.Exchange(ref polling, 0); }
        }

        public static bool CanInvite()
        {
            var current = status;
            return installed && available && AtMenu() && current != null &&
                (string)current["peer_state"] == "menu" && current["room"].Type == JTokenType.Null;
        }

        public static string InviteStatus()
        {
            var current = status;
            if (!installed || !available || current == null) return "LAN unavailable";
            return (string)current["peer_state"] == "busy" ? "Friend is busy" :
                (string)current["peer_state"] == "offline" ? "Friend is offline" : "Play with Friend";
        }

        public static void Invite()
        {
            if (!CanInvite()) return;
            ulong peer = ulong.Parse((string)status["peer"]);
            var manager = ASingleton<FriendMatchManager>.Instance;
            if (manager == null || !manager.IsInitialzied) return;
            manager.FriendToInvite = peer;
            manager.OnPlayWithFriend.Invoke();
        }

        private static bool Incoming()
        {
            return installed && available && AtMenu() && status != null;
        }

        private static void Entering(AppPWFJoinLobbyState __instance)
        {
            ResetAuthority();
            var field = AccessTools.DeclaredField(typeof(AppPWFJoinLobbyState), "m_gameInvitation");
            var invitation = field.GetValue(__instance) as GwentWebServiceClient.DTO.GameInvitation;
            Uri endpoint;
            if (invitation == null || !Uri.TryCreate(invitation.Endpoint, UriKind.Absolute, out endpoint)
                || endpoint.Host != "127.0.0.1" || endpoint.Scheme != "ws") return;
            string[] parts = endpoint.AbsolutePath.Split('/');
            if (parts.Length != 4 || parts[2] != "game") return;
            try
            {
                matchId = new Guid(parts[3]).ToString();
                MatchTrace.Start(matchId);
            }
            catch (FormatException) { }
        }

        private static void ResetAuthority()
        {
            MatchTrace.Stop();
            matchId = null;
            if (!ReferenceEquals(mask, null)) mask.SetValue(null, false);
        }

        private static void Outcome(AppGameOutcomeState __instance)
        {
            string id = matchId;
            if (id == null) return;
            var winner = __instance.Winner;
            var reason = __instance.EndGameReason;
            MatchTrace.Outcome(winner, reason);
            if (reason != EEndGameReason.PlayerForfeit && reason != EEndGameReason.Normal) return;
            var players = __instance.GameController.PlayerManager;
            var p1 = players.GetPlayer(EPlayerId.P1);
            var p2 = players.GetPlayer(EPlayerId.P2);
            if (p1 == null || p2 == null || (winner != EPlayerId.P1 && winner != EPlayerId.P2 && winner != EPlayerId.AllPlayers))
                return;
            receipt = new JObject { ["op"] = "receipt", ["match_id"] = id, ["outcome"] = new JObject {
                ["winner"] = winner == EPlayerId.P1 ? "p1" : winner == EPlayerId.P2 ? "p2" : "draw",
                ["rounds"] = new JArray(p1.Crowns, p2.Crowns),
                ["reason"] = reason == EEndGameReason.PlayerForfeit ? "conceded" : "completed",
            }};
        }

        private static JObject Request(JObject body)
        {
            var request = (HttpWebRequest)WebRequest.Create(endpoint);
            request.Method = "POST";
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = 4000;
            request.ReadWriteTimeout = 4000;
            request.ContentType = "application/json";
            byte[] data = Encoding.UTF8.GetBytes(body.ToString());
            request.ContentLength = data.Length;
            using (var stream = request.GetRequestStream()) stream.Write(data, 0, data.Length);
            using (var response = request.GetResponse())
            using (var reader = new StreamReader(response.GetResponseStream()))
                return JObject.Parse(reader.ReadToEnd());
        }
    }

    // Observes the native dispatcher and engine without changing their decisions.
    internal static class MatchTrace
    {
        private static readonly object Gate = new object();
        private static string match;
        private static string logFile;
        private static GameController controller;
        private static float nextSample;
        private const long MaxBytes = 512 * 1024;

        internal static void Install()
        {
            var harmony = new HarmonyLib.Harmony("com.chartedkey.gwent-reborn.lan-diagnostics");
            logFile = Environment.GetEnvironmentVariable("REBORN_LAN_CLIENT_LOG");
            Add(harmony, typeof(OnlineNetworkConnector), "SendCommand", "Sending", null, null);
            Add(harmony, typeof(RedLobbyManager), "ProcessBundle", "Bundle", "BundleResult", null);
            Add(harmony, typeof(ANetworkConnector), "ExecuteCommand", "Execute", null, "Executed");
            Add(harmony, typeof(ActionManager), "ApplyAction", null, "Applied", null);
            Add(harmony, typeof(RequestPlayCardAction), "ForceResolve", "BeforeResolve", "AfterResolve", null);
            Add(harmony, typeof(OnlineNetworkConnector), "GameFinishedHandler", "Finished", null, null);
        }

        private static void Add(HarmonyLib.Harmony harmony, Type type, string method, string prefix, string postfix, string finalizer)
        {
            try
            {
                var target = AccessTools.DeclaredMethod(type, method);
                if (ReferenceEquals(target, null)) throw new MissingMethodException(type.FullName, method);
                harmony.Patch(target, Hook(prefix), Hook(postfix), null, Hook(finalizer), null);
            }
            catch (Exception error)
            {
                MelonLogger.Warning("LAN diagnostic hook unavailable: " + method + " " + error.GetType().Name);
            }
        }

        private static HarmonyMethod Hook(string name)
        {
            if (name == null) return null;
            var method = new HarmonyMethod(AccessTools.DeclaredMethod(typeof(MatchTrace), name));
            method.priority = Priority.Last;
            return method;
        }

        internal static void Start(string id)
        {
            match = id;
            nextSample = 0;
            Write("lobby_enter");
        }

        internal static void Stop()
        {
            Write("lobby_exit");
            match = null;
            controller = null;
        }

        internal static void Outcome(EPlayerId winner, EEndGameReason reason)
        {
            Write("outcome winner=" + (int)winner + " reason=" + (int)reason);
        }

        private static void Write(string detail)
        {
            var id = match;
            if (id == null) return;
            try
            {
                lock (Gate)
                {
                    if (string.IsNullOrEmpty(logFile)) return;
                    var file = new FileInfo(logFile);
                    if (file.Exists && (file.Attributes & FileAttributes.ReparsePoint) != 0) return;
                    if (file.Exists && file.Length >= MaxBytes)
                    {
                        var previous = logFile + ".1";
                        if (File.Exists(previous)) File.Delete(previous);
                        File.Move(logFile, previous);
                    }
                    File.AppendAllText(logFile, DateTime.UtcNow.ToString("o") + " match=" + id + " " + detail + "\n");
                }
            }
            catch (Exception) { }
        }

        private static bool Significant(int action)
        {
            return action != 0 && ((action >= 100 && action <= 112) || action == 115 ||
                (action >= 400 && action <= 409) || (action >= 900 && action <= 902));
        }

        private static int ActionId(string raw)
        {
            int value = 0;
            if (raw != null)
                for (int i = 0; i < raw.Length && i < 5; i++)
                {
                    char c = raw[i];
                    if (c == ';') return i == 0 ? 0 : value;
                    if (c < '0' || c > '9') return 0;
                    value = 10 * value + c - '0';
                }
            return 0;
        }

        private static int BundleAction(RedBundle bundle)
        {
            if (bundle.TypeID != 0 || bundle.CommandID != 0) return 0;
            var data = bundle.Payload;
            if (data == null || data.Length < 3) return 0;
            // Decode only the first numeric UTF-16LE field; no card, target or
            // other payload parameter is retained or written to the log.
            int value = 0;
            for (int i = 1; i + 1 < data.Length && i <= 9; i += 2)
            {
                if (data[i + 1] != 0) return 0;
                int c = data[i];
                if (c == 59) return i == 1 ? 0 : value;
                if (c < 48 || c > 57) return 0;
                value = 10 * value + c - 48;
            }
            return 0;
        }

        private static void Sending(OnlineNetworkConnector __instance, IGameCommand __0, Target __1, EPlayerId __2)
        {
            if (match == null) return;
            try
            {
                var game = __0 as GwentCommand;
                if (game == null) return;
                var action = ActionId(game.Message);
                if (Significant(action))
                    Write("send_begin action=" + action + " local=" + (int)__instance.PlayerId +
                        " target=" + (int)__1 + " targetPlayer=" + (int)__2);
            }
            catch (Exception) { }
        }

        private static void Bundle(RedBundle __0, out bool __state)
        {
            __state = false;
            if (match == null) return;
            try
            {
                var action = BundleAction(__0);
                if (!Significant(action)) return;
                __state = true;
                Write("bundle_in seq=" + __0.BundleID + " sender=" +
                    (__0.Sender == null ? -1 : __0.Sender.PlayerID) + " target=" + (int)__0.Target +
                    " targetPlayer=" + __0.TargetPlayerID + " action=" + action);
            }
            catch (Exception) { }
        }

        private static void BundleResult(RedBundle __0, bool __state, bool __result)
        {
            if (__state) Write("bundle_dispatch seq=" + __0.BundleID + " accepted=" + __result);
        }

        private static void Execute(ANetworkConnector __instance, string __0, EPlayerId __1, out int __state)
        {
            __state = 0;
            if (match == null || !(__instance is OnlineNetworkConnector)) return;
            try
            {
                controller = __instance.GameInstance.GameController;
                var action = ActionId(__0);
                if (!Significant(action)) return;
                __state = action;
                Write("execute_begin action=" + action + " sender=" + (int)__1 + " local=" +
                    (int)__instance.PlayerId + " authority=" + __instance.HasAuthority +
                    " paused=" + controller.IsLogicPaused);
            }
            catch (Exception) { }
        }

        private static Exception Executed(Exception __exception, int __state)
        {
            if (__state != 0)
                Write("execute_end action=" + __state + " result=" +
                    (__exception == null ? "accepted" : __exception.GetType().Name));
            return __exception;
        }

        private static void Applied(AAction __0)
        {
            if (match == null || controller == null || __0 == null || !Significant((int)__0.ActionID)) return;
            try
            {
                var player = __0 as APlayerAction;
                Write("applied action=" + (int)__0.ActionID + " player=" +
                    (player == null ? 0 : (int)player.PlayerId));
            }
            catch (Exception) { }
        }

        private static void BeforeResolve(RequestPlayCardAction __instance) { Request("force_before", __instance); }
        private static void AfterResolve(RequestPlayCardAction __instance) { Request("force_after", __instance); }

        private static void Request(string stage, RequestPlayCardAction action)
        {
            if (match == null || controller == null) return;
            try
            {
                Write(stage + " request=" + action.Id + " player=" + (int)action.PlayerId +
                    " targetPlayer=" + (int)action.TargetPlayer + " fulfilled=" + action.IsFulfilled() +
                    " expired=" + action.Expired + " passed=" + action.PlayerPassed);
            }
            catch (Exception) { }
        }

        internal static void Sample()
        {
            if (match == null || Time.realtimeSinceStartup < nextSample) return;
            nextSample = Time.realtimeSinceStartup + 2f;
            try
            {
                if (controller == null)
                {
                    var app = ASingleton<GwentApp>.Instance;
                    if (app != null && app.Battle != null)
                        controller = app.Battle.Game.GameController;
                }
                var game = controller;
                if (game == null) return;
                Write("state authority=" + game.HasAuthority + " state=" + game.StateMachine.GetCurrentStateID() +
                    " paused=" + game.IsLogicPaused + " currentPlayer=" + (int)game.PlayerManager.CurrentPlayerId +
                    " pauses=" + game.PauseRequests.Count);
                foreach (var request in game.RequestManager.Requests)
                {
                    var play = request as RequestPlayCardAction;
                    if (play != null) Request("play_request", play);
                }
            }
            catch (Exception) { }
        }

        private static void Finished(LobbyEventArgs __1)
        {
            if (match != null && __1 != null) Write("game_finished status=" + (int)__1.Status);
        }
    }
}
