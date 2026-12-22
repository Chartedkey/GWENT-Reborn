// Optional integration check with the game's own managed DTOs and JSON converter.
// Three arguments are JSON strings for the reward definitions, plan and user.
using System;
using System.Reflection;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using GwentWebServiceClient.DTO;
using GwentWebServiceClient.client.DTO;

class MenuProbe
{
    static void Main(string[] args)
    {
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
}
