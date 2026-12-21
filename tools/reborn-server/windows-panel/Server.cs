using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;

namespace Reborn.Panel;

internal record Player(string id, string installation_id, long local_id, string nickname)
{
    public string? label {get;init;}
    public string Display=>string.IsNullOrEmpty(label)?nickname:label;
    public string Presence {get;init;}="Не в сети";
    public string Short => Presence+"  ·  "+id[..8];
    public bool Matches(string term) => new[] { id, installation_id, nickname, Display, local_id.ToString() }
        .Any(s => s.Contains(term, StringComparison.OrdinalIgnoreCase));
}
internal record Match(string match_id,string status,string p1,string p2,int side,
    DateTimeOffset? received,int? seconds,int? f1,int? f2,string? winner,int[]? rounds,string? reason)
{
    public bool Confirmed=>status=="agreed"&&received!=null&&rounds is {Length:2}&&winner is "p1" or "p2" or "draw";
    public bool Won=>Confirmed&&winner=="p"+side;
    public string Label=>status switch
    {
        "agreed" when Confirmed=>winner=="draw"?"Ничья":Won?"Победа":"Поражение",
        "agreed"=>"Согласован · архив", "pending"=>"Ожидается подтверждение",
        "conflicted"=>"Расхождение данных", "aborted"=>"Прерван", _=>"Неизвестно"
    };
    static string Faction(int? f)=>f switch {
        2=>"Чудовища",4=>"Нильфгаард",8=>"Королевства Севера",16=>"Скоя’таэли",32=>"Скеллиге",_=>"—"
    };
    public string Pair=>Confirmed?$"{p1}   {rounds![0]} : {rounds[1]}   {p2}":$"{p1}   ·   {p2}";
    public string Detail=>status=="conflicted"?"Матч не учтён":received==null?"Без метаданных":
        $"{Faction(f1)}   /   {Faction(f2)}"+(Confirmed&&reason=="conceded"?"   ·   Сдача":"");
    public string Stamp=>received==null?"":received.Value.ToLocalTime().ToString("dd.MM.yyyy  HH:mm")+
        (status=="conflicted"?"":"   ·   "+TimeSpan.FromSeconds(seconds??0).ToString("c"));
    public string Tint=>!Confirmed?"#E5BB75":Won?"#86D79A":winner=="draw"?"#B2CFE7":"#F4AB91";
}
internal record OverviewData(int profiles, long database_bytes, DateTimeOffset? backup_utc, int pid, int host_pid);
internal record Status(bool installed, string? status, string? startup);
internal record Entry(DateTime At, string Text, string Original)
{
    public bool Issue=>new[]{" WARNING "," ERROR "," CRITICAL ","failed","failure","Unexpected","Forced shutdown","Exception"}
        .Any(word=>Original.Contains(word,StringComparison.OrdinalIgnoreCase));
    public string Time => At.ToString("dd.MM  HH:mm:ss");
    public static Entry Parse(string line)
    {
        int length = line.Length > 28 && line[10]=='T' ? 28 : 23;
        DateTime at = DateTime.MinValue;
        if (line.Length <= length || !DateTime.TryParse(line[..length].Replace(',', '.'),
            CultureInfo.InvariantCulture, DateTimeStyles.AssumeLocal, out at))
            return new(DateTime.MinValue, line, line);
        var text = line[(length+1)..];
        if (text.StartsWith("INFO ")) text = text[5..];
        return new(at, text switch
        {
            _ when text.StartsWith("Ready host=") => "Служба запущена",
            _ when text.StartsWith("Ready at ") => "Локальный сервер готов",
            _ when text.StartsWith("Local SQLite snapshot verified") => "Ежедневная копия проверена",
            _ when text.StartsWith("Manual snapshot verified") => "Ручная копия проверена",
            _ when text.StartsWith("Stopped Python") => "Служба остановлена",
            "Completed backup" => "Резервное копирование завершено",
            "Completed restore" => "Тестовое восстановление завершено",
            "Completed probe" => "Канал управления проверен",
            "Completed profile-show" => "Прочитана карточка игрока",
            _ when text.StartsWith("Applied Windows schema revision") => "Структура хранилища подготовлена",
            _ when text.StartsWith("Completed profile-create") => "Профиль зарегистрирован",
            _ when text.StartsWith("Completed friend-result") => "Получена квитанция Friend Match",
            _ when text.StartsWith("Completed receipt") => "Получена квитанция матча",
            _ when text.StartsWith("Core stopped") => "Ядро остановлено",
            _ => text
        }, line);
    }
}

internal static class Server
{
    public static readonly string Home = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, ".."));
    public static readonly Installation Layout = Installation.FromHome(Home);
    public static Task<string> Run(params string[] args)=>Execute(null,args);
    public static async Task<string> Execute(string? input,params string[] args)
    {
        var start = new ProcessStartInfo(Path.Combine(Home,"RebornServer.exe"))
        {
            WorkingDirectory=Home, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardInput=input!=null, RedirectStandardError=true, RedirectStandardOutput=true,
            StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
        };
        foreach(var arg in args) start.ArgumentList.Add(arg);
        using var p = Process.Start(start) ?? throw new IOException("CLI не запущен");
        if(input!=null)
        {
            await p.StandardInput.BaseStream.WriteAsync(Encoding.UTF8.GetBytes(input+"\n"));
            p.StandardInput.Close();
        }
        var output = p.StandardOutput.ReadToEndAsync();
        var error = p.StandardError.ReadToEndAsync();
        try
        {
            if(args[0]=="restore-all")await p.WaitForExitAsync();
            else await p.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(args[0]=="restart"?100:55));
        }
        catch(TimeoutException) { if(!p.HasExited)p.Kill(); throw; }
        if (p.ExitCode==3 && args is ["health"])
            throw new System.Net.Http.HttpRequestException("Локальная HTTP-проверка недоступна.");
        if (p.ExitCode!=0)
        {
            string message=(await error).Trim();
            if(message.Length==0)
            {
                try
                {
                    using var body=JsonDocument.Parse(await output);
                    message=body.RootElement.GetProperty("error").GetString() switch
                    {
                        "FileExistsError"=>"Каталог восстановления уже существует.",
                        "PauseRequired"=>"Закройте игру и лаунчер игрока, отключите его синхронизацию в разделе «Компьютеры» и дождитесь статуса «Не в сети».",
                        "ValueError"=>"Не удалось проверить данные или копию.",
                        var code=>code??"Ошибка службы"
                    };
                }
                catch(JsonException){message="Служба не вернула ответ";}
            }
            throw new IOException(args[0]+" · "+message);
        }
        return (await output).Trim();
    }
    public static async Task<T> Query<T>(params string[] args)
    {
        using var doc = JsonDocument.Parse(await Run(args));
        var root = doc.RootElement;
        return (root.TryGetProperty("result",out var result)?result:root).Deserialize<T>()
            ?? throw new IOException("Пустой ответ службы");
    }

    static (int Pid, long Started, long Ticks, long Stamp)? previous;
    public static string Metrics(OverviewData d)
    {
        try
        {
            using var core = Process.GetProcessById(d.pid);
            using var host = Process.GetProcessById(d.host_pid);
            var started = host.StartTime.ToUniversalTime();
            var elapsed = DateTime.UtcNow-started;
            long cpu = core.TotalProcessorTime.Ticks+host.TotalProcessorTime.Ticks;
            long stamp = Stopwatch.GetTimestamp();
            var ram = (core.WorkingSet64+host.WorkingSet64)/1048576.0;
            string pct = "…";
            if(previous is {} last && last.Pid==d.pid && last.Started==started.Ticks && cpu>=last.Ticks)
                pct = $"{Math.Clamp(100.0*(cpu-last.Ticks)/Stopwatch.GetElapsedTime(last.Stamp,stamp).Ticks/Environment.ProcessorCount,0,100):N1} %";
            previous=(d.pid,started.Ticks,cpu,stamp);
            return $"Работает {(int)elapsed.TotalHours} ч {elapsed.Minutes} мин     CPU · {pct}     RAM · {ram:N0} МБ";
        }
        catch(Exception e) when(e is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {return "Показатели процессов недоступны";}
    }
}

internal record SnapshotView(long revision,DateTimeOffset? updated,DateTimeOffset? requested,long level,long experience,int copies,
    string[]? collection,string[]? decks,long kegs,long Gold,long Scraps,long Powder,bool w4=false,int crowns=0,string[]? tasks=null)
{
    public string Describe(string section,string identity,bool enabled)
    {
        string hint=enabled?"Синхронизация разрешена":"Синхронизация выключена";
        if(revision==0)return $"{hint}\nПрофиль ещё не передан. Разрешите обмен в разделе «Компьютеры» и выберите «Синхронизация» в лаунчере.\n\n{identity}";
        var stamp=$"{hint}   ·   Версия {revision}\nСохранено на сервере   {updated?.LocalDateTime:g}\n\n";
        if(w4 && section=="id")
        {
            stamp+=$"Прогрессия W4   ·   Короны за день   {crowns}   ·   Сброс в 04:00 (UTC+3)\n";
            stamp+=(tasks is {Length:>0}?string.Join("\n",tasks):"Задания появятся после синхронизации.")+"\n\n";
        }
        if(requested is {} contact&&section=="id")
            stamp+=$"Последний запрос лаунчера   {contact.LocalDateTime:g}\n\n";
        return stamp+(section switch {
            "cards"=>"Карта (ID)     Обычные     ★ Премиальные\n\n"+string.Join("\n",collection!),
            "decks"=>"◆ Активная колода    ·    ★ Премиальная карта\n\n"+string.Join("\n\n",decks!),
            _=>$"Уровень   {level}     ·     Всего опыта   {experience:N0}\nКарт   {copies:N0}    ·    Уникальных   {collection!.Length}    ·    Колод   {decks!.Length}\n\nРуда   {Gold:N0}     ·     Обрывки   {Scraps:N0}\nПыль   {Powder:N0}     ·     Бочки   {kegs:N0}\n\n{identity}"
        });
    }
}
