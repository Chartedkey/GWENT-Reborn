using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Security.Cryptography;
using System.Reflection.PortableExecutable;

if (args is ["--w51-replay", var inputPath, var outputPath])
{
    ReplayPatch.Build(inputPath, outputPath);
    return;
}

if (args.Length >= 3 && args[0] == "--casual-ui")
{
    var pinned = File.ReadAllBytes(args[2]);
    if (Convert.ToHexStringLower(SHA256.HashData(pinned)) != args[1] ||
        args.Skip(3).Any(path => !pinned.AsSpan().SequenceEqual(File.ReadAllBytes(path))))
        throw new InvalidDataException("The released Casual binaries do not match.");
    using var resolver = new ClockPatch.EnumConstantResolver();
    using var prior = AssemblyDefinition.ReadAssembly(new MemoryStream(pinned), new ReaderParameters
    {
        InMemory = true, AssemblyResolver = resolver
    });
    CasualPatch.ReplaceUi(prior.MainModule);
    using var output = new MemoryStream();
    prior.Write(output);
    foreach (var path in args.Skip(2)) File.WriteAllBytes(path, output.ToArray());
    return;
}

if (args is not [var distribution, var expected])
    throw new ArgumentException("Expected Gwent AI distribution folder and original SHA-256.");
var copies = new[] { "GwentAI.dll", "host/GwentAI.dll", "host-core/GwentAI.dll" };
var paths = copies.Select(relative => Path.Combine(distribution,relative)).ToArray();
if (paths.Any(path => Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(path))) != expected))
    throw new InvalidDataException("Gwent AI binaries do not match the pinned original.");

using var assembly = AssemblyDefinition.ReadAssembly(paths[0], new ReaderParameters { ReadWrite = false, InMemory = true });
var roles = assembly.MainModule.GetType("GwentAI.Search.CardRoles");
var check = roles.Methods.Single(method => method.Name == "CheckClientFile" && method.Parameters.Count == 4);
var load = roles.Methods.Single(method => method.Name == "LoadDirectory");
var instructions = load.Body.Instructions;
var guards = instructions.Select((instruction, index) => (instruction, index))
    .Where(pair => pair.instruction.OpCode == OpCodes.Call && pair.instruction.Operand is MethodReference m &&
        m.FullName == check.FullName).Select(pair => pair.index).ToArray();
if (!check.IsStatic || check.Parameters[2].ParameterType.FullName != "System.String" || guards.Length != 2)
    throw new InvalidDataException("The Gwent AI definition guard changed.");
var start = guards[0] + 1;
var end = guards[1];
var removed = instructions.Skip(start).Take(end - start + 1).ToArray();
// The second call is a single straight-line statement from the pinned release.
// Remove only the pinned full-file hash check, keeping the gameplay guard.
if (removed[0].OpCode != OpCodes.Ldarg_0 || removed[1].OpCode != OpCodes.Ldloc_2 ||
    removed.Count(ins => ins.OpCode == OpCodes.Ldstr && Equals(ins.Operand,"definitions_sha256")) != 1 ||
    removed.Any(ins => ins.OpCode.FlowControl is not (FlowControl.Next or FlowControl.Call)) ||
    instructions.Any(ins => ins.Operand is Instruction target && removed.Contains(target)))
    throw new InvalidDataException("Unexpected instruction sequence for the definition guard.");

var bytes = File.ReadAllBytes(paths[0]);
using var reader = new PEReader(new MemoryStream(bytes, writable: false));
var rva = load.RVA;
var section = reader.PEHeaders.SectionHeaders.Single(item => rva >= item.VirtualAddress &&
    rva - item.VirtualAddress < item.SizeOfRawData);
var header = section.PointerToRawData + rva - section.VirtualAddress;
var headerSize = (bytes[header] & 3) switch
{
    2 => 1,
    3 => (bytes[header + 1] >> 4) * 4,
    _ => throw new InvalidDataException("Invalid IL header.")
};
var offset = header + headerSize + removed[0].Offset;
var length = instructions[end + 1].Offset - removed[0].Offset;
Array.Clear(bytes, offset, length);
MulliganPatch.VerifyBudget();
FullTurnPatch.VerifyBudget();
bytes = ClockPatch.Apply(bytes);
ClockPatch.Verify(bytes);
foreach (var path in paths) File.WriteAllBytes(path, bytes);
