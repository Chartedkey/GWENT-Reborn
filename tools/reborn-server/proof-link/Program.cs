using System.Text.Json;
internal static class Program
{
    internal static readonly string State=Directory.CreateTempSubdirectory().FullName;
    static async Task Main(string[] args)
    {
        AddressTests.Run();
        using var child=args.Length==2 ? System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(args[0]){
            UseShellExecute=false,RedirectStandardInput=true,RedirectStandardOutput=true,
            ArgumentList={"-I","-B","-u","-X","utf8",args[1],State}
        }) : null;
        var channel=new SemaphoreSlim(1);
        if(child!=null&&!JsonSerializer.Deserialize<JsonElement>(child.StandardOutput.ReadLine()!).GetProperty("ok").GetBoolean())
            throw new IOException();
        async Task<JsonElement> Command(string action,object args)
        {
            await channel.WaitAsync();
            try
            {
                await child!.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new {version=1,action,args}));
                return JsonSerializer.Deserialize<JsonElement>((await child.StandardOutput.ReadLineAsync())!);
            }
            finally{channel.Release();}
        }
        async Task Register(string installation_id,long local_id,string nickname)
        {
            if(child!=null&&!(await Command("profile-create",new {installation_id,local_id,nickname})).GetProperty("ok").GetBoolean())
                throw new IOException();
        }
        // macOS proof only. Reports are inspectable on the test process's stdin, never via HTTPS.
        var reports=new System.Collections.Concurrent.ConcurrentQueue<object>();
        var devices=new DeviceLink(Console.Error.WriteLine,report=>{
            reports.Enqueue(report);
            return Task.FromResult(true);
        },child==null?null:body=>Command("profile-sync",body),
            child==null?null:()=>Command("bots-list",new {}));
        await devices.Start();
        while(Console.ReadLine() is string line)
        {
            using var doc=JsonDocument.Parse(line);
            if(doc.RootElement.GetProperty("op").GetString()=="reports")
            {
                Console.WriteLine(JsonSerializer.Serialize(new {ok=true,result=reports.ToArray()}));
                continue;
            }
            Console.WriteLine(await devices.Local(doc.RootElement,Register));
        }
        await devices.Stop();
        if(child!=null)
        {
            child.StandardInput.Close();
            await child.WaitForExitAsync();
            if(child.ExitCode!=0)throw new IOException();
        }
        Directory.Delete(State,true);
    }
}
