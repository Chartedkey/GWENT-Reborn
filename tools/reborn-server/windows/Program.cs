using System.Diagnostics;
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Text.Json;

internal static class Program
{
    internal const string Name = "RebornServerW1";
    internal const string Pipe = Name + ".control.v1";
    internal static readonly Installation Layout = Installation.FromHome(AppContext.BaseDirectory);
    internal static readonly string State = Layout.Data;
    static readonly string Home = Layout.Home;
    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(45);
    static readonly UTF8Encoding Utf8 = new(false);
    internal static readonly SecurityIdentifier Admins = new("S-1-5-32-544");
    internal static readonly SecurityIdentifier SystemAccount = new("S-1-5-18");

    static void Sc(params string[] args)
    {
        var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "sc.exe"))
        {
            UseShellExecute = false, RedirectStandardOutput = true
        };
        foreach (var arg in args) start.ArgumentList.Add(arg);
        using var p = Process.Start(start)!;
        var message = p.StandardOutput.ReadToEnd();
        p.WaitForExit();
        if (p.ExitCode != 0) throw new InvalidOperationException($"SCM {args[0]} ({p.ExitCode}): {message}");
    }

    static ServiceController? FindService()
    {
        ServiceController? mine = null;
        foreach (var s in ServiceController.GetServices())
        {
            if (s.ServiceName.Equals(Name, StringComparison.OrdinalIgnoreCase)) mine = s;
            else s.Dispose();
        }
        return mine;
    }

    static void CheckLocal(string path)
    {
        if (new DriveInfo(Path.GetPathRoot(path)!).DriveType != DriveType.Fixed)
            throw new IOException("Local fixed disk required");
        for (var d = new DirectoryInfo(path); d != null; d = d.Parent)
            if (d.Exists && d.Attributes.HasFlag(FileAttributes.ReparsePoint))
                throw new IOException("Reparse points are not supported");
    }

    static void PrivateState(string path)
    {
        CheckLocal(path);
        var directory = new DirectoryInfo(path);
        var acl = new DirectorySecurity();
        acl.SetAccessRuleProtection(true, false);
        acl.SetOwner(Admins);
        var sid = new NTAccount(@"NT SERVICE\" + Name).Translate(typeof(SecurityIdentifier));
        foreach (var id in new IdentityReference[] { Admins, SystemAccount, sid })
            acl.AddAccessRule(new FileSystemAccessRule(id,
                id.Equals(sid) ? FileSystemRights.Modify : FileSystemRights.FullControl,
                InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                PropagationFlags.None, AccessControlType.Allow));
        if (!directory.Exists) directory.Create(acl);
        var existing = directory.GetAccessControl();
        var owner = existing.GetOwner(typeof(SecurityIdentifier));
        if (!Admins.Equals(owner) && !SystemAccount.Equals(owner))
            throw new IOException("Unexpected server data directory owner");
        if (!existing.AreAccessRulesProtected || existing.GetAccessRules(true, true, typeof(SecurityIdentifier))
            .Cast<FileSystemAccessRule>().Any(rule =>
                !Admins.Equals(rule.IdentityReference) && !SystemAccount.Equals(rule.IdentityReference)
                && !sid.Equals(rule.IdentityReference)))
            throw new IOException("Unexpected access to server data directory");
    }

    static void Install()
    {
        CheckLocal(Home);
        if (Layout.Single)
        {
            Layout.VerifyRoot();
            Layout.VerifyFolder(Home);
        }
        var exe = Path.Combine(Home, "RebornServer.exe");
        var source = Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory);
        if (!File.Exists(Path.Combine(source, "python", "python.exe")) ||
            !File.Exists(Path.Combine(source, "tools", "reborn-server", "windows", "core.py")))
            throw new IOException("Extract the full Windows x64 kit first");
        if (!source.Equals(Home, StringComparison.OrdinalIgnoreCase))
        {
            if (Directory.Exists(Home))
                throw new IOException($"Installation directory already exists. Use {exe} install to re-register.");
            var stage = Home + "." + Guid.NewGuid().ToString("N");
            Directory.CreateDirectory(stage);
            foreach (var file in Directory.EnumerateFiles(source, "*", new EnumerationOptions
                     { RecurseSubdirectories = true, AttributesToSkip = FileAttributes.ReparsePoint, IgnoreInaccessible = false }))
            {
                var dest = Path.Combine(stage, Path.GetRelativePath(source, file));
                Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                File.Copy(file, dest);
            }
            Directory.Move(stage, Home);
        }
        Sc("create", Name, "binPath=", $"\"{exe}\" service", "start=", "demand",
           "obj=", @"NT SERVICE\" + Name, "DisplayName=", "Reborn Server (W1)");
        try
        {
            PrivateState(State);
            if (Layout.Single)
                foreach (var directory in new[] { Layout.Logs, Layout.Backups, Layout.Restored })
                    PrivateState(directory);
            Sc("failure", Name, "reset=", "86400", "actions=", "restart/5000/restart/15000/none/0");
            Sc("config", Name, "start=", "auto");
        }
        catch
        {
            Sc("delete", Name);
            throw;
        }
        Console.WriteLine(exe);
    }

    static void Stop(ServiceController service)
    {
        if (service.Status == ServiceControllerStatus.Stopped) return;
        if (service.Status != ServiceControllerStatus.StopPending) service.Stop();
        service.WaitForStatus(ServiceControllerStatus.Stopped, Timeout);
    }

    static async Task<int> Request(string action, object args)
    {
        using var pipe = new NamedPipeClientStream(".", Pipe, PipeDirection.InOut, PipeOptions.Asynchronous,
                                                    TokenImpersonationLevel.Identification);
        using var timeout = new CancellationTokenSource(Timeout);
        await pipe.ConnectAsync(4000, timeout.Token);
        var message = JsonSerializer.Serialize(new { version = 1, action, args });
        if (message.Length > 32768) throw new ArgumentException("Request exceeds 32 KiB");
        await pipe.WriteAsync(Utf8.GetBytes(message + "\n"), timeout.Token);
        using var reader = new StreamReader(pipe, Utf8);
        var line = await reader.ReadLineAsync(timeout.Token) ?? throw new IOException("Service disconnected");
        using var response = JsonDocument.Parse(line);
        Console.WriteLine(line);
        return response.RootElement.GetProperty("ok").GetBoolean() ? 0 : 1;
    }

    // A whole-database restore is deliberately absent from the TCP and named-pipe APIs.
    // The local administrator must stop network access, select a verified SHA and confirm.
    static async Task<int> RestoreAll(ServiceController service, string name, string hash)
    {
        if (!System.Text.RegularExpressions.Regex.IsMatch(name, @"\Areborn-[0-9]{4}-[0-9]{2}-[0-9]{2}(-manual-[0-9]{6}Z-[a-f0-9]{32})?\z")
            || hash.Length!=64 || !hash.All(Uri.IsHexDigit)
            || !new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))
            throw new InvalidOperationException("Проверьте права администратора и выбранную копию.");
        var file=Path.Combine(State,"devices-v1.json");
        if(File.Exists(file))
        {
            using var config=JsonDocument.Parse(File.ReadAllBytes(file));
            if(config.RootElement.GetProperty("enabled").GetBoolean())
                throw new InvalidOperationException("Отключите домашнюю сеть в разделе «Компьютеры».");
        }
        var active=service.Status==ServiceControllerStatus.Running;
        if(!active && service.Status!=ServiceControllerStatus.Stopped)
            throw new InvalidOperationException("Дождитесь завершения операции со службой.");
        if(active)Stop(service);
        string reply;
        try
        {
            var start=new ProcessStartInfo(Path.Combine(Home,"python","python.exe")) {
                WorkingDirectory=Home, UseShellExecute=false, CreateNoWindow=true, RedirectStandardOutput=true,
                StandardOutputEncoding=Utf8, ArgumentList={"-I","-B","-u","-X","utf8",
                    Path.Combine(Home,"tools","reborn-server","windows","core.py"),State}
            };
            if(Layout.Single)start.ArgumentList.Add("--single-root");
            foreach(var value in new[]{"--apply",name,hash})start.ArgumentList.Add(value);
            using var job=Process.Start(start)??throw new IOException("Ядро недоступно.");
            reply=await job.StandardOutput.ReadToEndAsync();
            await job.WaitForExitAsync();
            if(job.ExitCode!=0)throw new IOException("Восстановление не завершено. Проверьте копию и журнал.");
        }
        finally
        {
            if(active)
            {
                service.Start();
                service.WaitForStatus(ServiceControllerStatus.Running,Timeout);
            }
        }
        Console.WriteLine(reply.Trim());
        return 0;
    }

    static async Task<int> Main(string[] args)
    {
        try
        {
            if (args is ["service"])
            {
                ServiceBase.Run(new ServerService());
                return 0;
            }
            Console.OutputEncoding = Utf8;
            using var service = FindService();
            if (args is ["status"])
            {
                Console.WriteLine(JsonSerializer.Serialize(new { installed = service != null,
                    status = service?.Status.ToString(), startup = service?.StartType.ToString() }));
                return 0;
            }
            if (args is ["install"])
            {
                if (service != null) throw new InvalidOperationException("Service already installed");
                Install();
                return 0;
            }
            if (args is ["logs"])
            {
                foreach (var file in new[] { "host.log", "core.log" })
                {
                    var path = Path.Combine(Layout.Logs, file);
                    if (!File.Exists(path)) continue;
                    using var stream = new FileStream(path, FileMode.Open, FileAccess.Read,
                        FileShare.ReadWrite | FileShare.Delete);
                    using var reader = new StreamReader(stream, Utf8);
                    var tail = new Queue<string>(60);
                    while (reader.ReadLine() is string line)
                    {
                        if (tail.Count == 60) tail.Dequeue();
                        tail.Enqueue(line);
                    }
                    foreach (var line in tail) Console.WriteLine(line);
                }
                return 0;
            }
            if (args is ["health"])
            {
                using var http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
                    { Timeout = TimeSpan.FromSeconds(4) };
                try
                {
                    using var response = await http.GetAsync("http://127.0.0.1:18765/healthz");
                    response.EnsureSuccessStatusCode();
                    Console.WriteLine(await response.Content.ReadAsStringAsync());
                    return 0;
                }
                catch (Exception e) when (e is HttpRequestException { StatusCode: null } or TaskCanceledException)
                {
                    // CLI and setup still fail closed. Only the local panel can
                    // distinguish an unreachable listener from a database error.
                    Console.Error.WriteLine("Local health transport unavailable: " + e.GetType().Name);
                    return 3;
                }
            }
            if (service == null) throw new InvalidOperationException("Run install first");
            switch (args)
            {
                case ["devices", var op]: return await Request("devices",new {op,value=""});
                case ["devices", var op, var value]: return await Request("devices",new {op,value});
                case ["startup", "auto"]: Sc("config", Name, "start=", "auto"); return 0;
                case ["startup", "manual"]: Sc("config", Name, "start=", "demand"); return 0;
                case ["stop"]: Stop(service); return 0;
                case ["uninstall"]: Stop(service); Sc("delete", Name); return 0;
                case ["start"] or ["restart"]:
                    if (args[0] == "restart") Stop(service);
                    if (service.Status == ServiceControllerStatus.Stopped) service.Start();
                    service.WaitForStatus(ServiceControllerStatus.Running, Timeout);
                    return 0;
                case ["restore-all",var snapshot,var hash,"--confirm"]:
                    return await RestoreAll(service,snapshot,hash);
                case ["backup-config"]:
                    if (!Console.IsInputRedirected || service.Status!=ServiceControllerStatus.Running)
                        throw new InvalidOperationException("Требуется запущенная служба и ввод JSON.");
                    Console.InputEncoding=Utf8;
                    using(var policy=JsonDocument.Parse(Console.ReadLine()??""))
                        return await Request("backup-config",policy.RootElement);
                case ["backup-pin",var keyName,var digest,var flag]:
                    return await Request("backup-pin",new {name=keyName,sha256=digest,pinned=bool.Parse(flag)});
                case ["backup-status"] or ["backup-list"] or ["backup"] or ["probe"] or ["overview"] or ["profile-list"]: return await Request(args[0], new {});
                case ["restore", var name]: return await Request("restore", new { name });
                case ["profile-create", var installation, var local, var nickname]:
                    return await Request("profile-create", new { installation_id = installation,
                        local_id = long.Parse(local), nickname });
                case ["profile-show", var id]: return await Request("profile-show", new { id });
                case ["profile-view", var uid]: return await Request("profile-view", new { id=uid });
                case ["profile-events", var key]: return await Request("profile-events",new {id=key});
                case ["profile-copy", var owner, var rev]:
                    return await Request("profile-copy",new {id=owner,revision=long.Parse(rev)});
                case ["profile-restore", var target, var expected, var token]:
                    return await Request("profile-restore",new {id=target,revision=long.Parse(expected),value=token});
                case ["profile-label", var who, var oldLabel, var label]:
                    return await Request("profile-label",new {id=who,previous=oldLabel,value=label});
                case ["history", var player]: return await Request("history", new { id = player });
                case ["receipt", var file]:
                    if (new FileInfo(file).Length > 16384) throw new IOException("Receipt exceeds 16 KiB");
                    using (var body = JsonDocument.Parse(File.ReadAllText(file)))
                        return await Request("receipt", body.RootElement);
                default: throw new ArgumentException("install | uninstall | start | stop | restart | status | health | logs | probe | overview | profile-list | startup auto|manual | backup-list | backup | restore NAME | profile-create INSTALLATION_UUID LOCAL_ID NAME | profile-show ID | history ID | receipt FILE");
            }
        }
        catch (Exception e)
        {
            Console.Error.WriteLine(e.Message);
            return 1;
        }
    }
}
