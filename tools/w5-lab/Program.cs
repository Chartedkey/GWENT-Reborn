using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;
using GwentAI.Practice;
using GwentAI.Search;
using GwentHost;
using GwentGameplay;

if (Host.Prepare(args[0], args[1]) != 0) return 1;
return Measure(args);

[MethodImpl(MethodImplOptions.NoInlining)]
static int Measure(string[] args)
{
    var shared = Host.Engine(args[0],out _,out var logger);
    using var data = JsonDocument.Parse(File.ReadAllText(args[2]));
    var d = data.RootElement;
    var moves = d.GetProperty("moves").EnumerateArray().Select(e=>e.GetProperty("move").GetString()).ToList();
    var seed = d.GetProperty("seed").GetInt32();
    var starter=d.GetProperty("starting").GetString();
    var first=Deck(d.GetProperty("p1_deck"));
    var second=Deck(d.GetProperty("p2_deck"));
    var expected=d.GetProperty("round_scores").EnumerateArray().Select(e=>string.Join(",", e.EnumerateArray().Select(x=>x.GetInt32()))).ToArray();
    var winners=d.GetProperty("round_winners").EnumerateArray().Select(e=>e.GetString()).ToArray();
    void Check(bool valid,string label)
    {
        if(!valid) throw new InvalidOperationException(label);
        Console.WriteLine("PASS "+label);
    }
    const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
    using (var all=new Replica(shared,logger,seed,starter,first,second,moves))
    {
        all.Reach(EPlayerId.P1,ERequestType.PlayCard,out var error);
        if(args[3]=="baseline"){
            Check(all.Applied==33 && error=="no request for replayed move 33","original stalls at 33");
            return 0;
        }
        Check(all.Applied==moves.Count && error=="the game ended after "+moves.Count+" moves","whole history");
        var rounds=all.Game.RoundManager.Rounds.Where(r=>r!=null&&r.Finished).ToArray();
        Check(expected.SequenceEqual(rounds.Select(r=>string.Join(",",r.PlayerScores))) &&
            winners.SequenceEqual(rounds.Select(r=>r.WinnerId.ToString())), "round scores and winners");
    }
    // Normal prefixes before and after the ambiguous request must still reach a play.
    foreach(int bound in new[]{31,37,39,46,48,54,60,65,69,75})
    {
        using var sample=new Replica(shared,logger,seed,starter,first,second,moves.Take(bound));
        var answer=sample.Reach(EPlayerId.P2,ERequestType.PlayCard,out var error);
        Check(answer!=null && sample.Applied==bound,"play at "+bound+" "+(error??"ok"));
    }
    // A move for the other seat is not evidence that the target owner cancelled.
    var wrong = moves.Take(33).Append(moves[37]);
    using (var invalid = new Replica(shared,logger,seed,starter,first,second,wrong))
    {
        invalid.Reach(EPlayerId.P1,ERequestType.PlayCard,out var why);
        Check(invalid.Applied==33 && why=="no request for replayed move 33" &&
            invalid.Game.RequestManager.Requests.Any(r=>r is RequestCardTargetsAction),
            "other seat does not cancel");
    }
    if(args[3]=="scores")return 0;
    var roster=Roster.Load(Path.Combine(args[4],"roster"),Path.Combine(args[4],"layers.json"));
    var prior=roster.Prior(null);
    var settings=PracticeAI.DefaultSettings(typeof(PracticeAI).Assembly);
    settings.TimeBudgetMs=3333;
    settings.Iterations=30;
    settings.Extend=1;
    var notes=new List<string>();
    var search=new WorkerSearch(args[3].Split(','),settings,PracticeAI.DefaultBelief(prior),prior,notes.Add);
    int readyGrace=search.ReadyGraceMs, doneGrace=search.DoneGraceMs;
    // Allow cold JIT for one decision, then test the unmodified wait limits.
    search.ReadyGraceMs=10000;
    search.DoneGraceMs=10000;
    // Construct an independent reference by submitting the cancellation explicitly.
    using var reference=new Replica(shared,logger,seed,starter,first,second,moves.Take(33));
    var target=reference.Reach(EPlayerId.P1,ERequestType.TargetCards,out var missing);
    Check(target!=null && target.CanCancel,"cancelable target");
    var game=reference.Game;
    game.PlayerManager.GetPlayer(EPlayerId.P1).AskCancelRequest(target);
    var replay=typeof(Replica).GetField("m_Replay",flags).GetValue(reference);
    var queue=(Queue<GwentAI.Sim.Move>)replay.GetType().GetField("m_Moves",flags).GetValue(replay);
    foreach(var move in moves.Skip(33).Take(4))queue.Enqueue(GwentAI.Sim.Move.Parse(move));
    var request=reference.Reach(EPlayerId.P2,ERequestType.PlayCard,out var fail);
    Check(request!=null && reference.Applied==37,"explicit cancellation reaches next player");
    var legal=Actions.Legal(request,game.PlayerManager.GetPlayer(EPlayerId.P2),new List<string>(),settings.GroupPlays,neighbourSlots:settings.NeighbourSlots);
    string Decide(WorkerSearch s) {
        var result=s.Search(game,EPlayerId.P2,request,new List<GameAction>(),9001);
        if(!legal.Any(a=>a.Key==result.Action?.Key))throw new Exception("Illegal decision");
        Console.WriteLine("decision "+result.Source);
        return result.Source;
    }
    var live=LiveGame.Begin(game,seed);
    List<LiveGame.Entry> Entries()=> (List<LiveGame.Entry>)typeof(LiveGame).GetField("m_Moves",flags).GetValue(live);
    void Setup()=>Entries().AddRange(moves.Take(37).Select(move=>new LiveGame.Entry{Round=1,Move=move}));
    Setup();
    Check(Decide(search).StartsWith("workers 2/2/2 "),"two real workers accept reference");
    var partial=new WorkerSearch(new[]{args[3].Split(',')[0],args[5]},settings,PracticeAI.DefaultBelief(prior),prior,notes.Add);
    search.ReadyGraceMs=readyGrace;
    search.DoneGraceMs=doneGrace;
    for(int i=0;i<3;i++)Check(Decide(search).StartsWith("workers 2/2/2 "),"stock wait limits");
    for(int i=0;i<2;i++)Check(Decide(partial).StartsWith("workers 1/1/2 "),"one healthy worker");
    // Make a malformed history with duplicate finish-mulligan. Only a test list changes.
    var original=Entries().ToList();
    Entries().Clear();
    void Bad()=> Entries().AddRange(new[]{"P1 finish-mulligan","P1 finish-mulligan"}.Select(move=>new LiveGame.Entry{Round=1,Move=move}));
    Bad();
    Check(Decide(search).StartsWith("local: W5.1 replay stall"),"unanimous stall");
    for(int i=0;i<4;i++)Check(Decide(search)=="local: W5.1 replay cooldown","bounded local fallback");
    Check(Decide(search).StartsWith("local: W5.1 replay stall"),"retry after four");
    Entries().Clear(); Entries().AddRange(original);
    Check(Decide(search).StartsWith("workers 2/2/2 "),"changed prefix");
    live.End();
    live=LiveGame.Begin(game,seed);
    Bad();
    Check(Decide(search).StartsWith("local: W5.1 replay stall"),"new match with same seed and prefix retries");
    live.End();
    live=LiveGame.Begin(game,seed);
    Setup();
    Check(Decide(search).StartsWith("workers 2/2/2 "),"next game healthy");
    live.End();
    return 0;
}
static DeckSpec Deck(JsonElement d) => new DeckSpec
{
    Name="Replay",Faction=d.GetProperty("faction").GetString(),
    Leader=new CardRef{Id=d.GetProperty("leader").GetInt32()},
    Cards=d.GetProperty("cards").EnumerateArray().Select(x=>new CardRef{Id=x.GetInt32(), Count=1}).ToList()
};
