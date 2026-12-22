// Read-only W4 menu. All profile and wallet requests use the established game services.
using System;
using System.Net;
using GwentVisuals;
using GwentGameplay;
using GwentUnity;
using Newtonsoft.Json.Linq;
using RedTools;
using UnityEngine;

namespace RebornLan
{
    public sealed partial class Client
    {
        private static volatile JObject schedule;
        private static bool visible, expanded, awaitingReturn, disabled;
        private static int drawnLevel = -1, drawnXp, drawnCrowns;
        private static float fraction;
        private static int refreshes, lastLevel;
        private static float refreshAt;
        private static int nextPlan;
        private static string caption, details;
        private static GUIStyle normal, title;
        private static readonly Color Gold = new Color(1f, .8f, .43f);
        private static readonly Color Ivory = new Color(1f, .95f, .8f);

        // Executed on the existing HTTP worker. Never forward a plan request to the peer.
        private static void ReadPlan()
        {
            if (schedule != null || (nextPlan != 0 && unchecked(Environment.TickCount - nextPlan) < 0)) return;
            try { schedule = Request(new JObject { ["op"] = "w471.plan" }); }
            catch (Exception e)
            {
                var error = e as WebException;
                if (error != null && error.Response != null) error.Response.Close();
                nextPlan = unchecked(Environment.TickCount + 15000);
            }
        }

        private static void TrackReturn()
        {
            awaitingReturn = true;
            refreshes = 0;
        }

        private static void ProgressUpdate(bool menu)
        {
            visible = false;
            if (disabled) return;
            try
            {
                var config = schedule;
                if (config == null || config["account"] == null) return;
                var app = ASingleton<GwentApp>.Instance;
                if (app == null || app.Battle != null) { expanded = false; return; }
                if (!menu && !awaitingReturn && refreshes == 0) return;
                if (!Singleton<ProfileManager>.IsSpawned || !Singleton<InventoryManager>.IsSpawned) return;
                var profile = Singleton<ProfileManager>.Instance;
                var user = profile.CurrentUser;
                if (user == null || user.Progress == null || user.Id.ToString() != (string)config["account"]) return;
                float now = Time.realtimeSinceStartup;
                if (awaitingReturn || (menu && !lastMenu))
                {
                    awaitingReturn = false;
                    refreshAt = now + .25f;
                    refreshes = 2;  // A report may finish writing after the first menu frame.
                }
                if (menu && Input.GetKeyDown(KeyCode.F8))
                {
                    expanded = !expanded;
                    if (expanded && refreshes == 0) refreshes = 1;
                }
                if (menu && profile.ProgressBarExpiresLeft.TotalSeconds <= 0 && refreshes == 0)
                    refreshes = 1;
                if (now >= refreshAt && refreshes > 0 && Singleton<InventoryManager>.Instance.IsInitialized)
                {
                    --refreshes;
                    refreshAt = now + (refreshes > 0 ? 3f : 8f);
                    profile.UpdateUserProfile();
                    Singleton<InventoryManager>.Instance.FetchUserCurrencies();
                }
                if (user.Progress.Level != lastLevel)
                {
                    bool changed = lastLevel != 0;
                    lastLevel = user.Progress.Level;
                    if (changed) profile.UserProgressUpdated.Invoke(user);
                }
                if (!menu) { expanded = false; return; }
                int level = user.Progress.Level;
                if (level < 1 || level > ((JArray)config["levels"]).Count) return;
                if (level != drawnLevel || user.Experience != drawnXp || user.Progress.CrownPieces != drawnCrowns)
                {
                    drawnLevel = level;
                    drawnXp = user.Experience;
                    drawnCrowns = user.Progress.CrownPieces;
                    ProgressText.Format(config, level, drawnXp, drawnCrowns, out caption, out details, out fraction);
                }
                visible = true;
            }
            catch (Exception) { DisablePanel(); }
        }

        private static void DisablePanel()
        {
            disabled = true;
            visible = false;
            MelonLoader.MelonLogger.Warning("[W4] Progress panel unavailable");
        }

        // A non-interactive label cannot intercept menu clicks. Use F8 to expand.
        public override void OnGUI()
        {
            if (!installed || UnityEngine.Event.current.type != EventType.Repaint) return;
            if (dailyLine != null)
            {
                try { DrawDaily(); }
                catch (Exception) { dailyLine = null; }
            }
            if (!visible || disabled) return;
            var saved = GUI.color;
            try
            {
                if (normal == null)
                {
                    normal = new GUIStyle(GUI.skin.label);
                    normal.padding = new RectOffset();
                    normal.normal.textColor = Ivory;
                    title = new GUIStyle(normal);
                    title.normal.textColor = Gold;
                }
                float s = Mathf.Min(Screen.width / 1280f, Screen.height / 720f);
                // Keep the game logo, navigation and native resource strip clear at 16:9.
                float x = Screen.width * .5f - 188*s, y = 10*s, w = 366*s;
                bool show = expanded || new Rect(x,y,w,42*s).Contains(UnityEngine.Event.current.mousePosition);
                float h = (show ? 300 : 42)*s;
                normal.fontSize = Mathf.RoundToInt(19*s);
                title.fontSize = Mathf.RoundToInt(20*s);
                GUI.color = new Color(.035f, .065f, .06f, .96f);
                GUI.DrawTexture(new Rect(x,y,w,h), Texture2D.whiteTexture);
                GUI.color = new Color(.37f, .29f, .16f);
                GUI.DrawTexture(new Rect(x,y+39*s,w,3*s), Texture2D.whiteTexture);
                GUI.color = Gold;
                GUI.DrawTexture(new Rect(x,y+39*s,w*fraction,3*s), Texture2D.whiteTexture);
                GUI.color = Color.white;
                GUI.Label(new Rect(x+14*s,y+7*s,w-28*s,30*s),caption,title);
                GUI.Label(new Rect(x+w-45*s,y+7*s,43*s,30*s),"F8",normal);
                if (show)
                    GUI.Label(new Rect(x+14*s,y+45*s,w-26*s,h-50*s),details,normal);
            }
            catch (Exception) { DisablePanel(); }
            finally { GUI.color = saved; }
        }
    }

    internal static class ProgressText
    {
        internal static void Format(JObject config, int level, int xp, int crowns,
                                    out string caption, out string details, out float fraction)
        {
            var levels = (JArray)config["levels"];
            int width = (int)levels[level-1]["width"];
            fraction = width == 0 ? 1f : Math.Min(1f, (float)xp / width);
            caption = "Ур. " + level + (width == 0 ? "   Максимум" : "    " + xp + " / " + width + " XP");
            details = width == 0 ? "Достигнут максимальный уровень" :
                "До уровня " + (level+1) + " осталось " + Math.Max(0, width-xp) + " XP";
            string daily = "Все дневные этапы пройдены";
            foreach (var tier in (JArray)config["daily"])
                if ((int)tier["target"] > crowns)
                {
                    daily = "Короны   " + crowns + " / " + tier["target"] + "     " + Award(tier["award"]);
                    break;
                }
            details += "\n" + daily;
            if (level < levels.Count) details += "\n\nБлижайшие уровни";
            for (int i=level; i<Math.Min(level+5, levels.Count); i++)
                details += "\n" + (i+1) + "     " + Award(levels[i]["award"]);
        }

        internal static string Award(JToken goods)
        {
            string result = "";
            foreach (var pair in (JObject)goods)
            {
                string key = pair.Key;
                string name = key == "Gold" ? "Руда" : key == "Scraps" ? "Обрывки" :
                    key == "Powder" ? "Пыль" : key == "kegs" ? "Бочки" :
                    key == "gold_card" ? "Золотая карта" : key;
                result += (result == "" ? "" : "   ·   ") + name + " ×" + (int)pair.Value;
            }
            return result == "" ? "Без выдачи ресурсов" : result;
        }
    }
}
