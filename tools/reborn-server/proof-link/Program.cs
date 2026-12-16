using System.Text.Json;
internal static class Program
{
    internal static readonly string State=Directory.CreateTempSubdirectory().FullName;
    static async Task Main()
    {
        // macOS proof only. Reports are inspectable on the test process's stdin, never via HTTPS.
        var reports=new System.Collections.Concurrent.ConcurrentQueue<object>();
        var devices=new DeviceLink(Console.Error.WriteLine,report=>{
            reports.Enqueue(report);
            return Task.FromResult(true);
        });
        await devices.Start();
        while(Console.ReadLine() is string line)
        {
            using var doc=JsonDocument.Parse(line);
            if(doc.RootElement.GetProperty("op").GetString()=="reports")
            {
                Console.WriteLine(JsonSerializer.Serialize(new {ok=true,result=reports.ToArray()}));
                continue;
            }
            Console.WriteLine(await devices.Local(doc.RootElement,(_,_,_)=>Task.CompletedTask));
        }
        await devices.Stop();
        Directory.Delete(State,true);
    }
}
