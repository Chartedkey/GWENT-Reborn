using System;
using System.IO;
using System.Linq;
using Mono.Cecil;

internal static class VerifyClientIL
{
    private static void Main(string[] args)
    {
        if (args.Length != 3) throw new ArgumentException("RebornUI.dll, original Managed folder, pinned loader folder");
        using var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetFullPath(args[1]));
        resolver.AddSearchDirectory(Path.GetFullPath(args[2]));
        using var module = ModuleDefinition.ReadModule(args[0], new ReaderParameters { AssemblyResolver = resolver });
        foreach (var reference in module.AssemblyReferences)
        {
            if (reference.Name.StartsWith("GwentAI", StringComparison.Ordinal))
                throw new InvalidDataException("A GwentAI reference was found.");
            var assembly = resolver.Resolve(reference);
            if (assembly.Name.FullName != reference.FullName)
                throw new InvalidDataException("Assembly identity mismatch: " + reference.FullName);
        }
        foreach (var reference in module.GetTypeReferences())
            if (reference.Resolve() is null) throw new InvalidDataException(reference.FullName);
        foreach (var reference in module.GetMemberReferences())
        {
            if (reference is MethodReference method && method.Resolve() is null)
                throw new InvalidDataException(method.FullName);
            if (reference is FieldReference field && field.Resolve() is null)
                throw new InvalidDataException(field.FullName);
        }
        Console.WriteLine($"PASS: {module.GetTypeReferences().Count()} types and {module.GetMemberReferences().Count()} members resolved against the original client and pinned loader.");
    }
}
