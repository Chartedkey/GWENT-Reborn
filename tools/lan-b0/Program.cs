using System.Reflection;
using System.Runtime.Loader;
using System.Security.Cryptography;

if (args.Length is < 2 or > 3 || (args.Length == 3 && args[2] is not ("--initialize-settings" or "--initialize-logger")))
{
    Console.Error.WriteLine("Usage: AuthorityProbe <private client directory> <GwentHost.Core.dll> [--initialize-settings|--initialize-logger]");
    return 2;
}

var managed = Path.Combine(Path.GetFullPath(args[0]), "Gwent_Data", "Managed");
var clientAssembly = Path.Combine(managed, "Assembly-CSharp.dll");
using (var client = File.OpenRead(clientAssembly))
{
    const string expected = "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f";
    if (!Convert.ToHexString(SHA256.HashData(client)).Equals(expected, StringComparison.OrdinalIgnoreCase))
        throw new InvalidDataException("Expected the original Open Beta 0.9.24.3.432 managed assembly.");
}

var host = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.GetFullPath(args[1]));
host.GetType("GwentHost.EngineLoader", throwOnError: true)!
    .GetMethod("Install")!.Invoke(null, [new[] { managed }]);
var game = Assembly.Load("Assembly-CSharp");
var factory = game.GetType("GwentVisuals.BattleSetupFactory", throwOnError: true)!;
var entry = factory.GetMethods(BindingFlags.Public | BindingFlags.Static)
    .Single(method => method.Name == "CreateServerConnector" && method.GetParameters().Length == 3);
Console.WriteLine("Native entry matched: " + entry);
try
{
    if (args.Length == 3)
    {
        System.Text.Encoding.RegisterProvider(System.Text.CodePagesEncodingProvider.Instance);
        var assets = Activator.CreateInstance(host.GetType("GwentHost.ClientAssets", true)!, Path.GetFullPath(args[0]))!;
        var settings = game.GetType("RedTools.GwentSettings")
            ?? Assembly.Load("RedTools").GetType("RedTools.GwentSettings", true)!;
        var initialize = settings.GetMethods(BindingFlags.Public | BindingFlags.Static)
            .Single(method => method.Name == "Initialize" && method.GetParameters() is [var asset, _, _, _]
                && asset.ParameterType.IsInstanceOfType(assets));
        initialize.Invoke(null, [assets, Type.Missing, Type.Missing, Type.Missing]);
        Console.WriteLine("Initialized native GwentSettings from the private client.");
    }
    if (args is [_, _, "--initialize-logger"])
    {
        var logging = Assembly.Load("RedLogger");
        var logger = Activator.CreateInstance(Assembly.Load("ConsoleLogger").GetType("RedLogger.ConsoleLogger", true)!);
        logging.GetType("RedLogger.RedLog", true)!.GetMethod("Initialize")!.Invoke(null, [logger]);
        Console.WriteLine("Initialized the native global logger.");
    }
    var connector = entry.Invoke(null, [null, null, false]);
    Console.WriteLine(connector is null ? "Native factory returned null." : "Native connector was constructed.");
    Console.WriteLine("No lobby opened. Two-client server behavior remains untested.");
    return connector is null ? 3 : 0;
}
catch (TargetInvocationException error)
{
    for (Exception? detail = error; detail is not null; detail = detail.InnerException)
        Console.Error.WriteLine(detail.GetType().FullName + ": " + detail.Message + "\n" + detail.StackTrace);
    return 3;
}
