using Reborn;

var root = Directory.CreateTempSubdirectory("bot-tests-");
try
{
    var file = Path.Combine(root.FullName, "auto.json");
    int calls = 0;
    double Sample(int n) { calls++; return n switch { 1 => 100, 2 => 111, 4 => 220, _ => 240 }; }
    int Auto(int cap, string key = "test") => BotTuning.Resolve(0, cap, file, key, Sample);
    void Check(bool ok) { if (!ok) throw new Exception("Bot settings check failed"); }
    Check(Auto(6) == 4 && calls == 4 && Auto(2) == 1 && calls == 4);
    Check(Auto(6,"new") == 4 && calls == 8);
    Check(BotTuning.Resolve(6,1,file,"manual",Sample) == 6 && calls == 8);
    File.WriteAllText(file,"{");
    Check(Auto(4) == 4 && calls == 11 && Auto(1) == 1 && calls == 11);
    Check(BotTuning.Resolve(0,2,file,"broken", _ => 0) == 1);
    Check(BotTuning.Resolve(0,2,root.FullName,"broken", Sample) == 1);
    Check(BotTuning.Speed(SearchSpeed.Automatic,0) == SearchSpeed.Fast);
    Check(BotTuning.Speed(SearchSpeed.Automatic,1) == SearchSpeed.Fast);
    Check(BotTuning.Speed(SearchSpeed.Lightning,0) == SearchSpeed.Lightning);
    Check(BotTuning.Speed(SearchSpeed.Automatic,2) == SearchSpeed.Balanced);
    Check(BotTuning.Speed(SearchSpeed.Automatic,3) == SearchSpeed.Deliberate);
    Check(BotTuning.Speed(SearchSpeed.Fast,2) == SearchSpeed.Fast);
    Check(BotTuning.Speed(SearchSpeed.Stock,3) == SearchSpeed.Stock);
    Check(BotTuning.Resolve(0,2,file,BotTuning.Key(8ul<<30)) is 1 or 2);
    Console.WriteLine("PASS W5.2 calibration, memory cap, manual, tier, cache migration and failure");
    Console.WriteLine(File.ReadAllText(file));
}
finally { root.Delete(true); }
