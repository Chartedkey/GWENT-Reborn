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
    [STAThread]
    public static int Main()
    {
        var app = new Application();
        return app.Run(new MainWindow());
    }

    readonly DispatcherTimer timer=new(){Interval=TimeSpan.FromSeconds(10)};
    readonly SemaphoreSlim gate=new(1);
    Player[] players=[];
    bool onProfiles, running, switching, showingHistory;
    int request;
    string log="";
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
        timer.Tick+=async (_,_)=>await Refresh();
        Loaded+=async (_,_)=>{
            await Refresh();
            if(smoke){await Smoke();return;}
            timer.Start();
            await CheckUpdates(false);
        };
        Closed+=(_,_)=>timer.Stop();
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
    async Task Refresh(bool force=false)
    {
        if(!await gate.WaitAsync(force?Timeout.Infinite:0))return;
        try
        {
            Warning.Text="";
            var s=await Server.Query<Status>("status");
            running=s.status=="Running";
            bool stopped=s.status=="Stopped";
            Toggle.Content=stopped?"Запустить":"Остановить";
            Toggle.IsEnabled=!switching&&(running||stopped);
            Restart.IsEnabled=!switching&&running;
            State.Text=!s.installed?"Служба не установлена":stopped?"Сервер остановлен":running?"Служба работает":"Состояние · "+s.status;
            Orb.Fill=Brushes.Gray;
            Stats.Text="127.0.0.1:18765   ·   Нет подключения";
            if(!running)ClearData();
            else
            {
                try
                {
                    var health=await Server.Query<System.Text.Json.JsonElement>("health");
                    if(health.GetProperty("status").GetString()!="ok")throw new IOException("База недоступна");
                }
                catch(Exception ex)
                {
                    State.Text="Сбой проверки базы";
                    Stats.Text="Служба запущена   ·   /healthz недоступен";
                    Warning.Text=ex.Message;
                    Orb.Fill=Brushes.Coral;
                    ClearData();
                    await ReadLog();
                    return;
                }
                var data=await Server.Query<OverviewData>("overview");
                State.Text="Сервер работает";
                Orb.Fill=Brushes.LimeGreen;
                Stats.Text="127.0.0.1:18765   ·   healthz 200    "+Server.Metrics(data);
                Count.Content=data.profiles.ToString();
                Database.Content=$"{data.database_bytes/1048576.0:N2} МБ";
                Backup.Content=data.backup_utc?.ToLocalTime().ToString("dd.MM  HH:mm")??"Нет данных";
                if(onProfiles)
                {
                    var list=await Server.Query<Player[]>("profile-list");
                    if(force||!players.SequenceEqual(list)){players=list;BindPlayers();}
                    else if(showingHistory)await RenderDetails();
                }
            }
            await ReadLog();
        }
        catch(Exception ex)
        {
            Warning.Text="Нет ответа от службы. "+ex.Message;
            State.Text="Проверка не пройдена";
            Orb.Fill=Brushes.Coral;
            Stats.Text="Нет данных";
            Toggle.IsEnabled=Restart.IsEnabled=false;
            ClearData();
        }
        finally{gate.Release();}
    }

    async Task ReadLog()
    {
        try
        {
            log=await Server.Run("logs");
            Recent.ItemsSource=log.Split('\n',StringSplitOptions.RemoveEmptyEntries).Select(l=>Entry.Parse(l.TrimEnd()))
                .OrderByDescending(e=>e.At).Take(3).ToArray();
        }
        catch(Exception ex){Recent.ItemsSource=null;log="Журнал недоступен. "+ex.Message;}
    }
    async Task Command(string cmd)
    {
        switching=true;
        Toggle.IsEnabled=Restart.IsEnabled=Update.IsEnabled=false;
        await gate.WaitAsync();
        string? error=null;
        try
        {
            State.Text="Выполнение команды…";
            await Server.Run(cmd);
        }
        catch(Exception ex){error=ex.Message;}
        finally{gate.Release();switching=false;Update.IsEnabled=true;}
        await Refresh(true);
        if(error!=null)Warning.Text="Команда не выполнена. "+error;
    }
    async void Manage(object sender,RoutedEventArgs e)
    {
        if(switching||updating&&candidate!=null)return;
        string cmd=sender==Restart?"restart":running?"stop":"start";
        if(cmd!="start"&&MessageBox.Show(this,(cmd=="restart"?"Перезапустить":"Остановить")+" службу? Доступ к профилям временно прервётся.",
            "Reborn Server",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        await Command(cmd);
    }
    void Page(bool profiles)
    {
        onProfiles=profiles;
        Home.Style=(Style)Resources[profiles?"Side":"Selected"];
        Profiles.Style=(Style)Resources[profiles?"Selected":"Side"];
        Subtitle.Text=profiles?"Профили игроков":"Панель управления";
        People.Visibility=profiles?Visibility.Visible:Visibility.Collapsed;
        Overview.Visibility=profiles?Visibility.Collapsed:Visibility.Visible;
        Scroll.ScrollToTop();
    }
    async void Navigate(object sender,RoutedEventArgs e){Page(sender!=Home);await Refresh(true);}
    async void Reload(object sender,RoutedEventArgs e)=>await Refresh(true);
    void Filter(object sender,TextChangedEventArgs e)=>BindPlayers();
    void BindPlayers()
    {
        var old=Players.SelectedItem as Player;
        var list=players.Where(x=>x.Matches(Search.Text.Trim())).ToArray();
        Found.Text=list.Length==0?(players.Length==0?"Профилей пока нет":"Совпадений нет"):"Найдено · "+list.Length;
        Players.ItemsSource=list;
        Players.SelectedItem=list.FirstOrDefault(x=>x.id==old?.id)??list.FirstOrDefault();
        if(list.Length==0){PlayerName.Text="Нет выбранного игрока";Info.Text="";}
    }
    async void Selection(object sender,SelectionChangedEventArgs e)
    {
        showingHistory=false;
        await RenderDetails();
    }
    async void Details(object sender,RoutedEventArgs e)
    {
        showingHistory=((Button)sender).Tag.ToString()=="history";
        await RenderDetails();
    }
    async Task RenderDetails()
    {
        int id=++request;
        if(Players.SelectedItem is not Player player){Info.Text="";return;}
        PlayerName.Text=player.nickname;
        if(!showingHistory)
        {
            Info.Text=$"Постоянный ID\n{player.id}\n\nУстановка\n{player.installation_id}\n\nЛокальный ID\n{player.local_id}";
            return;
        }
        Info.Text="Загрузка истории…";
        try
        {
            var history=await Server.Query<Match[]>("history",player.id);
            if(id!=request)return;
            Info.Text=history.Length==0?"Сыгранных матчей пока нет.":string.Join("\n\n",history.Select(m=>$"{m.Label}\n{m.match_id}"));
        }
        catch(Exception ex){if(id==request)Info.Text="История недоступна. "+ex.Message;}
    }
    void Folder(object sender,RoutedEventArgs e)
    {
        var layout=Server.Layout;
        var path=sender==Backup||sender==Copies?layout.Backups:
            sender==Database||sender==Files?layout.Data:sender==LogsFolder?layout.Logs:layout.Root;
        try
        {
            if(!Directory.Exists(path))throw new IOException("Папка пока не создана.");
            Process.Start(new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"))
                {UseShellExecute=false,ArgumentList={path}});
        }
        catch(Exception ex){Warning.Text=path+" · "+ex.Message;}
    }
    void ShowLog(object sender,RoutedEventArgs e)
    {
        new Window{Title="Reborn Server · Последние записи журналов",Width=Math.Min(980,Width),Height=490,Owner=this,
            WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=Background,
            Content=new TextBox{Text=log,Style=(Style)Resources[typeof(TextBox)],Margin=new Thickness(12),
                IsReadOnly=true,TextWrapping=TextWrapping.Wrap,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}}.ShowDialog();
    }
    void Explain(object sender,RoutedEventArgs e)=>MessageBox.Show(this,
        "Матчи AI vs AI ещё не подключены к службе. Очередь и сезоны не запущены.","Боты отключены");
}
