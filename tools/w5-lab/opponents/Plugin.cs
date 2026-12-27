using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using HarmonyLib;
using MelonLoader;
using Reborn.Casual;

[assembly: MelonInfo(typeof(Opponents), "RebornOpponents", "0.1.0", "GWENT: Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

public sealed class Opponents : MelonPlugin
{
    const string Id = "com.chartedkey.reborn.casual";
    const BindingFlags Flags = BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Static | BindingFlags.Instance;
    static Action<string> log = _ => {};
    static FieldInfo cosmetics;
    static Club club;
    static Difficulty difficulty;
    static object match;
    static Bot opponent;
    static Build selected;
    static bool worn;
    static Dictionary<string, object> written;
    int attempts;

    public override void OnApplicationStarted()
    {
        log = line => LoggerInstance.Msg("[W5.4.1] " + line);
        attempts = 300;
        OnUpdate();
    }

    public override void OnUpdate()
    {
        if (attempts <= 0) return;
        attempts--;
        var ai = AppDomain.CurrentDomain.GetAssemblies().FirstOrDefault(a => a.GetName().Name == "GwentAI");
        if (ai == null) return;
        attempts = 0;
        var installed = new List<MethodInfo>();
        var harmony = new HarmonyLib.Harmony(Id);
        try
        {
            string dir = Environment.GetEnvironmentVariable("GWENT_GAMES_DIR");
            long uid;
            if (string.IsNullOrEmpty(dir) || !Path.IsPathRooted(dir) ||
                !long.TryParse(Path.GetFileName(dir.TrimEnd('\\','/')), out uid) || uid < 1) return;
            club = new Club(Path.Combine(dir, "Opponents"));
            string mode = Environment.GetEnvironmentVariable("REBORN_CASUAL_LEVEL");
            difficulty = mode == "individual" || mode == "individual-auto"
                ? new Difficulty(ai, mode == "individual-auto") : null;
            Func<string, Type> type = n => ai.GetType("GwentAI.Practice." + n, true);
            cosmetics = type("PracticeProfiles").GetField("s_Catalog", Flags);
            if (cosmetics == null) throw new MissingFieldException();
            Action<string,string,string,bool> hook = (owner, name, method, prefix) =>
            {
                var target = type(owner).GetMethod(name, Flags);
                var callback = typeof(Opponents).GetMethod(method, Flags);
                if (callback.IsGenericMethodDefinition) callback = callback.MakeGenericMethod(target.ReturnType);
                var patch = new HarmonyMethod(callback);
                harmony.Patch(target, prefix ? patch : null, prefix ? null : patch, null, null, null);
                installed.Add(target);
            };
            hook("PracticeAI+GameRecord", "Game", "Report", false);
            hook("PracticeAI+GameRecord", "Index", "Saved", true);
            hook("PracticeProfiles", "Wear", "Wear", true);
            hook("Roster", "Draw", "Deal", true);
            hook("CasualMatch", "TakeNext", "Begin", false);
            log("ready");
        }
        catch (Exception e)
        {
            foreach (var m in installed) try { harmony.Unpatch(m, HarmonyPatchType.All, Id); } catch { }
            log("unavailable " + e.GetType().Name);
        }
    }

    static object Read(object obj, string field)
    {
        return obj.GetType().GetField(field, Flags).GetValue(obj);
    }
    static void Begin(object __result)
    {
        // TakeNext runs for every main setup, including Practice (null).
        try { if (difficulty != null) difficulty.Restore(); }
        catch (Exception e) { log("restore " + e.GetType().Name); __result = null; }
        match = __result; opponent = null; selected = null; worn = false; written = null;
    }

    // Only the pinned, unowned builds. Never inspect a human deck, hand or board.
    static bool Deal<T>(object __instance, Random random, object taste, ref T __result)
    {
        if (match == null || opponent != null || taste != null) return true;
        try
        {
            var valid = new Dictionary<string, T>();
            foreach (T d in (IEnumerable)__instance.GetType().GetProperty("Decks", Flags).GetValue(__instance, null))
            {
                if (Read(d,"Owner") != null || Read(d,"Versus") != null) continue;
                var ids = ((IEnumerable)Read(d,"Cards")).Cast<object>().SelectMany(c =>
                    Enumerable.Repeat((int)Read(c,"Id"), (int)Read(c,"Count")));
                string key = Build.Signature((string)Read(d,"Faction"), (int)Read(Read(d,"Leader"),"Id"), ids);
                if (!valid.ContainsKey(key)) valid.Add(key, d);
            }
            Func<Build,string> signature = d => Build.Signature(d.Faction, d.Leader, d.Cards);
            var options = Catalog.All.Where(d => valid.ContainsKey(signature(d))).ToArray();
            var rng = new Random(random.Next());
            while (options.Length != 0)
            {
                Bot bot;
                var pick = club.Choose(options, rng, out bot);
                if (pick == null) break;
                var choice = valid[signature(pick)];
                // Require conversion by this client's own deck builder before committing.
                bool usable;
                try { usable = choice.GetType().GetMethod("ToBattleDeck").Invoke(choice, null) != null; }
                catch (TargetInvocationException) { usable = false; }
                if (!usable)
                {
                    options = options.Where(x => x != pick).ToArray();
                    continue;
                }
                if (difficulty != null) difficulty.Enter(bot.Tier);
                __instance.GetType().GetField("m_Last", Flags).SetValue(__instance, Read(choice,"Name"));
                __result = choice;
                selected = pick; opponent = bot;
                log("selected " + bot.Id + " pool=" + options.Length);
                return false;
            }
            log("stock roster fallback");
            return true;
        }
        catch (Exception e) { Begin(null); log("stock deal " + e.GetType().Name); return true; }
    }

    static void Wear(object look)
    {
        if (opponent == null || worn) return;
        try
        {
            var catalog = cosmetics.GetValue(null);
            int i = Array.FindIndex(club.Bots, b => b.Id == opponent.Id) + opponent.Style * club.Bots.Length;
            Func<string[],ulong> choose = fields =>
            {
                var ids = fields.SelectMany(f => (ulong[])Read(catalog,f)).ToArray();
                return ids[i % ids.Length];
            };
            ulong avatar = choose(new[]{"Avatars"});
            ulong border = choose(new[]{"PlainBorders","ShowyBorders","DefaultBorders"});
            ulong title = choose(new[]{"OtherTitles","DefaultTitles"});
            Action<string,object> set = (field, value) => look.GetType().GetField(field, Flags).SetValue(look, value);
            set("AvatarId", avatar); set("BorderId", border); set("TitleId", title);
            set("Name", opponent.Name);
            worn = true;
        }
        catch (Exception e) { log("stock appearance " + e.GetType().Name); }
    }

    static void Report(object __instance, Dictionary<string,object> __result)
    {
        if (!worn || match == null) return;
        try
        {
            if (ReferenceEquals(match, Read(__instance,"m_Casual"))) written = __result;
        }
        catch (Exception e) { log("report " + e.GetType().Name); }
    }

    // The pinned recorder calls Index only after the report was written successfully.
    static void Saved(Dictionary<string,object> game)
    {
        if (written == null || !ReferenceEquals(written,game)) return;
        try
        {
            string ai = (string)game["ai"], player = (string)game["human"], winner = (string)game["winner"];
            if ((string)game["kind"] != "casual" || (string)game["deal"] != "roster" ||
                !((ai == "P1" && player == "P2") || (ai == "P2" && player == "P1")) ||
                (winner != ai && winner != player && winner != "draw")) return;
            var look = (Dictionary<string,object>)game["opponent"];
            var deck = (Dictionary<string,object>)game[ai == "P1" ? "p1_deck" : "p2_deck"];
            if ((string)look["name"] != opponent.Name || Convert.ToInt32(deck["leader"]) != selected.Leader ||
                !((IEnumerable)deck["cards"]).Cast<object>().Select(x => Convert.ToInt32(x))
                    .OrderBy(x => x).SequenceEqual(selected.Cards)) return;
            bool stored = club.Finish(Path.GetFileNameWithoutExtension((string)game["file"]), opponent,
                selected, winner == player ? "W" : winner == ai ? "L" : "D", (string)game["tier"]);
            if (stored) log("recorded " + opponent.Id);
        }
        catch (Exception e) { log("history " + e.GetType().Name); }
        finally { match = null; written = null; opponent = null; selected = null; worn = false; }
    }
}
