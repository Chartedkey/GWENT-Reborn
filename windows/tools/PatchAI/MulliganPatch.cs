using Mono.Cecil;
using Mono.Cecil.Cil;

internal static class MulliganPatch
{
    private const string WorkerType = "GwentAI.Practice.WorkerSearch";

    internal static void VerifyBudget()
    {
        const string variable = "GWENT_AI_TIER";
        var old = Environment.GetEnvironmentVariable(variable);
        try
        {
            foreach (var (tier, maximum) in new[] { ("easy", 3000), ("normal", 5000), ("hard", 8000), ("impossible", 15000) })
            {
                Environment.SetEnvironmentVariable(variable, tier);
                var plan = new GwentAI.Search.SearchSettings { MulliganScale = 1.5 };
                var cases = new[] { (Spent: 0, Swaps: 3), (Spent: maximum / 5, Swaps: 2), (Spent: maximum / 2, Swaps: 1) };
                foreach (var budget in cases)
                {
                    if (!GwentAI.Practice.WorkerSearch.RebornAllocate(plan, budget.Spent, budget.Swaps) ||
                        plan.TimeBudgetMs <= 0 || plan.Extend is < 1 or > 1.5 ||
                        plan.TimeBudgetMs * plan.MulliganScale * plan.Extend > (maximum - budget.Spent) / budget.Swaps + 0.001)
                        throw new InvalidDataException($"Invalid shared Mulligan envelope for {tier}.");
                }
                if (GwentAI.Practice.WorkerSearch.RebornAllocate(plan, maximum - 20, 1))
                    throw new InvalidDataException($"Mulligan did not stop at an exhausted budget for {tier}.");
            }
        }
        finally { Environment.SetEnvironmentVariable(variable, old); }
        Console.WriteLine("PASS: shared Mulligan allocation on all four tiers, later hands, and exhaustion.");
    }

    internal static void Apply(ModuleDefinition module)
    {
        CopyTemplate(module, WorkerType, "Reborn", 9, 7);
        var worker = module.GetType(WorkerType);
        var search = worker.Methods.Single(method => method.Name == "Search" && method.Parameters.Count == 6);
        var reborn = worker.Methods.Single(method => method.Name == "RebornMulligan");
        var first = search.Body.Instructions[0];
        var result = new VariableDefinition(search.ReturnType);
        search.Body.Variables.Add(result);
        var il = search.Body.GetILProcessor();
        il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg_0));
        foreach (var parameter in search.Parameters)
            il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg, parameter));
        foreach (var instruction in new[]
        {
            Instruction.Create(OpCodes.Call, reborn), Instruction.Create(OpCodes.Stloc, result),
            Instruction.Create(OpCodes.Ldloc, result), Instruction.Create(OpCodes.Brfalse, first),
            Instruction.Create(OpCodes.Ldloc, result), Instruction.Create(OpCodes.Ret)
        })
            il.InsertBefore(first, instruction);

        FullTurnPatch.Apply(module, worker, search);
    }

    internal static void CopyTemplate(ModuleDefinition module, string typeName, string prefix, int expectedFields, int expectedMethods)
    {
        using var template = ModuleDefinition.ReadModule(typeof(MulliganPatch).Assembly.Location);
        var source = template.GetType(typeName);
        var worker = module.GetType(typeName);
        var fields = source.Fields.Where(field => field.Name.StartsWith("m_" + prefix, StringComparison.Ordinal) ||
            field.Name.StartsWith("s_" + prefix + "Turn", StringComparison.Ordinal)).ToArray();
        var methods = source.Methods.Where(method => method.Name.StartsWith(prefix, StringComparison.Ordinal)).ToArray();
        if (fields.Length != expectedFields || methods.Length != expectedMethods)
            throw new InvalidDataException("Unexpected search patch members.");

        var types = module.GetTypeReferences().GroupBy(type => type.FullName)
            .ToDictionary(group => group.Key, group => group.First());
        var members = module.GetMemberReferences().GroupBy(member => member.FullName)
            .ToDictionary(group => group.Key, group => group.First());

        TypeReference MapType(TypeReference type)
        {
            if (type is ArrayType array && array.IsVector)
                return new ArrayType(MapType(array.ElementType));
            if (type is ByReferenceType byReference)
                return new ByReferenceType(MapType(byReference.ElementType));
            if (type is GenericInstanceType instance)
            {
                var mapped = new GenericInstanceType(MapType(instance.ElementType));
                foreach (var argument in instance.GenericArguments)
                    mapped.GenericArguments.Add(MapType(argument));
                return mapped;
            }

            return type.MetadataType switch
            {
                MetadataType.Boolean => module.TypeSystem.Boolean,
                MetadataType.Int32 => module.TypeSystem.Int32,
                MetadataType.Int64 => module.TypeSystem.Int64,
                MetadataType.Double => module.TypeSystem.Double,
                MetadataType.Object => module.TypeSystem.Object,
                MetadataType.String => module.TypeSystem.String,
                MetadataType.Void => module.TypeSystem.Void,
                _ => module.GetType(type.FullName) ?? (TypeReference?)types.GetValueOrDefault(type.FullName)
                    ?? throw new InvalidDataException($"Unknown search patch type {type.FullName}.")
            };
        }

        foreach (var field in fields)
            worker.Fields.Add(new FieldDefinition(field.Name, field.Attributes, MapType(field.FieldType)));
        foreach (var method in methods)
        {
            var target = new MethodDefinition(method.Name, method.Attributes, MapType(method.ReturnType));
            foreach (var parameter in method.Parameters)
                target.Parameters.Add(new ParameterDefinition(parameter.Name, parameter.Attributes, MapType(parameter.ParameterType)));
            worker.Methods.Add(target);
        }

        foreach (var method in methods)
        {
            var target = worker.Methods.Single(candidate => candidate.Name == method.Name);
            var body = target.Body;
            body.InitLocals = method.Body.InitLocals;
            foreach (var variable in method.Body.Variables)
                body.Variables.Add(new VariableDefinition(MapType(variable.VariableType)));
            var offsets = method.Body.Instructions.ToDictionary(instruction => instruction, _ => Instruction.Create(OpCodes.Nop));
            foreach (var instruction in method.Body.Instructions)
            {
                var mapped = offsets[instruction];
                mapped.OpCode = instruction.OpCode;
                mapped.Operand = instruction.Operand switch
                {
                    FieldReference or MethodReference => MapMember((MemberReference)instruction.Operand),
                    TypeReference type => MapType(type),
                    VariableDefinition variable => body.Variables[variable.Index],
                    ParameterDefinition parameter => target.Parameters[parameter.Index],
                    Instruction branch => offsets[branch],
                    Instruction[] branches => branches.Select(branch => offsets[branch]).ToArray(),
                    _ => instruction.Operand
                };
                body.Instructions.Add(mapped);
            }
            foreach (var handler in method.Body.ExceptionHandlers)
                body.ExceptionHandlers.Add(new ExceptionHandler(handler.HandlerType)
                {
                    TryStart = At(handler.TryStart), TryEnd = At(handler.TryEnd),
                    HandlerStart = At(handler.HandlerStart), HandlerEnd = At(handler.HandlerEnd),
                    FilterStart = At(handler.FilterStart),
                    CatchType = handler.CatchType is { } type ? MapType(type) : null,
                });

            Instruction? At(Instruction? instruction) => instruction == null ? null : offsets[instruction];
        }

        MemberReference MapMember(MemberReference member)
        {
            if (module.GetType(member.DeclaringType.FullName) is { } type)
            {
                var local = member is FieldReference
                    ? type.Fields.FirstOrDefault(field => field.FullName == member.FullName) as MemberReference
                    : type.Methods.FirstOrDefault(method => method.FullName == member.FullName);
                if (local != null) return local;
            }
            // The original AI does not ask to cancel a request. Both public signatures
            // were checked against the pinned client. Use its existing assembly scope.
            if (member is MethodReference api && member.FullName is
                "System.Boolean GwentGameplay.ARequestAction::get_CanCancel()" or
                "System.Void GwentGameplay.Player::AskCancelRequest(GwentGameplay.ARequestAction)")
            {
                var call = new MethodReference(api.Name, MapType(api.ReturnType), MapType(api.DeclaringType)) { HasThis = true };
                foreach (var arg in api.Parameters)
                    call.Parameters.Add(new ParameterDefinition(MapType(arg.ParameterType)));
                return call;
            }
            return members.GetValueOrDefault(member.FullName)
                ?? throw new InvalidDataException($"Unknown search patch member {member.FullName}.");
        }
    }
}
