using System.Text.Json;
internal static class Program
{
    internal static readonly string State=Directory.CreateTempSubdirectory().FullName;
    static async Task Main()
    {
        var devices=new DeviceLink(Console.Error.WriteLine);
        await devices.Start();
        while(Console.ReadLine() is string line)
        {
            using var doc=JsonDocument.Parse(line);
            Console.WriteLine(await devices.Local(doc.RootElement,(_,_,_)=>Task.CompletedTask));
        }
        await devices.Stop();
        Directory.Delete(State,true);
    }
}
