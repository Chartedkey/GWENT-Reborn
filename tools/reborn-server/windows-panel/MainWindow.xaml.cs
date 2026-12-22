using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;

namespace Reborn.Panel;

public partial class MainWindow : Window
{
    readonly DispatcherTimer timer=new(){Interval=TimeSpan.FromSeconds(10)};
    readonly SemaphoreSlim gate=new(1);
    Player[] players=[];
    bool running, switching, initialized;
    int request;

    readonly bool smoke = Environment.GetCommandLineArgs().Contains("--smoke") &&
        Environment.GetEnvironmentVariable("GITHUB_ACTIONS")=="true";

    public MainWindow()
    {
        InitializeComponent();
        Width=Math.Min(Width,SystemParameters.WorkArea.Width);
        Height=Math.Min(Height,SystemParameters.WorkArea.Height);
        SourceInitialized+=(_,_)=>{
            // Windows 11 immersive dark title bar. Older Windows keeps its system title.
            int dark=1;
            DwmSetWindowAttribute(new System.Windows.Interop.WindowInteropHelper(this).Handle,20,ref dark,sizeof(int));
        };
        Scroll.SizeChanged+=(_,_)=>{
            bool compact=Scroll.ActualWidth<960;
            Brand.Width=Scroll.ActualHeight<750 ? 128:162;
            FooterArt.Visibility=Scroll.ActualHeight<760?Visibility.Collapsed:Visibility.Visible;
            Indicator.MinWidth=compact?0:328;
            Indicator.Margin=new Thickness(0,0,compact?8:24,0);
            foreach(var button in new[]{Toggle,Restart,LogButton})
            {
                button.Padding=new Thickness(compact?8:16,10,compact?8:16,10);
                button.FontSize=compact?16:18;
            }
            Cards.Columns=Scroll.ActualWidth<987?2:4;
            Banners.Visibility=Scroll.ActualWidth<927?Visibility.Collapsed:Visibility.Visible;
        };
        VersionLabel.Text="Reborn Server  "+Updates.Current;
        timer.Tick+=async (_,_)=>{if(!busy)await Refresh();};
        Loaded+=async (_,_)=>{
            if(initialized)return;
            initialized=true;
            InstallTray();
            LoadOptions();
            Paths();
            SyncControls();
            await Refresh();
            if(smoke){await Smoke();return;}
            timer.Start();
            if(AutoCheck.IsChecked==true)await CheckUpdates(false);
        };
        Closed+=(_,_)=>{timer.Stop();DisposeTray();};
    }
    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd,int attribute,ref int value,int size);

    void ClearData()
    {
        Count.Content=Database.Content=Backup.Content="—";
        players=[];
        BindPlayers();
        Found.Text="Данные недоступны";
        PlayerName.Text="Профили недоступны";
    }
    static async Task CheckHealth()
    {
        var health=await Server.Query<System.Text.Json.JsonElement>("health");
        if(health.GetProperty("status").GetString()!="ok")throw new IOException("База недоступна");
    }

    async Task Refresh(bool force=false, Func<Task>? checkHealth=null)
    {
        if(!await gate.WaitAsync(force?Timeout.Infinite:0))return;
        try
        {
            var s=await Server.Query<Status>("status");
            current=s;
            running=s.status=="Running";
            bool stopped=s.status=="Stopped";
            // Keep the last completed probe visible until the next result is known.
            // Running is an SCM state, not a failed health check.
            if(!running)
            {
                healthy=false;
                Warning.Text="";
                State.Text=!s.installed?"Служба не установлена":stopped?"Сервер остановлен":"Состояние · "+s.status;
                Orb.Fill=Brushes.Gray;
                Stats.Text="127.0.0.1:18765   ·   Нет подключения";
                if(!IsVisible&&!smoke)return;
                ClearData();
            }
            else
            {
                if(!IsVisible&&!smoke)
                {
                    if(!healthy)
                    {
                        State.Text="Служба работает";
                        Orb.Fill=Brushes.Gray;
                        Stats.Text="Проверка при открытии панели";
                    }
                    return;
                }
                bool localOnly=false;
                try { await (checkHealth ?? CheckHealth)(); }
                catch(System.Net.Http.HttpRequestException)
                {
                    // overview verifies the schema revision and reads the profile table via the admin pipe.
                    localOnly=true;
                }
                catch(Exception ex)
                {
                    healthy=false;
                    State.Text="Сбой проверки сервера";
                    Stats.Text="Служба запущена   ·   /healthz недоступен";
                    Warning.Text=ex.Message;
                    Orb.Fill=Brushes.Coral;
                    ClearData();
                    await ReadLog();
                    return;
                }
                var data=await Server.Query<OverviewData>("overview");
                healthy=true;
                State.Text="Сервер работает";
                Orb.Fill=localOnly?Brushes.Goldenrod:Brushes.LimeGreen;
                Warning.Text=localOnly?"Проверка /healthz недоступна. База проверена через локальный канал службы.":"";
                Stats.Text=(localOnly?"Локальный канал   ·   ":"127.0.0.1:18765   ·   healthz 200    ")+Server.Metrics(data);
                Count.Content=data.profiles.ToString();
                Database.Content=$"{data.database_bytes/1048576.0:N2} МБ";
                Backup.Content=data.backup_utc?.ToLocalTime().ToString("dd.MM  HH:mm")??"Нет данных";
                if(Storage.IsVisible&&(force||Snapshots.ItemsSource==null||lastBackup!=data.backup_utc))
                {
                    try{await ReadCopies();}
                    catch(Exception ex){Snapshots.ItemsSource=null;SnapshotInfo.Text="";Stock.Text="Копии недоступны";BackupNotice.Text=ex.Message;}
                }
                else if(Storage.IsVisible)
                    await RefreshVault();
                lastBackup=data.backup_utc;
                if(Preferences.IsVisible)
                {
                    Paths();
                    await ReadDevices();
                    NetworkSummary.Text=$"Reborn Server {Updates.Current}   ·   "+NetworkState.Text;
                }
                if(Computers.IsVisible||People.IsVisible)await ReadDevices();
                if(People.IsVisible)
                {
                    var list=await Server.Query<Player[]>("profile-list");
                    list=list.Select(x=>x with {Presence=PresenceFor(x)??(network==null?"Нет данных":"Не привязан")}).ToArray();
                    if(force||!players.SequenceEqual(list)){players=list;BindPlayers();}
                    await RenderDetails();
                }
            }
            await ReadLog();
        }
        catch(Exception ex)
        {
            current=null;
            running=healthy=false;
            Warning.Text="Нет ответа от службы. "+ex.Message;
            State.Text="Проверка не пройдена";
            Orb.Fill=Brushes.Coral;
            Stats.Text="Нет данных";
            Toggle.IsEnabled=Restart.IsEnabled=false;
            ClearData();
        }
        finally
        {
            if(!healthy&&IsVisible)
            {
                Snapshots.ItemsSource=null;
                ClearVault();
                Stock.Text="Копии недоступны";
                SnapshotInfo.Text="Запустите службу и проверьте её состояние в разделе «Обзор».";
            }
            gate.Release();
            SyncControls();
        }
    }

    async Task ReadLog()
    {
        try
        {
            var log=await Server.Run("logs");
            entries=log.Split('\n',StringSplitOptions.RemoveEmptyEntries).Select(l=>Entry.Parse(l.TrimEnd()))
                .OrderByDescending(e=>e.At).ToArray();
        }
        catch(Exception ex){entries=[];Warning.Text="Журнал недоступен. "+ex.Message;}
        Recent.ItemsSource=entries.Take(3).ToArray();
        DisplayJournal();
    }
    async Task<bool> Command(params string[] args)
    {
        if(busy)return false;
        switching=true;
        SyncControls();
        await gate.WaitAsync();
        string? error=null;
        try
        {
            State.Text="Выполнение команды…";
            await Server.Run(args);
        }
        catch(Exception ex){error=ex.Message;}
        finally{gate.Release();}
        try
        {
            await Refresh(true);
            if(error!=null)Warning.Text="Команда не выполнена. "+error;
            return error==null;
        }
        finally{switching=false;SyncControls();}
    }
    async void Manage(object sender,RoutedEventArgs e)=>
        await ManageService(sender==Restart?"restart":running?"stop":"start");
    async void Reload(object sender,RoutedEventArgs e)=>await Refresh(true);
    async void Filter(object sender,TextChangedEventArgs e)
    {
        BindPlayers();
        await RenderDetails();
    }
    DeviceRow? DeviceFor(Player p)=>network?.devices.FirstOrDefault(d=>d.installation==p.installation_id&&d.player==p.local_id.ToString());
    DeviceRow? ComputerFor(Player p)=>network?.devices.FirstOrDefault(d=>d.installation==p.installation_id);
    string? PresenceFor(Player p)=>ComputerFor(p) is {} d ?
        ((d.activePlayer??d.player)==p.local_id.ToString()?d.Presence:"Не в сети") : null;
    bool binding;
    void BindPlayers()
    {
        var old=Players.SelectedItem as Player;
        var list=players.Where(x=>x.Matches(Search.Text.Trim())).ToArray();
        Found.Text=list.Length==0?(players.Length==0?"Профилей пока нет":"Совпадений нет"):"Найдено · "+list.Length;
        binding=true;
        Players.ItemsSource=list;
        Players.SelectedItem=list.FirstOrDefault(x=>x.id==old?.id)??list.FirstOrDefault();
        binding=false;
        _=RenderDetails(false);
    }
    async void Selection(object sender,SelectionChangedEventArgs e)
    {
        if(binding)return;
        await RenderDetails();
    }
    async void Details(object sender,RoutedEventArgs e)
    {
        section=((Button)sender).Tag.ToString()??"id";
        await RenderDetails();
    }
    string section="id", matchMode="all";
    int matchPage=1;
    static readonly SolidColorBrush ModeSelection=new(Color.FromRgb(105,68,25));
    async void FilterMode(object sender,RoutedEventArgs e)
    {
        matchMode=(string)((Button)sender).Tag;
        matchPage=1;
        Results.ItemsSource=null;
        Info.Text="";
        await RenderDetails();
    }
    async void TurnPage(object sender,RoutedEventArgs e)
    {
        matchPage+=sender==EarlierPage?-1:1;
        MatchPages.IsEnabled=false;
        Results.ItemsSource=null;
        await RenderDetails();
    }
    string? shown;
    async Task RenderDetails(bool fetch=true)
    {
        int id=++request;
        var player=Players.SelectedItem as Player;
        if(shown!=player?.id||player==null)
        {
            ClearProfileAdmin();
            shown=player?.id;
            matchMode="all";
            matchPage=1;
            Results.ItemsSource=null;
            RecordLine.Text="—";
            Info.Text="";
            PresenceLabel.Text="";
        }
        bool rows=player!=null&&section=="history";
        bool filtered=player!=null&&(rows||section=="stats");
        string mode=filtered?matchMode:"all";
        ModeBar.Visibility=filtered?Visibility.Visible:Visibility.Collapsed;
        if(!rows||Results.ItemsSource==null)MatchPages.Visibility=Visibility.Collapsed;
        foreach(Button button in ModeBar.Children)
        {
            if((string)button.Tag==mode)button.Background=ModeSelection;
            else button.ClearValue(Button.BackgroundProperty);
        }
        RecordTitle.Text=mode=="all"?"ПОДТВЕРЖДЁННЫЕ МАТЧИ":MatchPage.Title(mode).ToUpperInvariant()+"   ·   ПОДТВЕРЖДЁННЫЕ МАТЧИ";
        Results.Visibility=rows?Visibility.Visible:Visibility.Collapsed;
        bool adminView=player!=null&&section=="admin"&&!rows;
        AdminBody.Visibility=adminView?Visibility.Visible:Visibility.Collapsed;
        Info.Visibility=rows||adminView?Visibility.Collapsed:Visibility.Visible;
        PlayerName.Text=player?.Display??"Нет выбранного игрока";
        RecoveryTab.IsEnabled=player!=null;
        if(player==null)return;
        var device=ComputerFor(player);
        PresenceLabel.Text=(player.label==null?"":"Игровой ник · "+player.nickname+"    ")+
            (device==null?player.Presence:PresenceFor(player)+"  ·  "+device.name);
        var identity=$"Постоянный ID\n{player.id}\n\nУстановка\n{player.installation_id}\n\nЛокальный ID\n{player.local_id}";
        if(!rows&&Info.Text.Length==0)Info.Text=identity;
        if(!fetch)return;
        try
        {
            var history=await Server.Query<MatchPage>("history",player.id,mode,
                (rows?matchPage:1).ToString(System.Globalization.CultureInfo.InvariantCulture));
            if(id!=request)return;
            RecordLine.Text=history.totals[mode].Summary;
            if(adminView)
            {
                await ReadProfileAdmin(player,id);
                return;
            }
            if(!rows)
            {
                string detail;
                if(section=="stats")
                    detail=history.Describe(mode);
                else
                {
                    var view=await Server.Query<SnapshotView>("profile-view",player.id);
                    if(id!=request)return;
                    detail=view.Describe(section,identity,device?.profiles==true);
                }
                if(Info.Text!=detail){Info.Text=detail;Info.ScrollToHome();}
                return;
            }
            matchPage=history.page;
            MatchPages.IsEnabled=true;
            MatchPages.Visibility=history.pages>1?Visibility.Visible:Visibility.Collapsed;
            EarlierPage.IsEnabled=history.page>1;
            LaterPage.IsEnabled=history.page<history.pages;
            PageNumber.Text=$"{history.page} из {history.pages}";
            // Polling should not jump back to the top while reading a match.
            if(Results.ItemsSource is not Match[] old ||
                !old.Select(m=>(m.match_id,m.status,m.Pair,m.Awards)).SequenceEqual(
                    history.items.Select(m=>(m.match_id,m.status,m.Pair,m.Awards))))
            {
                Results.ItemsSource=history.items;
                if(history.items.Length>0)Results.ScrollIntoView(history.items[0]);
            }
            if(history.items.Length==0)
            {
                Results.Visibility=Visibility.Collapsed;
                Info.Visibility=Visibility.Visible;
                Info.Text=mode=="all"?"Сыгранных матчей пока нет.":$"В режиме {MatchPage.Title(mode)} пока нет матчей.";
            }
        }
        catch(Exception ex)
        {
            if(id!=request)return;
            ClearProfileAdmin();
            AdminBody.Visibility=Visibility.Collapsed;
            RecordLine.Text="Данные недоступны";
            MatchPages.Visibility=Visibility.Collapsed;
            Results.ItemsSource=null;
            Results.Visibility=Visibility.Collapsed;Info.Visibility=Visibility.Visible;Info.Text=ex.Message;
        }
    }
    void Folder(object sender,RoutedEventArgs e)
    {
        var layout=Server.Layout;
        var tag=(sender as Button)?.Tag as string;
        var path=sender==Copies||tag=="backups"?layout.Backups:
            sender==Database||sender==Files||tag=="data"?layout.Data:
            sender==LogsFolder||tag=="logs"?layout.Logs:tag=="restored"?layout.Restored:layout.Root;
        try
        {
            if(!Directory.Exists(path))throw new IOException("Папка пока не создана.");
            Process.Start(new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"))
                {UseShellExecute=false,ArgumentList={path}});
        }
        catch(Exception ex){Warning.Text=path+" · "+ex.Message;}
    }
    void Explain(object sender,RoutedEventArgs e)=>MessageBox.Show(this,
        "Матчи AI vs AI ещё не подключены к службе. Очередь и сезоны не запущены.","Боты отключены");
}
