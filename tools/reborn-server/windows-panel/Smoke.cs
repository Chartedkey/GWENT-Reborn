using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Reborn.Panel;

public partial class MainWindow
{
    // Only on an isolated CI machine with a Synthetic installation.
    async Task Smoke()
    {
        var output=Path.Combine(Environment.GetEnvironmentVariable("RUNNER_TEMP")!,"panel-proof");
        try
        {
            if(!File.Exists(Path.Combine(output,"synthetic-only")))throw new IOException("Test fixture required");
            if(Environment.GetEnvironmentVariable("REBORN_TEST_UNC") is {} unc)
                Check(ResolveFolder(@"Z:\Backups\Reborn")==unc+@"\Backups\Reborn","mapped drive resolution");
            await UpdateChecks.Run();
            var visual=(FrameworkElement)Content;
            void Capture(string name)
            {
                UpdateLayout();
                if(name!="compact")Check(visual.ActualWidth==1640&&Cards.Columns==4&&BotsNav.IsEnabled&&BotShortcut.IsEnabled,"wide layout");
                var image=new RenderTargetBitmap((int)visual.ActualWidth,(int)visual.ActualHeight,96,96,PixelFormats.Pbgra32);
                image.Render(visual);
                var png=new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(image));
                using var file=File.Create(Path.Combine(output,name+".png"));
                png.Save(file);
            }
            void Check(bool condition,string step)
            {
                if(!condition)throw new IOException(step+" · "+Warning.Text);
            }
            Check(running&&Count.Content.ToString()=="2"&&Stats.Text.Contains("200"),"overview");
            // Observe the UI while the health check is still pending, not only after Refresh.
            async Task CheckPending()
            {
                var before=(State.Text,Stats.Text,Orb.Fill,Warning.Text,healthy);
                bool stable=false;
                await Refresh(checkHealth:async ()=>
                {
                    await Task.Yield();
                    stable=before==(State.Text,Stats.Text,Orb.Fill,Warning.Text,healthy);
                    await CheckHealth();
                });
                Check(stable&&healthy&&Stats.Text.Contains("healthz 200")&&Orb.Fill==Brushes.LimeGreen,
                    "status flickered while awaiting health");
            }
            await CheckPending();
            Width=1024;
            Height=740;
            await Dispatcher.InvokeAsync(()=>{},System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            Capture("compact");
            // SCM runners expose a small virtual monitor. Give the real visual tree
            // its desktop layout dimensions independently of the host window clamp.
            Content=null;
            visual.Width=1640;
            visual.Height=1000;
            Content=new System.Windows.Controls.Viewbox{Child=visual};
            await Refresh(true);
            await Dispatcher.InvokeAsync(()=>{},System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            Capture("overview");
            Page(BotsNav);
            await ReadBots();
            Check(BotList.Items.Count==26&&BotPage.IsVisible,"Casual roster: "+BotNotice.Text);
            BotSearch.Text="Стратег";
            Check(BotList.Items.Count==1&&BotDecks.Children.Count==14,"strategist pool");
            BotSearch.Text="";
            BotLevel.SelectedItem="Impossible";
            Check(BotList.Items.Count==5,"level filter");
            BotLevel.SelectedIndex=0;
            BotFaction.SelectedItem="Особые";
            Check(BotList.Items.Count==2,"special roles");
            BotFaction.SelectedIndex=0;
            BotList.SelectedIndex=5;
            await Dispatcher.InvokeAsync(()=>{},System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            Capture("bots");
            BotName.Text="Сова-1";
            BotLook.SelectedIndex=4;
            BotTier.SelectedItem="Hard";
            BotEnabled.IsChecked=false;
            MarkDecks(this,new RoutedEventArgs());
            await SaveRival();
            Check(BotNotice.Text.Contains("хотя бы"),"empty deck pool");
            ((System.Windows.Controls.CheckBox)BotDecks.Children[0]).IsChecked=true;
            EditBot(this,new RoutedEventArgs());
            await SaveRival();
            await ReadBots();
            Check(selectedBot is {name:"Сова-1",enabled:false,tier:"Hard",style:4,decks.Length:1},"save bot: "+BotNotice.Text);
            await ReadBots(new {roster!.token,undo=true});
            Check(selectedBot is {name:"Стратег",enabled:true,style:0,decks.Length:14},"undo bot");
            BotSearch.Text="несуществующий";
            Check(BotList.Items.Count==0&&!BotEditor.IsVisible,"empty roster filter");
            BotSearch.Text="";
            Page(Profiles);
            await Refresh(true);
            Search.Text="тест";
            Check(Players.Items.Count==1&&Info.Text.Contains(long.MaxValue.ToString()),"search");
            Search.Text="";
            Check(Players.Items.Count==2,"list");
            Players.SelectedItem=players.Single(x=>x.nickname=="Test Mac");
            await RenderDetails();
            Check(RecordLine.Text.Contains("Матчей 2"),"Casual and Friend, archive excluded");
            Check(Info.Text.Contains("Прогрессия W4"),"linked profile");
            section="stats";
            await RenderDetails();
            Check(Info.Text.Contains("Матчей 2")&&Info.Text.Contains("Доля побед 50")&&Info.Text.Contains("Матчей с данными W4   1")&&
                Info.Text.Contains("Casual")&&Info.Text.Contains("Friend Match"),"stats tab");
            Capture("statistics");
            section="id";
            await RenderDetails();
            Capture("profiles");
            section="history";
            await RenderDetails();
            Check(Results.Items.OfType<Match>().Any(m=>m.Confirmed&&m.Pair.Contains("2 : 1")
                &&m.Detail.Contains("Нильфгаард")&&m.Stamp.Contains("00:06:04")),"history");
            Capture("history");
            matchMode="casual";
            await RenderDetails();
            Check(Results.Items.Count==1&&Results.Items[0] is Match m&&m.Won&&m.Awards.Contains("+125 XP")
                &&m.Awards.Contains("Короны +2")&&m.Pair.Contains("Бот")&&RecordLine.Text.Contains("Матчей 1"),"Casual");
            matchMode="friend";
            await RenderDetails();
            Check(Results.Items.Count==2&&RecordLine.Text.Contains("Поражений 1"),"Friend filter");
            Search.Text="тест";
            section="admin";
            await RenderDetails();
            Check(AdminBody.IsVisible&&SaveCopy.IsEnabled&&Versions.Items.Count==1,"profile archive");
            Versions.SelectedIndex=0;
            Check(RestoreVersion.IsEnabled&&CurrentVersion.Text.Contains("200"),"restore selection");
            Capture("recovery");
            Search.Text="";
            Players.SelectedItem=players.Single(x=>x.nickname=="Test Mac");
            await RenderDetails();
            Check(!RestoreVersion.IsEnabled&&Versions.Items.Count==0&&!SaveCopy.IsEnabled,"archive isolation");
            section="id";
            Check(tray?.Visible==true&&trayStop?.Enabled==true&&trayStart?.Enabled==false,"tray installed");
            Close();
            Check(!IsVisible&&tray?.Visible==true,"close to tray");
            using(var second=System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(
                Environment.ProcessPath!){UseShellExecute=false})!)
            {
                await second.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(15));
                for(int n=0;n<50&&!IsVisible;n++)await Task.Delay(100);
                Check(second.ExitCode==0&&IsVisible,"reopen running instance");
            }
            Check((await Server.Query<Status>("status")).status=="Running","closing did not stop service");
            Page(ComputersNav);
            await Refresh(true);
            Check(network is {enabled:false,devices.Length:0}&&!MakeCard.IsEnabled,"devices disabled");
            await Command("devices","enable","127.0.0.1");
            Check(network is {active:true}&&MakeCard.IsEnabled,"device listener");
            await Refresh(true,()=>Task.FromException(new System.Net.Http.HttpRequestException()));
            Check(healthy&&MakeCard.IsEnabled&&Count.Content.ToString()=="2"&&
                Warning.Text.Contains("healthz")&&!Stats.Text.Contains("healthz 200")&&Orb.Fill==Brushes.Goldenrod,"transport fallback");
            await Refresh(true,()=>Task.FromException(new IOException("HTTP 503")));
            Check(!healthy&&!MakeCard.IsEnabled&&Orb.Fill==Brushes.Coral&&
                State.Text=="Сбой проверки сервера","explicit health failure");
            await CheckPending();
            Check(healthy&&MakeCard.IsEnabled&&Stats.Text.Contains("healthz 200"),"health recovered");
            await Command("devices","invite");
            Check(network?.card!=null&&CopyCard.IsVisible,"one-time enrollment");
            await Command("devices","cancel");
            await Command("devices","disable");
            Check(network is {enabled:false,card:null},"device access disabled");
            Capture("devices");
            Page(BackupNav);
            await Refresh(true);
            Check(Snapshots.Items.Count>=2,"inventory");
            await Maintain("backup");
            var created=Snapshots.SelectedItem as Snapshot;
            Check(created is {valid:true,manual:true,restored:false}&&RestoreCopy.IsEnabled,"new manual copy");
            await Maintain("restore",created);
            Check(File.Exists(Path.Combine(Server.Layout.Restored,created!.name,"reborn-server.sqlite3"))&&
                !RestoreCopy.IsEnabled,"separate test restore");
            Check(VaultCount.Text.Contains("МБ")&&VaultLink.Text=="Отключена","backup details");
            Capture("backups");
            PolicyGroup.IsExpanded=true;
            KeepDaily.Text="8";
            await Configure();
            Check(inventory?.daily==8,"save vault policy");
            PolicyGroup.IsExpanded=true;
            Capture("storage");
            PolicyGroup.IsExpanded=false;
            Page(LogNav);
            await Refresh(true);
            LogQuery.Text="restore";
            Check(LogText.Text.Contains("restore"),"log search");
            LogQuery.Text="";
            Capture("journal");
            Page(SettingsNav);
            await Command("startup","manual");
            Check(current?.startup=="Manual"&&running,"manual service start");
            await Command("startup","auto");
            Check(current?.startup=="Automatic"&&running,"auto service start");
            var text=await Diagnose();
            Check(text.Contains("18765")&&text.Contains("Структура базы")&&!text.Contains("Тест Windows"),"diagnostics");
            ExportReport(Path.Combine(output,"synthetic.zip"),text);
            var logs=Path.Combine(output,"log-fixture");
            Directory.CreateDirectory(logs);
            File.WriteAllText(Path.Combine(logs,"core.log.1"),"2026-12-23 21:58:19,625 WARNING Command rejected (ValueError) SECRET123\n");
            File.WriteAllText(Path.Combine(logs,"host.log"),"2026-12-23T17:06:27.6350794Z Device listener ready\nSECRET123\n");
            File.WriteAllText(Path.Combine(logs,"device.v1"),"SECRET123");
            var bundle=Path.Combine(output,"log-bundle.zip");
            WriteLogBundle(bundle,logs,text);
            using(var proof=System.IO.Compression.ZipFile.OpenRead(bundle))
            {
                var body=string.Join("\n",proof.Entries.Select(item=>{using var reader=new StreamReader(item.Open());return reader.ReadToEnd();}));
                Check(proof.Entries.Count==4&&body.Contains("Command rejected (ValueError)")&&body.Contains("Device listener ready")&&!body.Contains("SECRET123"),"private log bundle");
            }
            ProbeResult.Text=text;
            Capture("settings");
            Page(Home);
            await Command("restart");
            Check(running&&Warning.Text=="","restart");
            await Command("stop");
            Check(!running&&Toggle.IsEnabled&&Warning.Text==""&&trayStart?.Enabled==true&&trayStop?.Enabled==false,"stop");
            await Command("start");
            Check(running&&Count.Content.ToString()=="2"&&Warning.Text=="","start");
            ExitPanel();
            Check(tray==null,"tray disposed");
        }
        catch(Exception error)
        {
            File.WriteAllText(Path.Combine(output,"failure.txt"),error.ToString());
            Application.Current.Shutdown(1);
        }
    }
}
