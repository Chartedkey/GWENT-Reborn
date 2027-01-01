using System.Diagnostics;
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Text.Json;

internal sealed class ServerService : ServiceBase
{
    readonly CancellationTokenSource stop = new();
    readonly Process child = new();
    Task? commands;
    readonly DeviceLink devices;
    readonly SemaphoreSlim channel=new(1,1);
    readonly SemaphoreSlim submissions=new(2,2);
    static readonly UTF8Encoding Utf8 = new(false);
    static readonly object Gate = new();

    public ServerService()
    {
        devices=new(Log,SaveResult,SyncProfile,async ()=>
            JsonSerializer.Deserialize<JsonElement>(await Core(JsonSerializer.Serialize(
                new {version=1,action="bots-list",args=new {}}))));
        ServiceName = Program.Name;
        CanShutdown = true;
        AutoLog = false;
    }

    static void Log(string message)
    {
        lock (Gate)
        {
            try
            {
                var path = Path.Combine(Program.Layout.Logs, "host.log");
                if (File.Exists(path) && new FileInfo(path).Length > 1048576)
                    File.Move(path, path + ".1", true);
                File.AppendAllText(path, $"{DateTime.UtcNow:O} {message}\n");
            }
            catch (IOException) { }
        }
    }

    protected override void OnStart(string[] args)
    {
        try
        {
            RequestAdditionalTime(30000);
            var home = AppContext.BaseDirectory;
            var start = new ProcessStartInfo(Path.Combine(home, "python", "python.exe")) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = home,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardInputEncoding = Utf8, StandardOutputEncoding = Utf8,
                ArgumentList = { "-I", "-B", "-u", "-X", "utf8",
                    Path.Combine(home, "tools", "reborn-server", "windows", "core.py"), Program.State }
            };
            if (Program.Layout.Single) start.ArgumentList.Add("--single-root");
            if(args is ["restore-all",var name,var hash,var nonce])
            {
                start.ArgumentList.Add("--apply");
                foreach(var value in new[]{name,hash,nonce})start.ArgumentList.Add(value);
            }
            child.StartInfo = start;
            child.Start();
            child.ErrorDataReceived += (_, e) => { if (e.Data != null) Log(e.Data); };
            child.BeginErrorReadLine();
            var line = child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(22))
                .GetAwaiter().GetResult() ?? throw new IOException("No startup acknowledgement");
            using var ready = JsonDocument.Parse(line);
            if (!ready.RootElement.GetProperty("ok").GetBoolean()) throw new IOException("Startup failed");
            var pipe = OpenControlPipe();
            Log($"Ready host={Environment.ProcessId} python={child.Id}");
            devices.Start().GetAwaiter().GetResult();
            commands = Serve(pipe);
            _ = Watch();
        }
        catch (Exception e)
        {
            Log("Startup failure: " + e.Message);
            try { if (!child.HasExited) child.Kill(true); } catch (InvalidOperationException) { }
            throw;
        }
    }

    async Task Watch()
    {
        var ended = await Task.WhenAny(child.WaitForExitAsync(), commands!);
        if (stop.IsCancellationRequested) return;
        if (child.HasExited)
            Log($"Unexpected core exit code={child.ExitCode}. Requesting SCM recovery.");
        else
        {
            var cause = ended.Exception?.GetBaseException();
            Log($"Unexpected control channel exit type={cause?.GetType().Name} hr={cause?.HResult:X8} method={cause?.TargetSite?.Name}. Requesting SCM recovery.");
        }
        if (!child.HasExited) child.Kill(true);
        Environment.Exit(1);
    }

    // A command and its response must be indivisible across HTTP and pipe callers.
    async Task<string> Core(string line)
    {
        await channel.WaitAsync(stop.Token);
        try
        {
            await child.StandardInput.WriteLineAsync(line);
            return await child.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(40))
                ?? throw new IOException("Core closed");
        }
        catch
        {
            // Never let a delayed response be consumed by another request.
            if(!stop.IsCancellationRequested&&!child.HasExited)child.Kill(true);
            throw;
        }
        finally { channel.Release(); }
    }

    async Task<JsonElement> SyncProfile(object args)
    {
        var command=JsonSerializer.Serialize(new {version=1,action="profile-sync",args});
        return JsonSerializer.Deserialize<JsonElement>(await Core(command));
    }

    async Task<bool> SaveResult(object args)
    {
        if(!submissions.Wait(0))return false;
        try
        {
            var command=JsonSerializer.Serialize(new {version=1,action="friend-result",args});
            using var reply=JsonDocument.Parse(await Core(command));
            return reply.RootElement.GetProperty("ok").GetBoolean();
        }
        catch(Exception ex){Log("Result unavailable "+ex.GetType().Name);return false;}
        finally { submissions.Release(); }
    }

    async Task Register(string installation,long player,string nickname)
    {
        var command=JsonSerializer.Serialize(new {version=1,action="profile-create",
            args=new {installation_id=installation,local_id=player,nickname}});
        using var doc=JsonDocument.Parse(await Core(command));
        if(!doc.RootElement.GetProperty("ok").GetBoolean())throw new InvalidOperationException();
    }

    static NamedPipeServerStream OpenControlPipe()
    {
        var acl = new PipeSecurity();
        acl.SetAccessRuleProtection(true, false);
        acl.AddAccessRule(new PipeAccessRule(new SecurityIdentifier("S-1-5-2"),
            PipeAccessRights.FullControl, AccessControlType.Deny));
        foreach (var id in new[] { WindowsIdentity.GetCurrent().User!, Program.Admins, Program.SystemAccount })
            acl.AddAccessRule(new PipeAccessRule(id, PipeAccessRights.FullControl, AccessControlType.Allow));
        return NamedPipeServerStreamAcl.Create(Program.Pipe, PipeDirection.InOut, 1,
            PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.FirstPipeInstance,
            4096, 4096, acl);
    }

    async Task Serve(NamedPipeServerStream pipe)
    {
        try
        {
            while (!stop.IsCancellationRequested)
            {
                try
                {
                    await Accept(pipe);
                }
                catch (IOException e) when (e.HResult is unchecked((int)0x800700E8) or unchecked((int)0x8007006D) or unchecked((int)0x800700E9))
                {
                    // A client may already have left before Windows completes ConnectNamedPipe.
                    Log($"Control client left during accept hr={e.HResult:X8}");
                    pipe.Dispose();
                    if (stop.IsCancellationRequested) return;
                    pipe = OpenControlPipe();
                    continue;
                }
                await Exchange(pipe);
                // Windows marks the pipe Broken on EOF. IsConnected then returns
                // false, but Disconnect is still required before the next accept.
                try { pipe.Disconnect(); }
                catch (IOException e)
                {
                    Log($"Control channel reset hr={e.HResult:X8}");
                    pipe.Dispose();
                    if (stop.IsCancellationRequested) return;
                    pipe = OpenControlPipe();
                }
            }
        }
        finally { pipe.Dispose(); }
    }

    async Task Accept(NamedPipeServerStream pipe)
    {
        var connection=pipe.WaitForConnectionAsync(stop.Token);
        while(devices.Waiting&&!connection.IsCompleted)
        {
            await Task.WhenAny(connection,Task.Delay(2000,stop.Token));
            if(stop.IsCancellationRequested)break;
            await devices.Resume();
        }
        await connection;
    }

    async Task Exchange(NamedPipeServerStream pipe)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(stop.Token);
            timeout.CancelAfter(TimeSpan.FromSeconds(5));
            using var reader = new StreamReader(pipe, Utf8, leaveOpen: true);
            var line = await reader.ReadLineAsync(timeout.Token);
            if (line == null || line.Length > 32768 || !Valid(line)) return;
            // Finish exactly one exchange even if the CLI disconnects.
            using var request = JsonDocument.Parse(line);
            string response;
            if (request.RootElement.GetProperty("action").GetString()=="devices")
                response = await devices.Local(request.RootElement.GetProperty("args"),Register);
            else if(request.RootElement.GetProperty("action").GetString()=="profile-restore")
            {
                response="""{"ok":false,"error":"PauseRequired"}""";
                var args=request.RootElement.GetProperty("args");
                if(args.ValueKind==JsonValueKind.Object && args.TryGetProperty("id",out var id)
                    && id.ValueKind==JsonValueKind.String)
                {
                    var query=JsonSerializer.Serialize(new {version=1,action="profile-show",args=new {id}});
                    using var owner=JsonDocument.Parse(await Core(query));
                    if(owner.RootElement.TryGetProperty("result",out var row) &&
                       devices.CanRestore(row.GetProperty("installation_id").GetString()!,row.GetProperty("local_id").GetInt64()))
                        response=await Core(line);
                }
            }
            else response=await Core(line);
            timeout.CancelAfter(TimeSpan.FromSeconds(5));
            await pipe.WriteAsync(Utf8.GetBytes(response + "\n"), timeout.Token);
            await pipe.FlushAsync(timeout.Token);
            // Wait until the client has read the response before Disconnect discards buffers.
            await reader.ReadLineAsync(timeout.Token);
        }
        catch (OperationCanceledException) { }
        catch (IOException) when (!child.HasExited) { Log("Local client disconnected"); }
    }

    static bool Valid(string line)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            return root.ValueKind == JsonValueKind.Object && root.TryGetProperty("action", out var action)
                && root.TryGetProperty("args", out _) && action.ValueKind == JsonValueKind.String && action.GetString() is
                    "bots-list" or "bots-save" or "devices" or "restore-outcome" or "backup-list" or "backup-config" or "backup-pin" or "backup-status" or "overview" or "profile-list" or "probe" or "backup" or "restore" or "profile-create" or "profile-show" or "profile-view" or "profile-events" or "profile-copy" or "profile-restore" or "profile-label" or "history" or "receipt";
        }
        catch (JsonException) { return false; }
    }

    protected override void OnShutdown() => OnStop();

    protected override void OnStop()
    {
        stop.Cancel();
        try
        {
            try { commands?.WaitAsync(TimeSpan.FromSeconds(12)).GetAwaiter().GetResult(); }
            catch (OperationCanceledException) { }
            devices.Stop().GetAwaiter().GetResult();
            child.StandardInput.Close(); // EOF also signals stop if the host dies.
            if (!child.WaitForExit(8000)) throw new System.TimeoutException();
            Log("Stopped Python and closed control channel");
        }
        catch (Exception e)
        {
            Log("Forced shutdown: " + e.Message);
            if (!child.HasExited) child.Kill(true);
        }
        child.Dispose();
    }
}
