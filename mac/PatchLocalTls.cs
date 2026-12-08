// Build with Mono.Cecil 0.11.6. Takes the upstream mod, the game's Managed
// directory (for the original reference scopes), and the patched output.
using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;
using static Mono.Cecil.Cil.OpCodes;

class PatchLocalTls
{
    static void Main(string[] args)
    {
        if (args.Length != 3) throw new ArgumentException("Expected INPUT MANAGED OUTPUT");
        using var module = ModuleDefinition.ReadModule(args[0]);
        using var core = ModuleDefinition.ReadModule(Path.Combine(args[1], "mscorlib.dll"));
        using var system = ModuleDefinition.ReadModule(Path.Combine(args[1], "System.dll"));
        MethodReference Method(ModuleDefinition source, string type, string name, params string[] parameters) =>
            module.ImportReference((source.GetType(type) ?? core.GetType(type) ?? throw new InvalidOperationException(type)).Methods.Single(method =>
                method.Name == name && method.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(parameters)));

        var patch = module.GetType("GwentBetaRestorationMod.Patch_GOGCertificateValidator");
        var prefix = patch.Methods.Single(method => method.Name == "Prefix");
        var validate = patch.Methods.Single(method => method.Name == "AcceptAll");

        // Leave the original GOG validator in place. The service callback
        // installed by Apply and ConfigureServicePostfix is the pinned one.
        prefix.Body = new Mono.Cecil.Cil.MethodBody(prefix);
        var il = prefix.Body.GetILProcessor();
        il.Emit(Ldc_I4_1);
        il.Emit(Ret);

        validate.Name = "ValidateLocalCertificate";
        validate.Body = new Mono.Cecil.Cil.MethodBody(validate);
        il = validate.Body.GetILProcessor();
        var reject = Instruction.Create(Ldc_I4_0);
        il.Emit(Ldarg_1);
        il.Emit(Brfalse, reject);
        il.Emit(Ldarg_3);
        il.Emit(Ldc_I4_3); // Allow chain errors for the pinned self-signed leaf only.
        il.Emit(And);
        il.Emit(Brtrue, reject);
        var hash = new VariableDefinition(module.ImportReference(core.GetType("System.Security.Cryptography.SHA256")));
        validate.Body.Variables.Add(hash);
        il.Emit(Call, Method(core, "System.Security.Cryptography.SHA256", "Create"));
        il.Emit(Stloc, hash);
        il.Emit(Ldloc, hash);
        il.Emit(Ldarg_1);
        il.Emit(Callvirt, Method(system, "System.Security.Cryptography.X509Certificates.X509Certificate", "GetRawCertData"));
        il.Emit(Callvirt, Method(core, "System.Security.Cryptography.HashAlgorithm", "ComputeHash", "System.Byte[]"));
        il.Emit(Ldloc, hash);
        il.Emit(Callvirt, Method(core, "System.IDisposable", "Dispose"));
        il.Emit(Call, Method(core, "System.Convert", "ToBase64String", "System.Byte[]"));
        il.Emit(Ldstr, "REBORN_MAC_CERT_SHA256");
        il.Emit(Call, Method(core, "System.Environment", "GetEnvironmentVariable", "System.String"));
        il.Emit(Call, Method(core, "System.String", "op_Equality", "System.String", "System.String"));
        il.Emit(Ret);
        il.Append(reject);
        il.Emit(Ret);
        module.Write(args[2]);
    }
}
