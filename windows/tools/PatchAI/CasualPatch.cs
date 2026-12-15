using Mono.Cecil;
using Mono.Cecil.Cil;

internal static class CasualPatch
{
    internal static void Apply(ModuleDefinition module)
    {
        var hooks = AddHooks(module);
        BindMenuLifecycle(module, hooks);
        var practice = module.GetType("GwentAI.Practice.PracticeAI");
        var install = practice.Methods.Single(method => method.Name == "Install");
        var first = install.Body.Instructions[0];
        var il = install.Body.GetILProcessor();
        il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg_0));
        il.InsertBefore(first, Instruction.Create(OpCodes.Ldarg_1));
        il.InsertBefore(first, Instruction.Create(OpCodes.Call, Hook("Install")));

        var casual = module.GetType("GwentAI.Practice.CasualMatch");
        var stock = casual.Methods.Single(method => method.Name == "RunStock");
        stock.Name = "ReturnToDeckPicker";
        stock.Body = new MethodBody(stock);
        var recovery = stock.Body.GetILProcessor();
        recovery.Emit(OpCodes.Ldarg_0);
        recovery.Emit(OpCodes.Call, Hook("Recover"));
        recovery.Emit(OpCodes.Ret);

        var prefix = casual.Methods.Single(method => method.Name == "CheckForUpdatePrefix");
        var failure = prefix.Body.ExceptionHandlers.Single(handler => handler.HandlerType == ExceptionHandlerType.Catch);
        var instructions = prefix.Body.Instructions;
        var handler = instructions.Skip(instructions.IndexOf(failure.HandlerStart))
            .Take(instructions.IndexOf(failure.HandlerEnd) - instructions.IndexOf(failure.HandlerStart)).ToArray();
        // Keep the quick-mode discriminator and stock behavior of other modes.
        // On a quick search failure, cancel locally and skip the original.
        var returnOriginal = handler.Single(instruction => instruction.OpCode == OpCodes.Ldc_I4_1);
        returnOriginal.OpCode = OpCodes.Ldarg_0;
        var recoverCall = Instruction.Create(OpCodes.Call, stock);
        prefix.Body.GetILProcessor().InsertAfter(returnOriginal, recoverCall);
        prefix.Body.GetILProcessor().InsertAfter(recoverCall, Instruction.Create(OpCodes.Ldc_I4_0));
        var errorLog = handler.Single(instruction => instruction.OpCode == OpCodes.Ldstr);
        errorLog.Operand = "Casual: could not schedule the local search: ";

        var update = casual.Methods.Single(method => method.Name == "Update");
        var readFailure = update.Body.ExceptionHandlers.First();
        var updateInstructions = update.Body.Instructions;
        var readCatch = updateInstructions.Skip(updateInstructions.IndexOf(readFailure.HandlerStart))
            .Take(updateInstructions.IndexOf(readFailure.HandlerEnd) - updateInstructions.IndexOf(readFailure.HandlerStart));
        var leave = readCatch.Single(instruction => instruction.OpCode == OpCodes.Leave || instruction.OpCode == OpCodes.Leave_S);
        update.Body.GetILProcessor().InsertBefore(leave, Instruction.Create(OpCodes.Ldloc, update.Body.Variables[1]));
        update.Body.GetILProcessor().InsertBefore(leave, Instruction.Create(OpCodes.Call, stock));
        foreach (var message in updateInstructions.Where(instruction => instruction.Operand is string text && text.Contains("own matchmaking")))
            message.Operand = "Casual: could not start the local game: ";

        MethodDefinition Hook(string name) => hooks.Methods.Single(method => method.Name == name);
    }

    // Only the reflection hooks are transplanted. Rebind the template's BCL
    // references to the original mod's CLR 2.0 assemblies.
    internal static void ReplaceUi(ModuleDefinition module)
    {
        var existing = module.GetType("GwentAI.Practice.LocalCasual")
            ?? throw new InvalidDataException("Local Casual hooks are absent from this release.");
        var replacement = AddHooks(module);
        // Keep the existing game-side entry points pointed at the UI hooks.
        // The rest of GwentAI, including its stock Practice and search code,
        // stays attached to the original release assembly.
        foreach (var method in module.Types.Where(type => type != existing).SelectMany(type => type.Methods))
        {
            if (!method.HasBody) continue;
            foreach (var instruction in method.Body.Instructions)
                if (instruction.Operand is MethodReference called && called.DeclaringType == existing)
                    instruction.Operand = replacement.Methods.Single(item => item.FullName == called.FullName);
        }
        module.Types.Remove(existing);
        BindMenuLifecycle(module, replacement);
    }

    // Register independently of card data/Practice initialization. Use only
    // references already present in this pinned MelonLoader 0.5.7 build.
    private static void BindMenuLifecycle(ModuleDefinition module, TypeDefinition hooks)
    {
        var mod = module.GetType("GwentAI.GwentAIMod");
        var init = mod.Methods.Single(m => m.Name == "OnInitializeMelon").Body;
        var update = mod.Methods.Single(m => m.Name == "OnUpdate").Body;
        var install = hooks.Methods.Single(m => m.Name == "Install");
        if (init.Instructions.Any(i => i.Operand == install)) return;
        var entry = update.Instructions.Single(i => i.Operand is MethodReference method &&
            method.DeclaringType.FullName == "GwentAI.Practice.PracticeAI" && method.Name == "Install");
        var args = update.Instructions.Skip(update.Instructions.IndexOf(entry) - 6).Take(6).ToArray();
        if (!args.Select(i => i.OpCode).SequenceEqual(new[] {
            OpCodes.Ldarg_0, OpCodes.Call, OpCodes.Ldarg_0, OpCodes.Call, OpCodes.Ldftn, OpCodes.Newobj }))
            throw new InvalidDataException("Unexpected Practice install arguments.");
        var first = init.Instructions[0];
        foreach (var arg in args)
            init.GetILProcessor().InsertBefore(first, arg.Operand is MethodReference method
                ? Instruction.Create(arg.OpCode, method) : Instruction.Create(arg.OpCode));
        init.GetILProcessor().InsertBefore(first, Instruction.Create(OpCodes.Call, install));
        update.GetILProcessor().InsertBefore(update.Instructions[0],
            Instruction.Create(OpCodes.Call, hooks.Methods.Single(m => m.Name == "Tick")));
    }

    private static TypeDefinition AddHooks(ModuleDefinition module)
    {
        using var template = ModuleDefinition.ReadModule(typeof(CasualPatch).Assembly.Location);
        var source = template.GetType(nameof(LocalCasual));
        var hooks = new TypeDefinition("GwentAI.Practice", source.Name, source.Attributes, module.TypeSystem.Object);
        module.Types.Add(hooks);
        foreach (var field in source.Fields)
        {
            var copy = new FieldDefinition(field.Name, field.Attributes, MapType(field.FieldType));
            if (field.HasConstant) copy.Constant = field.Constant;
            hooks.Fields.Add(copy);
        }
        foreach (var method in source.Methods)
        {
            var copy = new MethodDefinition(method.Name, method.Attributes, MapType(method.ReturnType));
            foreach (var parameter in method.Parameters)
                copy.Parameters.Add(new ParameterDefinition(parameter.Name, parameter.Attributes, MapType(parameter.ParameterType)));
            hooks.Methods.Add(copy);
        }
        foreach (var method in source.Methods)
        {
            var copy = hooks.Methods.Single(item => item.Name == method.Name);
            copy.Body.InitLocals = method.Body.InitLocals;
            foreach (var variable in method.Body.Variables)
                copy.Body.Variables.Add(new VariableDefinition(MapType(variable.VariableType)));
            var offsets = method.Body.Instructions.ToDictionary(instruction => instruction, _ => Instruction.Create(OpCodes.Nop));
            foreach (var instruction in method.Body.Instructions)
            {
                var mapped = offsets[instruction];
                mapped.OpCode = instruction.OpCode;
                mapped.Operand = instruction.Operand switch
                {
                    FieldReference field when field.DeclaringType == source => hooks.Fields.Single(item => item.Name == field.Name),
                    MethodReference called when called.DeclaringType == source => hooks.Methods.Single(item => item.Name == called.Name),
                    MethodReference called => MapMethod(called),
                    TypeReference type => MapType(type),
                    VariableDefinition variable => copy.Body.Variables[variable.Index],
                    ParameterDefinition parameter => copy.Parameters[parameter.Index],
                    Instruction branch => offsets[branch],
                    _ => instruction.Operand
                };
                copy.Body.Instructions.Add(mapped);
            }
            foreach (var handler in method.Body.ExceptionHandlers)
                copy.Body.ExceptionHandlers.Add(new ExceptionHandler(handler.HandlerType)
                {
                    TryStart = At(handler.TryStart), TryEnd = At(handler.TryEnd),
                    HandlerStart = At(handler.HandlerStart), HandlerEnd = At(handler.HandlerEnd),
                    CatchType = handler.CatchType == null ? null : MapType(handler.CatchType)
                });
            Instruction? At(Instruction? instruction) => instruction == null ? null : offsets[instruction];
        }
        return hooks;

        TypeReference MapType(TypeReference type)
        {
            if (type == source) return hooks;
            if (type is ArrayType array) return new ArrayType(MapType(array.ElementType));
            if (type is ByReferenceType reference) return new ByReferenceType(MapType(reference.ElementType));
            if (type is GenericInstanceType instance)
            {
                var copy = new GenericInstanceType(MapType(instance.ElementType));
                foreach (var argument in instance.GenericArguments) copy.GenericArguments.Add(MapType(argument));
                return copy;
            }
            if (type is GenericParameter) return type;
            if (type.Namespace != "System" && !type.Namespace.StartsWith("System.", StringComparison.Ordinal))
                throw new InvalidDataException($"Unexpected local Casual type: {type.FullName}");
            return type.MetadataType switch
            {
                MetadataType.Void => module.TypeSystem.Void,
                MetadataType.Object => module.TypeSystem.Object,
                MetadataType.String => module.TypeSystem.String,
                MetadataType.Boolean => module.TypeSystem.Boolean,
                MetadataType.Int32 => module.TypeSystem.Int32,
                MetadataType.Single => module.TypeSystem.Single,
                _ => new TypeReference(type.Namespace, type.Name, module, module.TypeSystem.CoreLibrary, type.IsValueType)
            };
        }

        MethodReference MapMethod(MethodReference called)
        {
            if (called.Name is "op_Equality" or "op_Inequality" &&
                called.DeclaringType.FullName is "System.Type" or "System.Reflection.MethodInfo")
                throw new InvalidDataException($"Original Unity Mono does not provide {called.FullName}.");
            var copy = new MethodReference(called.Name, MapType(called.ReturnType), MapType(called.DeclaringType))
            {
                HasThis = called.HasThis,
                ExplicitThis = called.ExplicitThis,
                CallingConvention = called.CallingConvention
            };
            foreach (var parameter in called.Parameters)
                copy.Parameters.Add(new ParameterDefinition(MapType(parameter.ParameterType)));
            return copy;
        }
    }
}
