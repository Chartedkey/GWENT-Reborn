// Optional integration check with the game's own managed DTOs and JSON converter.
using Gwent.Network.Quest;
using GwentWebServiceClient.DTO.Quest;
using System;
using System.Reflection;
using System.Runtime.Serialization;
using System.Runtime.Remoting.Messaging;
using System.Runtime.Remoting.Proxies;
using GwentUnity;
using System.Collections.Generic;
using Data = GwentUnity.MatchRewardData;
using Source = GwentUnity.MatchRewardData.RewardSource;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using GwentWebServiceClient.DTO;
using GwentWebServiceClient.client.DTO;

class MenuProbe
{
    static void CheckPanel()
    {
        var type = Assembly.Load("RebornLan").GetType("RebornLan.ProgressBarState");
        var panel = Activator.CreateInstance(type, true);
        var flags = BindingFlags.Instance | BindingFlags.NonPublic;
        Func<bool, bool> details = hover => (bool)type.GetMethod("Details",flags).Invoke(panel,new object[]{hover});
        Action toggle = () => type.GetMethod("Toggle",flags).Invoke(panel,null);
        Action advance = () => type.GetMethod("Advance",flags).Invoke(panel,new object[]{.075f});
        Func<float> alpha = () => (float)type.GetProperty("Opacity",flags).GetValue(panel,null);
        if (details(true) || alpha()!=0) throw new Exception("Not hidden on startup");
        toggle();
        advance();
        if (alpha()!=.5f || details(false) || !details(true) || details(false)) throw new Exception("Hover");
        advance();
        toggle();
        advance();
        advance();
        if (alpha()!=0 || details(true)) throw new Exception("F8 to close");
        toggle();
        advance();
        type.GetMethod("Hide",flags).Invoke(panel,null);
        if (alpha()!=0 || details(true)) throw new Exception("Battle");
    }

    static void Main(string[] args)
    {
        CheckPanel();
        var daily = JsonConvert.DeserializeObject<UserQuest[]>(args[4]);
        int[] targets = {2,1,4,2,6,3};
        if (daily.Length != targets.Length) throw new Exception("Daily count");
        for (int i=0; i<daily.Length; ++i)
        {
            var entity = QuestEntity.Create(daily[i]);
            var objective = entity.GetMainObjective<DailyQuestObjective>();
            if (entity.QuestDefinitionId != (ulong)(47301+i) ||
                objective.Goal.ToString() != (i%2 == 0 ? "play_matches" : "win_matches") ||
                objective.CompleteValue != targets[i] || objective.CurrentValue != Math.Min(2,targets[i]) ||
                objective.IsCompleted() != (targets[i] <= 2) ||
                objective.IsCompleted() != (daily[i].State == QuestState.complete))
                throw new Exception("Daily objective " + i);
        }
        Console.WriteLine("All six native daily objectives and F8 transitions OK");
        CheckResult(JObject.Parse(args[3]));
        var rows = JsonConvert.DeserializeObject<RewardDefinition[]>(args[0]);
        int count = 0;
        foreach (var row in rows)
        {
            if (row.RewardData.List.Count < 1) throw new Exception("No reward options");
            if (row.EventType.ToString() != "level_up") continue;
            int level = row.EventValueLevelUp.Level;
            if (level < 2 || level > 100) throw new Exception("Level range");
            count++;
        }
        if (count != 97 || rows.Length != 108) throw new Exception("Reward count");
        var plan = JObject.Parse(args[1]);
        var user = JsonConvert.DeserializeObject<User>(args[2]);
        var method = Assembly.Load("RebornLan").GetType("RebornLan.ProgressText")
            .GetMethod("Format", BindingFlags.Static | BindingFlags.NonPublic);
        object[] values = {plan, user.Progress.Level, user.Experience, user.Progress.CrownPieces, null, null, null};
        method.Invoke(null, values);
        Console.WriteLine(values[4] + "\n" + values[5]);
        string text = (string)values[5];
        if ((float)values[6] != .625f || !text.Contains("150 XP") || !text.Contains("4 / 6") ||
            !text.Contains("Бочки ×1")) throw new Exception("Two wins");
        for (int level=1; level<=100; level++)
        {
            values[1] = level;
            values[2] = 0;
            values[3] = 66;
            method.Invoke(null, values);
            if (level == 99 && (!((string)values[5]).Contains("×400") ||
                                !((string)values[5]).Contains("×10"))) throw new Exception("Combined reward");
        }
        if ((float)values[6] != 1f || ((string)values[5]).Contains("101")) throw new Exception("Level cap");
        Console.WriteLine("Native DTOs, 108 rewards, menu text for levels 1..100 OK");
    }

    class SilentLogger : RealProxy
    {
        public SilentLogger() : base(typeof(RedLogger.IRedLogger)) {}
        public override IMessage Invoke(IMessage msg)
        {
            return new ReturnMessage(null, null, 0, null, (IMethodCallMessage)msg);
        }
    }

    static void CheckResult(JObject view)
    {
        // No Unity preferences outside the game. Use the headless constructor and
        // supply the same three reward packs as a regular match.
        var data = new Data((RedLogger.IRedLogger)new SilentLogger().GetTransparentProxy());
        var field = typeof(Data).GetField("PossibleRewards", BindingFlags.NonPublic | BindingFlags.Instance);
        var packs = (Dictionary<Source,Data.RewardPack>)field.GetValue(data);
        packs.Add(Source.Experience, new Data.ExperienceRewardPack(data));
        packs.Add(Source.CrownPieces, new Data.CrownPiecesRewardPack(data));
        packs.Add(Source.GameFinishedSpecial, new Data.GameFinishedSpecial(data));
        Assembly.Load("RebornLan").GetType("RebornLan.ResultView")
            .GetMethod("Populate", BindingFlags.Static | BindingFlags.NonPublic)
            .Invoke(null, new object[]{data, view});
        if (!data.MatchDataComplete || data.ProfileProgress.ExperienceChange[ValueChange.to] != 250 ||
            data.ProfileProgress.CrownPiecesChange[ValueChange.to] != 4 ||
            packs[Source.CrownPieces].CurrenciesReward.Currencies[0].Added != 15 ||
            packs[Source.GameFinishedSpecial].CurrenciesReward.Currencies[0].Added != 80)
            throw new Exception("Inconsistent rewards");
        var state = (AppGameOutcomeState)FormatterServices.GetUninitializedObject(typeof(AppGameOutcomeState));
        state.FlowPaused = false;
        if (!state.FlowPaused) throw new Exception("Intro hold");
        state.FlowPaused = true;
        if (state.FlowPaused) throw new Exception("Intro release");
        Console.WriteLine("Native match reward completion, crown/quest separation and intro gate OK");
    }
}
