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
            try { matchId = new Guid(parts[3]).ToString(); }
            catch (FormatException) { }
        }

        private static void ResetAuthority()
        {
            matchId = null;
            if (!ReferenceEquals(mask, null)) mask.SetValue(null, false);
        }

        private static void Outcome(AppGameOutcomeState __instance)
        {
            string id = matchId;
            if (id == null) return;
            var winner = __instance.Winner;
            var reason = __instance.EndGameReason;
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
}
