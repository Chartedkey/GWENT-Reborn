// Optional integration check with the game's own managed DTOs and JSON converter.
// Three arguments are JSON strings for the reward definitions, plan and user.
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
    static void Main(string[] args)
    {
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
        if (count != 97 || rows.Length != 102) throw new Exception("Reward count");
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
        Console.WriteLine("Native DTOs, 102 rewards, menu text for levels 1..100 OK");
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
