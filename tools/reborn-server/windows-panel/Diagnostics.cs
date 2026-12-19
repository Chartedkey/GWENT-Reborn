using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.NetworkInformation;
using System.Text;
using System.Text.Json;
using System.Windows;
using Microsoft.Win32;

namespace Reborn.Panel;

public partial class MainWindow
{
    static string OptionsFile=>Path.Combine(Server.Layout.Data,"panel-options.json");
    record Options(bool tray,bool updates);
    string? report;

    void LoadOptions()
    {
        try
        {
            if(File.Exists(OptionsFile)&&JsonSerializer.Deserialize<Options>(File.ReadAllBytes(OptionsFile)) is {} o)
            {
                CloseToTray.IsChecked=o.tray;
                AutoCheck.IsChecked=o.updates;
            }
        }
        catch(Exception){TrayInfo.Text="Настройки панели недоступны. Применены стандартные параметры.";}
        TrayDescription();
    }

    void TrayDescription()
    {
        if(tray!=null)TrayInfo.Text=CloseToTray.IsChecked==true?
            "Крестик скрывает панель. Вернуться можно через значок в трее или ярлык сервера.":
            "Крестик закроет панель и уберёт значок. Служба продолжит работу.";
    }

    void OptionsClick(object sender,RoutedEventArgs e)
    {
        try
        {
            string pending=OptionsFile+"."+Guid.NewGuid().ToString("N");
            File.WriteAllBytes(pending,JsonSerializer.SerializeToUtf8Bytes(new Options(CloseToTray.IsChecked==true,AutoCheck.IsChecked==true)));
            File.Move(pending,OptionsFile,true);
            TrayDescription();
        }
        catch(Exception){TrayInfo.Text="Не удалось сохранить настройки панели.";}
    }

    void GoNetwork(object sender,RoutedEventArgs e)=>Navigate(ComputersNav,e);
    void GoVault(object sender,RoutedEventArgs e)=>Navigate(BackupNav,e);

    // Query only the chosen interface and enabled inbound TCP rules. No scan, changes
    // or export of Windows rule names, profiles, addresses or raw command output.
    static async Task<string> Firewall(int index,int port)
    {
        if(index<0||port is <1 or >65535)return "Сеть и правила Windows · нет выбранного интерфейса";
        string script="""
            $ErrorActionPreference='Stop'
            $p=(Get-NetConnectionProfile -InterfaceIndex INDEX | Select-Object -First 1).NetworkCategory.ToString()
            if ($p -eq 'DomainAuthenticated') {$p='Domain'}
            $rules=Get-NetFirewallPortFilter -PolicyStore ActiveStore -Protocol TCP |
              Where-Object { $_.LocalPort -contains 'PORT' } |
              Get-NetFirewallRule | Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and ($_.Profile -eq 'Any' -or $_.Profile.ToString().Contains($p)) }
            $mode=if ($rules.Action -contains 'Block') {'block'} elseif ($rules.Action -contains 'Allow') {'allow'} else {'none'}
            Write-Output "$p $mode"
            """.Replace("INDEX",index.ToString()).Replace("PORT",port.ToString());
        var start=new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe")){
            UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,
            WorkingDirectory=Environment.SystemDirectory,ArgumentList={"-NoProfile","-NonInteractive","-EncodedCommand",
                Convert.ToBase64String(Encoding.Unicode.GetBytes(script))}};
        using var job=Process.Start(start)??throw new IOException();
        var output=job.StandardOutput.ReadToEndAsync();
        var errors=job.StandardError.ReadToEndAsync();
        try{await job.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(18));}
        catch(TimeoutException){if(!job.HasExited)job.Kill(true);throw;}
        if(job.ExitCode!=0||(await errors).Length!=0)throw new IOException();
        var parts=(await output).Trim().Split(' ');
        string network=parts[0] switch {"Private"=>"Частная","Public"=>"Общедоступная","Domain"=>"Доменная",_=>"Неизвестная"};
        return network+" сеть · входящий TCP "+port+" · "+(parts.Last() switch {
            "allow"=>"есть разрешающее правило","block"=>"найдено блокирующее правило",
            "none"=>"нет отдельного правила для порта",_=>"статус неизвестен"
        })+". Фактический доступ проверьте со второго компьютера.";
    }

    static async Task<string> Diagnose()
    {
        var lines=new List<string>{"Reborn Server "+Updates.Current+" · "+DateTimeOffset.Now.ToString("u")};
        NetworkView? net=null;
        try
        {
            var service=await Server.Query<Status>("status");
            bool active=service.status=="Running";
            lines.Add(active?"Служба работает":"Служба не запущена. Проверьте раздел «Обзор».");
            if(active)
            {
                try{await CheckHealth();lines.Add("Локальная проверка /healthz прошла.");}
                catch{lines.Add("Нет ответа /healthz. Проверьте доступ к локальному адресу и фильтры VPN.");}
                try{await Server.Run("probe");lines.Add("Структура базы и канал управления доступны.");}
                catch{lines.Add("Не удалось проверить базу через службу. Откройте журнал.");}
                try{lines.Add("Внешняя копия · "+LinkLabel((await Server.Query<Destination>("backup-status")).state));}
                catch{lines.Add("Внешняя копия · статус недоступен");}
                try{net=await Server.Query<NetworkView>("devices","status");}
                catch{lines.Add("Параметры подключения недоступны.");}
            }
        }
        catch{lines.Add("Нет ответа диспетчера служб.");}
        try
        {
            var listeners=IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners();
            bool Listening(IPAddress ip,int port)=>listeners.Any(x=>x.Address.Equals(ip)&&x.Port==port);
            lines.Add("TCP 18765 · "+(Listening(IPAddress.Loopback,18765)?"порт прослушивается":"нет локального слушателя"));
            var adapters=NetworkInterface.GetAllNetworkInterfaces().Where(x=>x.OperationalStatus==OperationalStatus.Up).ToArray();
            if(adapters.Any(x=>x.NetworkInterfaceType is NetworkInterfaceType.Tunnel or NetworkInterfaceType.Ppp||
               x.Description.Contains("VPN",StringComparison.OrdinalIgnoreCase)||x.Description.Contains("WireGuard",StringComparison.OrdinalIgnoreCase)))
                lines.Add("Обнаружен туннель. При проблемах проверьте, разрешает ли VPN доступ к домашней сети.");
            if(net is {enabled:true}&&IPAddress.TryParse(net.address,out var ip))
            {
                lines.Add($"TCP {net.port} · "+(net.active&&Listening(ip,net.port)?"служба принимает подключения":"проверьте выбранный адрес в «Компьютерах»"));
                if(IPAddress.IsLoopback(ip))lines.Add("Выбран доступ только с этого компьютера.");
                else
                {
                    var adapter=adapters.FirstOrDefault(x=>x.GetIPProperties().UnicastAddresses.Any(a=>a.Address.Equals(ip)));
                    try{lines.Add(await Firewall(adapter?.GetIPProperties().GetIPv4Properties()?.Index??-1,net.port));}
                    catch{lines.Add("Не удалось прочитать профиль сети и правила брандмауэра Windows.");}
                }
            }
            else if(net!=null)lines.Add("Домашняя сеть отключена в панели.");
        }
        catch{lines.Add("Состояние локальных портов недоступно.");}
        return string.Join(Environment.NewLine,lines);
    }

    async void ProbeClick(object sender,RoutedEventArgs e)
    {
        ProbeButton.IsEnabled=ExportProbe.IsEnabled=false;
        ProbeResult.Text="Проверяем службу и сеть…";
        try
        {
            report=await Task.Run(Diagnose);
            ProbeResult.Text=report;
            ExportProbe.IsEnabled=true;
        }
        catch{ProbeResult.Text="Не удалось завершить диагностику.";}
        finally{ProbeButton.IsEnabled=true;}
    }

    internal static void ExportReport(string file,string text)
    {
        using var zip=ZipFile.Open(file,ZipArchiveMode.Create);
        using var writer=new StreamWriter(zip.CreateEntry("diagnostics.txt").Open(),Encoding.UTF8);
        writer.Write(text);
    }

    void ExportClick(object sender,RoutedEventArgs e)
    {
        if(report==null)return;
        var dialog=new SaveFileDialog{FileName=$"Reborn-Server-{DateTime.Now:yyyyMMdd-HHmmss}.zip",Filter="ZIP|*.zip"};
        if(dialog.ShowDialog(this)!=true)return;
        try{ExportReport(dialog.FileName,report);}
        catch{MessageBox.Show(this,"Выберите новое имя файла в доступной папке.","Архив не сохранён");}
    }
}
