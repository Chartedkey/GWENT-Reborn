using Mono.Cecil;
using Mono.Cecil.Cil;
using Reborn;

internal static class ClockPatch
{
    internal static byte[] Apply(byte[] input)
    {
        using var source = new MemoryStream(input, writable: false);
        using var resolver = new EnumConstantResolver();
        using var assembly = AssemblyDefinition.ReadAssembly(source, new ReaderParameters
        {
            InMemory = true,
            AssemblyResolver = resolver
        });
        var module = assembly.MainModule;
        var tiers = module.GetType("GwentAI.Practice.Tiers");
        var read = AddClockReader(module, tiers);

        // Both initial tier setup and the F9 next-game update call Clock.
        // Preserving its original path also preserves old profiles in Stock.
        var clock = tiers.Methods.Single(method => method.Name == "Clock");
        var fallThrough = Instruction.Create(OpCodes.Pop);
        Prefix(clock,
            Instruction.Create(OpCodes.Call, read),
            Instruction.Create(OpCodes.Dup),
            Instruction.Create(OpCodes.Brfalse, fallThrough),
            Instruction.Create(OpCodes.Ret),
            fallThrough);

        var selectExtend = new MethodDefinition("RebornExtend", MethodAttributes.Private | MethodAttributes.Static,
            module.TypeSystem.Double);
        selectExtend.Parameters.Add(new ParameterDefinition(module.TypeSystem.Double));
        tiers.Methods.Add(selectExtend);
        var originalExtend = Instruction.Create(OpCodes.Ldarg_0);
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Call, read),
            Instruction.Create(OpCodes.Brfalse, originalExtend),
            Instruction.Create(OpCodes.Ldc_R8, SearchClock.AdaptiveExtension),
            Instruction.Create(OpCodes.Ret),
            originalExtend,
            Instruction.Create(OpCodes.Ret)
        })
            selectExtend.Body.GetILProcessor().Append(instruction);

        var budget = tiers.Methods.Single(method => method.Name == "Apply" &&
            method.ReturnType.FullName == "GwentAI.Practice.TierBudget");
        var extendStore = budget.Body.Instructions.Single(instruction => instruction.OpCode == OpCodes.Stfld &&
            instruction.Operand is FieldReference field && field.Name == "Extend" && field.DeclaringType.FullName == budget.ReturnType.FullName);
        // Replace the store in place so both arms of the original ternary
        // reach the override, including branches targeting this instruction.
        extendStore.OpCode = OpCodes.Call;
        var extendField = module.GetType(budget.ReturnType.FullName).Fields.Single(field => field.Name == "Extend");
        extendStore.Operand = selectExtend;
        budget.Body.GetILProcessor().InsertAfter(extendStore, Instruction.Create(OpCodes.Stfld, extendField));

        var page = module.GetType("GwentAI.Practice.SettingsPage");
        var clockRow = page.Methods.Single(method => method.Name == "ClockRow");
        var originalRow = clockRow.Body.Instructions[0];
        var fixedRow = page.Methods.Single(method => method.Name == "Fixed");
        Prefix(clockRow,
            Instruction.Create(OpCodes.Call, read),
            Instruction.Create(OpCodes.Brfalse, originalRow),
            Instruction.Create(OpCodes.Ldstr, "AI speed"),
            Instruction.Create(OpCodes.Ldstr, "Launcher preset"),
            Instruction.Create(OpCodes.Ldstr, "before launching"),
            Instruction.Create(OpCodes.Call, fixedRow),
            Instruction.Create(OpCodes.Ret));
        HideCoachRows(page);
        MulliganPatch.Apply(module);
        CasualPatch.Apply(module);

        using var output = new MemoryStream();
        assembly.Write(output);
        return output.ToArray();
    }

    internal static byte[] AddFirstLogin(byte[] input)
    {
        using var source = new MemoryStream(input, writable: false);
        using var resolver = new EnumConstantResolver();
        using var assembly = AssemblyDefinition.ReadAssembly(source, new ReaderParameters
        {
            InMemory = true,
            AssemblyResolver = resolver
        });
        FirstLoginPatch.Inject(assembly.MainModule);
        using var output = new MemoryStream();
        assembly.Write(output);
        return output.ToArray();
    }

    // Cecil re-encodes metadata constants when it writes. These three external
    // enums are all Int32 in the pinned mod's constant table. Resolve just their
    // storage type in memory so CI can patch the mod without the client.
    private sealed class EnumConstantResolver : DefaultAssemblyResolver
    {
        internal EnumConstantResolver()
        {
            var stub = AssemblyDefinition.CreateAssembly(new AssemblyNameDefinition("Assembly-CSharp", new(0, 0, 0, 0)),
                "Assembly-CSharp.dll", ModuleKind.Dll);
            var module = stub.MainModule;
            var enumType = new TypeReference("System", "Enum", module, module.TypeSystem.CoreLibrary);
            foreach (var name in new[] { "EPlayerId", "EFactionId", "ELocation" })
            {
                var type = new TypeDefinition("GwentGameplay", name, TypeAttributes.Public | TypeAttributes.Sealed, enumType);
                type.Fields.Add(new FieldDefinition("value__", FieldAttributes.Public | FieldAttributes.SpecialName |
                    FieldAttributes.RTSpecialName, module.TypeSystem.Int32));
                module.Types.Add(type);
            }
            RegisterAssembly(stub);
        }
    }

    private static MethodDefinition AddClockReader(ModuleDefinition module, TypeDefinition tiers)
    {
        var members = module.GetMemberReferences().OfType<MethodReference>().ToArray();
        var getEnvironmentVariable = members.Single(method => method.DeclaringType.FullName == "System.Environment" &&
            method.Name == "GetEnvironmentVariable" && method.Parameters.Count == 1);
        var tryParse = members.Single(method => method.DeclaringType.FullName == "System.Int32" && method.Name == "TryParse" &&
            method.Parameters.Count == 2 && method.Parameters[0].ParameterType.FullName == "System.String" &&
            method.Parameters[1].ParameterType.FullName == "System.Int32&");
        var read = new MethodDefinition("ReadRebornClock", MethodAttributes.Assembly | MethodAttributes.Static,
            module.TypeSystem.Int32);
        tiers.Methods.Add(read);
        read.Body.InitLocals = true;
        var ms = new VariableDefinition(module.TypeSystem.Int32);
        read.Body.Variables.Add(ms);
        var stock = Instruction.Create(OpCodes.Ldc_I4_0);
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Ldstr, SearchClock.OverrideVariable),
            Instruction.Create(OpCodes.Call, getEnvironmentVariable),
            Instruction.Create(OpCodes.Ldloca_S, ms),
            Instruction.Create(OpCodes.Call, tryParse),
            Instruction.Create(OpCodes.Brfalse, stock),
            Instruction.Create(OpCodes.Ldloc_0),
            Instruction.Create(OpCodes.Ldc_I4_0),
            Instruction.Create(OpCodes.Ble, stock),
            Instruction.Create(OpCodes.Ldloc_0),
            Instruction.Create(OpCodes.Ldc_I4, SearchClock.MaximumBaseMs),
            Instruction.Create(OpCodes.Bgt, stock),
            Instruction.Create(OpCodes.Ldloc_0),
            Instruction.Create(OpCodes.Ret),
            stock,
            Instruction.Create(OpCodes.Ret)
        })
            read.Body.GetILProcessor().Append(instruction);
        return read;
    }

    private static void Prefix(MethodDefinition method, params Instruction[] instructions)
    {
        var body = method.Body.GetILProcessor();
        var first = method.Body.Instructions[0];
        foreach (var instruction in instructions)
            body.InsertBefore(first, instruction);
    }

    private static void HideCoachRows(TypeDefinition page)
    {
        var draw = page.Methods.Single(method => method.Name == "DrawWindow");
        var intro = draw.Body.Instructions.Single(instruction => instruction.OpCode == OpCodes.Ldstr &&
            instruction.Operand is string text && text.StartsWith("Each click is saved"));
        intro.Operand = "Changes are saved locally. Most settings apply from the next game. Arena applies after restart.";
        foreach (var fieldName in new[] { "CoachOn", "CoachHint" })
        {
            var load = draw.Body.Instructions.Single(instruction => instruction.OpCode == OpCodes.Ldsfld &&
                instruction.Operand is FieldReference field && field.Name == fieldName &&
                field.DeclaringType.FullName == "GwentAI.Practice.ModSettings");
            var call = load.Next;
            if (load.Previous.OpCode != OpCodes.Ldarg_0 || call.OpCode != OpCodes.Call ||
                call.Operand is not MethodReference method || method.Name != "ChoiceRow")
                throw new InvalidDataException("The Gwent AI settings page changed.");
            foreach (var instruction in new[] { load.Previous, load, call })
            {
                instruction.OpCode = OpCodes.Nop;
                instruction.Operand = null;
            }
        }
    }

    internal static void Verify(byte[] input)
    {
        var assembly = System.Reflection.Assembly.Load(input);
        var tiers = assembly.GetType("GwentAI.Practice.Tiers", throwOnError: true)!;
        var tier = assembly.GetType("GwentAI.Practice.Tier", throwOnError: true)!;
        var budget = assembly.GetType("GwentAI.Practice.TierBudget", throwOnError: true)!;
        var clock = tiers.GetMethod("Clock", [tier, typeof(int)])!;
        var apply = tiers.GetMethod("Apply", [tier, budget])!;
        var timeField = budget.GetField("ThinkMs")!;
        var extendField = budget.GetField("Extend")!;
        var iterationsField = budget.GetField("Iterations")!;
        var sampleField = budget.GetField("RootSample")!;
        var original = Environment.GetEnvironmentVariable(SearchClock.OverrideVariable);
        try
        {
            foreach (var (name, stockMs, stockExtend, iterations, sample) in new[]
            {
                ("Easy", 3000, 1.5, 200, 1d),
                ("Normal", 6000, 1.5, 500, 0d),
                ("Hard", 20000, 1.5, 50000, 0d),
                ("Impossible", 25000, 1.2, 100000, 0d)
            })
            {
                var selected = tiers.GetField(name)!.GetValue(null);
                var defaults = Activator.CreateInstance(budget)!;
                timeField.SetValue(defaults, 20000);
                extendField.SetValue(defaults, 1.5);
                iterationsField.SetValue(defaults, 50000);
                foreach (var preset in Enum.GetValues<SearchSpeed>())
                {
                    var ms = SearchClock.BaseMilliseconds(preset);
                    Check(ms == 0 ? null : ms.ToString(System.Globalization.CultureInfo.InvariantCulture), ms);
                }
                Check("-1", 0);
                Check("20001", 0);
                Check("invalid", 0);
                Check("12000", 12000); // Hard comparison uses a 12 s base, not a 12 s ceiling.

                void Check(string? value, int ms)
                {
                    Environment.SetEnvironmentVariable(SearchClock.OverrideVariable, value);
                    var applied = apply.Invoke(null, [selected, defaults])!;
                    if ((int)timeField.GetValue(applied)! != (ms == 0 ? stockMs : ms) ||
                        (double)extendField.GetValue(applied)! != (ms == 0 ? stockExtend : SearchClock.AdaptiveExtension) ||
                        (int)iterationsField.GetValue(applied)! != iterations || (double)sampleField.GetValue(applied)! != sample ||
                        (int)clock.Invoke(null, [selected, 10000])! != (ms == 0 ? stockMs / 2 : ms))
                        throw new InvalidDataException($"The patched clock changed the {name} tier or its expected budget ({value}).");
                }
            }
        }
        finally { Environment.SetEnvironmentVariable(SearchClock.OverrideVariable, original); }
        Console.WriteLine("PASS: fixed and stock clocks on all four tiers, adaptive bounds, and F9 precedence.");
    }
}
