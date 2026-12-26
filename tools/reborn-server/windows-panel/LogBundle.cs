using System.IO;
using System.IO.Compression;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using Microsoft.Win32;

namespace Reborn.Panel;

public partial class MainWindow
{
    // Do not export arbitrary text (including exception details and snapshot names).
    static readonly Regex Stamp = new(@"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d{1,7})?Z? ", RegexOptions.CultureInvariant);
    static readonly Regex Event = new(@"^(?:(?:INFO|WARNING|ERROR|CRITICAL) )?(?:"+
        @"Command rejected \((?:ValueError|TypeError|OSError|RuntimeError|TimeoutError|KeyError|PermissionError)\)|"+
        @"Completed (?:friend-result|backup|restore|backup-config|backup-pin|profile-copy|profile-label|profile-restore|devices|probe|stop)|"+
        @"Result unavailable (?:IOException|TimeoutException|InvalidDataException|InvalidOperationException)|"+
        @"Friend match secondary metadata mismatch|Core stopped|Core failed|Device listener ready|"+
        @"Control channel reset|Control client left during accept|Local client disconnected|"+
        @"Ready host|Ready at|Unexpected core exit|Unexpected control channel exit|Startup failure|"+
        @"Stopped Python and closed control channel|Forced shutdown|Pre-migration snapshot verified|"+
        @"Applied Windows schema revision|Skipped invalid snapshot|Expired verified snapshot|"+
        @"Snapshot verification failed|Manual snapshot verified|Test restore verified|Full restore rejected)(?=$|[\s=:])",
        RegexOptions.CultureInvariant);
    static string? SafeEvent(string line)
    {
        var stamp=Stamp.Match(line);
        if(!stamp.Success)return null;
        var field=line[stamp.Length..];
        var evt=Event.Match(field);
        if(evt.Success)return stamp.Value+evt.Value;
        foreach(var word in new[]{"ERROR","WARNING","CRITICAL","INFO"})
            if(field.StartsWith(word+" ",StringComparison.Ordinal))return stamp.Value+word+" other";
        return stamp.Value+"other";
    }

    internal static void WriteLogBundle(string destination,string logs,string diagnostics)
    {
        var names=new[]{"host.log","host.log.1","core.log","core.log.1","core.log.2","core.log.3"};
        var files=new List<object>();
        var pending=destination+"."+Guid.NewGuid().ToString("N")+".part";
        try
        {
            using(var zip=ZipFile.Open(pending,ZipArchiveMode.Create))
            {
                void Add(string name,string body)
                {
                    using var writer=new StreamWriter(zip.CreateEntry(name).Open(),new UTF8Encoding(false));
                    writer.Write(body);
                }
                Add("diagnostics.txt",diagnostics);
                foreach(var name in names)
                {
                    string body;
                    int kept=0,omitted=0;
                    bool truncated;
                    try
                    {
                        var path=Path.Combine(logs,name);
                        if((File.GetAttributes(logs)&FileAttributes.ReparsePoint)!=0 ||
                           (File.GetAttributes(path)&(FileAttributes.ReparsePoint|FileAttributes.Directory))!=0)
                            throw new IOException("unsafe log");
                        using var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
                        const int limit=2*1024*1024;
                        var length=stream.Length;
                        truncated=length>limit;
                        stream.Position=Math.Max(0,length-limit);
                        var data=new byte[(int)Math.Min(length,limit)];
                        stream.ReadExactly(data);
                        using var reader=new StringReader(Encoding.UTF8.GetString(data).TrimStart('\uFEFF'));
                        if(truncated)reader.ReadLine();
                        var result=new StringBuilder();
                        while(reader.ReadLine() is {} line)
                        {
                            if(line.Length<=4096&&SafeEvent(line) is {} text)
                            {
                                result.AppendLine(text);
                                kept++;
                            }
                            else omitted++;
                        }
                        body=result.ToString();
                    }
                    catch(Exception ex) when(ex is IOException or UnauthorizedAccessException)
                    {
                        files.Add(new {name,unavailable=true});
                        continue;
                    }
                    Add("Logs/"+name,body);
                    files.Add(new {name,kept,omitted,truncated});
                }
                Add("manifest.json",JsonSerializer.Serialize(new{schema=1,version=Updates.Current.ToString(),
                    created=DateTimeOffset.UtcNow,host_time="UTC",core_time="local",offset=DateTimeOffset.Now.Offset,files}));
            }
            File.Move(pending,destination);
        }
        finally { if(File.Exists(pending))File.Delete(pending); }
    }

    async void CollectLogsClick(object sender,RoutedEventArgs e)
    {
        var dialog=new SaveFileDialog{FileName=$"Reborn-Server-Logs-{DateTime.Now:yyyyMMdd-HHmmss}.zip",Filter="ZIP|*.zip"};
        if(dialog.ShowDialog(this)!=true)return;
        var file=dialog.FileName;
        CollectLogs.IsEnabled=false;
        try
        {
            var text=await Task.Run(Diagnose);
            await Task.Run(()=>WriteLogBundle(file,Server.Layout.Logs,text));
            MessageBox.Show(this,"Архив с отчётом и событиями службы сохранён на этом компьютере.","Reborn Server");
        }
        catch { MessageBox.Show(this,"Выберите новое имя файла в доступной папке.","Архив не сохранён"); }
        finally { CollectLogs.IsEnabled=true; }
    }
}
