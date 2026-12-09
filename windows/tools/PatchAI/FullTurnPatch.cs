using Mono.Cecil;
using Mono.Cecil.Cil;
using GwentAI.Practice;
using GwentGameplay;

internal static class FullTurnPatch
{
    internal static void VerifyBudget()
    {
        foreach (int budget in new[] { 38, 300, 1200, 3000, 20000, 25000 })
        {
            int fresh = WorkerSearch.RebornSecondaryBudget(budget, 1.5, 0, placement: false);
            int partial = WorkerSearch.RebornSecondaryBudget(budget, 1.5, budget, placement: false);
            int exhausted = WorkerSearch.RebornSecondaryBudget(budget, 1.5, long.MaxValue, placement: false);
            int placement = WorkerSearch.RebornSecondaryBudget(budget, 1.5, 0, placement: true);
            if (fresh != (int)(budget * 1.5) || partial > fresh || exhausted <= 0 ||
                exhausted > partial || placement > fresh || placement <= 0)
                throw new InvalidDataException($"Invalid full-turn budget at {budget} ms.");
        }
        var oldTurn = Environment.GetEnvironmentVariable(WorkerSearch.RebornTurnVariable);
        var oldPace = Environment.GetEnvironmentVariable(WorkerSearch.RebornPaceVariable);
        try
        {
            var stock = TimeSpan.FromSeconds(2);
            var seat = new FairSeat();
            var play = new RequestPlayCardAction();
            var followUp = new ARequestAction();
            Environment.SetEnvironmentVariable(WorkerSearch.RebornTurnVariable, "shared");
            Environment.SetEnvironmentVariable(WorkerSearch.RebornPaceVariable, null);
            if (WorkerSearch.RebornPace(stock, play, seat) != stock)
                throw new InvalidDataException("The budget experiment changed stock pacing.");
            Environment.SetEnvironmentVariable(WorkerSearch.RebornTurnVariable, null);
            Environment.SetEnvironmentVariable(WorkerSearch.RebornPaceVariable, "fast");
            if (WorkerSearch.RebornPace(stock, play, seat) != TimeSpan.FromSeconds(0.4) ||
                WorkerSearch.RebornPace(stock, followUp, seat) != TimeSpan.FromSeconds(0.15) ||
                WorkerSearch.RebornPace(stock, new RequestMulliganAction(), seat) != stock ||
                WorkerSearch.RebornPace(stock, play, new PassiveSeat()) != stock)
                throw new InvalidDataException("Unexpected full-turn pace.");
        }
        finally
        {
            Environment.SetEnvironmentVariable(WorkerSearch.RebornTurnVariable, oldTurn);
            Environment.SetEnvironmentVariable(WorkerSearch.RebornPaceVariable, oldPace);
        }
        Console.WriteLine("PASS: full-turn budget and Practice pacing are independent.");
    }

    private sealed class PassiveSeat : IPracticeSeat;

    internal static void Apply(ModuleDefinition module, TypeDefinition worker, MethodDefinition search)
    {
        var respond = module.GetType("GwentAI.Search.FairAgent").Methods.Single(method =>
            method.Name == "Respond" && method.Parameters[0].ParameterType.FullName == "GwentGameplay.GameController");
        var first = respond.Body.Instructions[0];
        var begin = worker.Methods.Single(method => method.Name == "RebornBeginTurn");
        var respondIl = respond.Body.GetILProcessor();
        foreach (var parameter in respond.Parameters.Take(3))
            respondIl.InsertBefore(first, Instruction.Create(OpCodes.Ldarg, parameter));
        respondIl.InsertBefore(first, Instruction.Create(OpCodes.Call, begin));

        // The normal search calls Remote with two null overrides. Replace only
        // the settings argument and retain the original pass shortcut and fallback.
        var remote = search.Body.Instructions.Single(instruction => instruction.Operand is MethodReference method &&
            method.Name == "Remote" && method.DeclaringType == worker);
        var settings = remote.Previous.Previous;
        if (settings.OpCode != OpCodes.Ldnull || remote.Previous.OpCode != OpCodes.Ldnull)
            throw new InvalidDataException("WorkerSearch.Remote no longer uses the expected default arguments.");
        settings.OpCode = OpCodes.Ldarg_0;
        var searchIl = search.Body.GetILProcessor();
        var roots = remote.Previous;
        foreach (var parameter in search.Parameters.Take(4).Append(search.Parameters[5]))
            searchIl.InsertBefore(roots, Instruction.Create(OpCodes.Ldarg, parameter));
        var plan = worker.Methods.Single(method => method.Name == "RebornTurnPlan");
        searchIl.InsertBefore(roots, Instruction.Create(OpCodes.Call, plan));

        // Apply the pace cap at the final comparison, after PracticeEmotes
        // has had a chance to replace the stock pause.
        var seat = module.GetType("GwentAI.Practice.PracticeAI/Seat");
        var job = seat.NestedTypes.Single(type => type.Name == "Job");
        var tick = seat.Methods.Single(method => method.Name == "Tick");
        var threshold = tick.Body.Instructions.Last(instruction => instruction.OpCode == OpCodes.Ldfld &&
            instruction.Operand is FieldReference field && field.DeclaringType == job && field.Name == "ThinkTime");
        var compare = threshold.Next;
        if (compare.Operand is not MethodReference comparison || comparison.DeclaringType.FullName != "System.TimeSpan" ||
            comparison.Name != "op_GreaterThanOrEqual")
            throw new InvalidDataException("Practice AI pause threshold changed.");
        var tickIl = tick.Body.GetILProcessor();
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Ldfld, seat.Fields.Single(field => field.Name == "m_Job")),
            Instruction.Create(OpCodes.Ldfld, job.Fields.Single(field => field.Name == "Request")),
            Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Ldfld, seat.Fields.Single(field => field.Name == "Answerer")),
            Instruction.Create(OpCodes.Call, worker.Methods.Single(method => method.Name == "RebornPace"))
        })
            tickIl.InsertBefore(compare, instruction);
    }
}
