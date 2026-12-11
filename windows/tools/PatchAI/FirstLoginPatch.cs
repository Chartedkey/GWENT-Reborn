using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;

internal static class FirstLoginPatch
{
    internal static void Apply(string distribution, string expected)
    {
        var paths = new[] { "GwentAI.dll", "host/GwentAI.dll", "host-core/GwentAI.dll" }
            .Select(name => Path.Combine(distribution, name)).ToArray();
        if (paths.Any(path => Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path))) != expected))
            throw new InvalidDataException("Gwent AI binaries do not match the first-login patch input.");
        var patched = ClockPatch.AddFirstLogin(File.ReadAllBytes(paths[0]));
        foreach (var path in paths) File.WriteAllBytes(path, patched);
    }

    internal static void Inject(ModuleDefinition module)
    {
        var entry = module.GetType("GwentAI.GwentAIMod");
        var hooks = CasualPatch.AddHooks(module, nameof(FirstLogin));
        foreach (var (target, hook) in new[] { ("OnInitializeMelon", "Install"), ("OnUpdate", "Update") })
        {
            var body = entry.Methods.Single(method => method.Name == target).Body;
            var first = body.Instructions[0];
            var il = body.GetILProcessor();
            if (hook == "Install")
            {
                il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg_0));
                var harmony = entry.Methods.Single(method => method.Name == "OnUpdate").Body.Instructions
                    .Select(instruction => instruction.Operand).OfType<MethodReference>()
                    .Single(method => method.Name == "get_HarmonyInstance");
                il.InsertBefore(first, Instruction.Create(OpCodes.Call, harmony));
                var logger = entry.Methods.Single(method => method.Name == target).Body.Instructions
                    .Select(instruction => instruction.Operand).OfType<MethodReference>()
                    .First(method => method.Name == "get_LoggerInstance");
                il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg_0));
                il.InsertBefore(first, Instruction.Create(OpCodes.Call, logger));
            }
            il.InsertBefore(first, Instruction.Create(OpCodes.Call, hooks.Methods.Single(method => method.Name == hook)));
        }
    }
}
