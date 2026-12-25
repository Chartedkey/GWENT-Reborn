using System.Security.Cryptography;
using Mono.Cecil;
using Mono.Cecil.Cil;

internal static class ReplayPatch
{
    internal static void Build(string input, string output)
    {
        byte[] source = File.ReadAllBytes(input);
        // Only the two audited launcher artifacts. Never edit an installation in place.
        if (Convert.ToHexStringLower(SHA256.HashData(source)) is not
            ("3c63e050e498bc922cc8e235aaff896ca076caf399feb7220d969a6fa138e768" or
             "ccd32f792d0f22fa4c5a2c98a404c2e44f73bf78e79e5e2457fe4b9210d7a011"))
            throw new InvalidDataException("Expected Windows test.52 or macOS test.42 AI module.");
        using var resolver = new ClockPatch.EnumConstantResolver();
        using var assembly = AssemblyDefinition.ReadAssembly(new MemoryStream(source),
            new ReaderParameters { InMemory = true, AssemblyResolver = resolver });
        var module = assembly.MainModule;
        MulliganPatch.CopyTemplate(module, "GwentAI.Practice.WorkerSearch", "W51", 3, 2);
        MulliganPatch.CopyTemplate(module, "GwentAI.Sim.Replay", "W51", 1, 1);
        RecoverTarget(module);
        var worker = module.GetType("GwentAI.Practice.WorkerSearch");
        var locked = worker.Methods.Single(m => m.Name == "RemoteLocked");
        var code = locked.Body.Instructions;
        var il = locked.Body.GetILProcessor();
        var reason = locked.Parameters.Single(p => p.Name == "reason" && p.IsOut);
        var game = locked.Parameters.Single(p => p.Name == "game");
        var moves = (VariableDefinition)code.Single(i => i.Operand is MethodReference m &&
            m.Name == "MoveTexts").Next.Operand;
        var id = (VariableDefinition)code.Single(i => i.OpCode == OpCodes.Stsfld &&
            i.Operand is FieldReference f && f.Name == "s_NextId").Next.Operand;
        var plan = locked.Body.Variables[0];
        var sentStore = code.Single(i => i.Operand is MethodReference m && m.Name == "RemoveRange").Next.Next;
        if (sentStore.OpCode != OpCodes.Stloc_S || sentStore.Operand is not VariableDefinition sent ||
            sent.VariableType.FullName != "System.Collections.Generic.List`1<GwentAI.Practice.WorkerSearch/Worker>" ||
            plan.VariableType.FullName != "GwentAI.Search.SearchSettings" ||
            moves.VariableType.FullName != "System.Collections.Generic.List`1<System.String>" ||
            id.VariableType.MetadataType != MetadataType.Int32)
            throw new InvalidDataException("Unknown RemoteLocked layout.");

        // After MoveCount trims the history, before connecting or sending to any process.
        var resume = sentStore.Next;
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldarg, game),
            Instruction.Create(OpCodes.Ldloc, moves), Instruction.Create(OpCodes.Ldloc, plan),
            Instruction.Create(OpCodes.Call, worker.Methods.Single(m => m.Name == "W51Skip")),
            Instruction.Create(OpCodes.Brfalse, resume), Instruction.Create(OpCodes.Ldarg, reason),
            Instruction.Create(OpCodes.Ldstr, "W5.1 replay cooldown"), Instruction.Create(OpCodes.Stind_Ref),
            Instruction.Create(OpCodes.Ldnull), Instruction.Create(OpCodes.Ret)
        }) il.InsertBefore(resume, instruction);

        // Only the original active.Count == 0 path. Leave partial successes and
        // normal position checks alone. Remote's caller still chooses the fallback.
        var failure = code.Single(i => i.OpCode == OpCodes.Ldstr &&
            Equals(i.Operand, "no worker reached the position"));
        var store = failure.Next;
        if (store.OpCode != OpCodes.Stind_Ref) throw new InvalidDataException("Unexpected reason store.");
        failure.OpCode = OpCodes.Ldarg_0;
        failure.Operand = null;
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Ldarg, game), Instruction.Create(OpCodes.Ldloc, moves),
            Instruction.Create(OpCodes.Ldloc, plan), Instruction.Create(OpCodes.Ldloc, sent),
            Instruction.Create(OpCodes.Ldloc, id),
            Instruction.Create(OpCodes.Call, worker.Methods.Single(m => m.Name == "W51Failure"))
        }) il.InsertBefore(store, instruction);

        using var buffer = new MemoryStream();
        assembly.Write(buffer);
        using var target = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        buffer.Position = 0;
        buffer.CopyTo(target);
    }
    private static void RecoverTarget(ModuleDefinition module)
    {
        var replay = module.GetType("GwentAI.Sim.Replay");
        var replica = module.GetType("GwentAI.Practice.Replica");
        var reach = replica.Methods.Single(m => m.Name == "Reach");
        var stalled = reach.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldc_I4 && Equals(i.Operand, 5000));
        if (stalled.Next.OpCode != OpCodes.Ble || stalled.Previous.OpCode != OpCodes.Sub ||
            stalled.Previous.Previous.OpCode != OpCodes.Ldloc_2 || stalled.Next.Next.OpCode != OpCodes.Ldarg_3)
            throw new InvalidDataException("Unknown replica stall check.");
        // Only at the normal stall timeout. Retry the original update loop without
        // consuming the queued play. The worker must still match the live fingerprint.
        var il = reach.Body.GetILProcessor();
        var original = stalled.Next.Next;
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Ldfld, replica.Fields.Single(f => f.Name == "m_Replay")),
            Instruction.Create(OpCodes.Callvirt, replay.Methods.Single(m => m.Name == "W51RecoverTarget")),
            Instruction.Create(OpCodes.Brfalse, original),
            Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Call, replica.Methods.Single(m => m.Name == "get_Updates")),
            Instruction.Create(OpCodes.Stloc_2),
            Instruction.Create(OpCodes.Br, (Instruction)stalled.Next.Operand)
        }) il.InsertBefore(original, instruction);
    }
}
