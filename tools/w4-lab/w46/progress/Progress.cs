// Read-only W4 menu. All profile and wallet requests use the established game services.
using System;
using System.Net;
using Gwent.Network.Quest;
using GwentUnity.Social;
using GwentWebServiceClient.DTO.Quest;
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
        private static bool visible, awaitingReturn, disabled;
        private static readonly ProgressBarState bar = new ProgressBarState();
        private static QuestController dailyController;
        private static bool dailyRefresh;
        private static string goals = "";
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
            bar.Hide();
            awaitingReturn = true;
            refreshes = 0;
        }

        private static void InstallDaily()
        {
            // The original local replacement date uses UTC midnight. W4 uses
            // the linked profile's game day and validates the operation again.
            try
            {
                Patch(new HarmonyLib.Harmony("com.chartedkey.gwent-reborn.daily"),
                      typeof(QuestController), "CanAbandonQuest", null, "DailyAvailability");
            }
            catch (Exception e) { MelonLoader.MelonLogger.Warning("[W4] Daily availability " + e.GetType().Name); }
        }

        private static bool IsDaily(QuestEntity item)
        {
            return item != null && item.QuestType == QuestType.daily_quest &&
                item.QuestDefinitionId >= 47301 && item.QuestDefinitionId <= 47306;
        }

        private static void DailyAvailability(QuestController __instance, ulong __0, ref bool __result)
        {
            try
            {
                var rows = __instance.GetCurrentQuests(QuestType.daily_quest);
                if (rows == null) return;
                bool replaced = false;
                QuestEntity selected = null;
                foreach (var row in rows)
                {
                    if (!IsDaily(row)) continue;
                    if ((row.Id & (1UL << 52)) != 0) replaced = true;
                    if (row.Id == __0) selected = row;
                }
                if (selected != null)
                    __result = !replaced && !selected.GetMainObjective().IsCompleted();
            }
            catch (Exception) { /* Keep the native decision if the controller is going away. */ }
        }

        private static void DailyReplaced(QuestEntity item)
        {
            if (IsDaily(item)) dailyRefresh = true;
        }

        private static void ReadDaily()
        {
            goals = "";
            try
            {
                var rows = dailyController.GetCurrentQuests(QuestType.daily_quest);
                if (rows == null) return;
                foreach (var row in rows)
                {
                    if (!IsDaily(row)) continue;
                    var obj = row.GetMainObjective<DailyQuestObjective>();
                    string name = obj.Goal == DailyQuestObjective.ObjectiveType.win_matches ? "Победы" : "Матчи";
                    goals += "\n" + name + "   " + obj.CurrentValue + " / " + obj.CompleteValue +
                        "    " + (obj.IsCompleted() ? "Выполнено" : "Руда ×" + schedule["quest_ore"][row.QuestDefinitionId.ToString()]);
                }
            }
            catch (Exception) { goals = ""; }
        }

        private static void RefreshDaily()
        {
            dailyRefresh = false;
            try
            {
                if (!Singleton<SocialController>.IsSpawned) return;
                var system = Singleton<SocialController>.Instance.QuestSystem;
                if (system == null || system.Controller == null) return;
                var controller = system.Controller;
                if (controller != dailyController)
                {
                    if (dailyController != null)
                    {
                        dailyController.OnQuestAbandoned.RemoveListener(DailyReplaced);
                        dailyController.OnQuestsUpdated.RemoveListener(ReadDaily);
                    }
                    dailyController = controller;
                    controller.OnQuestAbandoned.AddListener(DailyReplaced);
                    controller.OnQuestsUpdated.AddListener(ReadDaily);
                    ReadDaily();
                }
                controller.RedownloadQuests(QuestType.daily_quest);
            }
            catch (Exception e) { MelonLoader.MelonLogger.Warning("[W4] Daily refresh " + e.GetType().Name); }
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
                if (app == null || app.Battle != null) { bar.Hide(); return; }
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
                    bar.Toggle();
                    if (bar.Enabled && refreshes == 0)
                    {
                        refreshes = 1;
                        refreshAt = now;
                    }
                }
                if (menu && profile.ProgressBarExpiresLeft.TotalSeconds <= 0 && refreshes == 0)
                    refreshes = 1;
                if (menu && dailyRefresh) RefreshDaily();
                if (now >= refreshAt && refreshes > 0 && Singleton<InventoryManager>.Instance.IsInitialized)
                {
                    --refreshes;
                    refreshAt = now + (refreshes > 0 ? 3f : 8f);
                    RefreshDaily();
                    profile.UpdateUserProfile();
                    Singleton<InventoryManager>.Instance.FetchUserCurrencies();
                }
                if (user.Progress.Level != lastLevel)
                {
                    bool changed = lastLevel != 0;
                    lastLevel = user.Progress.Level;
                    if (changed) profile.UserProgressUpdated.Invoke(user);
                }
                if (!menu) return;
                bar.Advance(Time.unscaledDeltaTime);
                if (bar.Opacity <= 0f) return;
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

        // A non-interactive label cannot intercept menu clicks. F8 toggles visibility. Only the header opens the details.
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
#if MAC_WINE
                bool atlas = Panel.Ready();
                if (!atlas && normal == null)
#else
                if (normal == null)
#endif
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
                bool show = bar.Details(new Rect(x,y,w,34*s).Contains(UnityEngine.Event.current.mousePosition));
                string content = details + (goals.Length == 0 ? "" : "\n\nЕжедневные задания" + goals);
                float h = 34*s;
#if MAC_WINE
                if (atlas)
                {
                    if (show) h += 14*s + Panel.Height(content, s);
                }
                else
#endif
                {
                    normal.fontSize = Mathf.RoundToInt(19*s);
                    title.fontSize = Mathf.RoundToInt(20*s);
                    if (show) h += 14*s + normal.CalcHeight(new GUIContent(content), w-26*s);
                }
                float alpha = bar.Opacity;
                GUI.color = new Color(.035f, .065f, .06f, .96f*alpha);
                GUI.DrawTexture(new Rect(x,y,w,h), Texture2D.whiteTexture);
                GUI.color = new Color(.37f, .29f, .16f, alpha);
                GUI.DrawTexture(new Rect(x,y+31*s,w,3*s), Texture2D.whiteTexture);
                GUI.color = new Color(Gold.r, Gold.g, Gold.b, alpha);
                GUI.DrawTexture(new Rect(x,y+31*s,w*fraction,3*s), Texture2D.whiteTexture);
                GUI.color = new Color(1f, 1f, 1f, alpha);
#if MAC_WINE
                if (atlas)
                {
                    Color ink = new Color(Ivory.r, Ivory.g, Ivory.b, alpha);
                    Panel.Text(caption, x+14*s, y+4*s, w-65*s, s, new Color(Gold.r,Gold.g,Gold.b,alpha));
                    Panel.Text("F8", x+w-45*s, y+4*s, 43*s, s, ink);
                    if (show) Panel.Text(content, x+14*s, y+40*s, w-26*s, s, ink);
                    return;
                }
#endif
                GUI.Label(new Rect(x+14*s,y+3*s,w-28*s,30*s),caption,title);
                GUI.Label(new Rect(x+w-45*s,y+3*s,43*s,30*s),"F8",normal);
                if (show)
                    GUI.Label(new Rect(x+14*s,y+40*s,w-26*s,h-42*s),content,normal);
            }
            catch (Exception) { DisablePanel(); }
            finally { GUI.color = saved; }
        }
    }

    internal sealed class ProgressBarState
    {
        internal bool Enabled { get; private set; }
        internal float Opacity { get; private set; }
        internal void Hide() { Enabled = false; Opacity = 0f; }
        internal void Toggle() { Enabled = !Enabled; }
        internal bool Details(bool overHeader) { return Enabled && overHeader; }
        internal void Advance(float seconds)
        {
            float step = seconds / .15f;
            Opacity = Enabled ? Math.Min(1f, Opacity + step) : Math.Max(0f, Opacity - step);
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
