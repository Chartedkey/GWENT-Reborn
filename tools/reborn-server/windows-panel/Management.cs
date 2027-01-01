using System.IO;
using System.Windows;
using System.Windows.Controls;

namespace Reborn.Panel;

internal record Inventory(int daily,int manual,Snapshot[] items,string time,string path,bool credentials,string state,long? free,DateTimeOffset? checkedAt);
internal record Snapshot(string name,bool manual,bool valid,bool restored,DateTimeOffset? created,long? size,string? sha256,bool pinned=false,bool sent=false)
{
    public string Stamp=>created?.ToLocalTime().ToString("dd.MM.yyyy  HH:mm:ss")??"—";
    public string Kind=>(pinned?"◆ ":"")+(manual?"Ручная":"Ежедневная");
    public string State=>!valid?"Ошибка проверки":restored?"Восстановлена":"Проверена";
    public string Color=>valid?"#A5DA93":"#F4A990";
    public string Size=>size==null?"—":$"{size/1024.0:N0} КБ";
}

public partial class MainWindow
{
    Status? current;
    bool maintenance,healthy;
    bool busy=>switching||maintenance||installing;
    DateTimeOffset? lastBackup;
    Entry[] entries=[];

    void Page(Button button)
    {
        Button[] buttons=[Home,Profiles,ComputersNav,BotsNav,BackupNav,LogNav,SettingsNav];
        FrameworkElement[] sections=[Overview,People,Computers,BotPage,Storage,Journal,Preferences];
        for(int i=0;i<buttons.Length;i++)
        {
            var selected=buttons[i]==button;
            buttons[i].Style=(Style)Resources[selected?"Selected":"Side"];
            sections[i].Visibility=selected?Visibility.Visible:Visibility.Collapsed;
        }
        Subtitle.Text=button==Home?"Панель управления":button==Profiles?"Профили игроков":button.Content.ToString();
        Scroll.ScrollToTop();
    }

    async void Navigate(object sender,RoutedEventArgs e)
    {
        Page(sender==BotShortcut?BotsNav:sender==Count?Profiles:sender==LogButton?LogNav:sender==Backup?BackupNav:(Button)sender);
        bool reload=BotPage.IsVisible && roster!=null;
        await Refresh(true);
        if(reload)await ReadBots();
    }

    void SyncControls()
    {
        BotControls();
        bool stopped=current?.status=="Stopped", automatic=current?.startup=="Automatic";
        Toggle.Content=stopped?"Запустить":"Остановить";
        Toggle.IsEnabled=!busy&&(running||stopped);
        StopAll.IsEnabled=Restart.IsEnabled=!busy&&running;
        Update.IsEnabled=!busy&&!updating;
        ChangeStartup.IsEnabled=!busy&&current?.startup is "Automatic" or "Manual";
        ChangeStartup.Content=automatic?"Отключить автозапуск":"Включить автозапуск";
        StartupText.Text=current?.startup switch
        {
            "Automatic"=>"Автозапуск службы включён",
            "Manual"=>"Служба запускается вручную",
            "Disabled"=>"Служба отключена в Windows",
            _=>"Тип запуска недоступен"
        };
        SyncDevices();
        CheckCopies.IsEnabled=MakeBackup.IsEnabled=!busy&&healthy;
        RestoreCopy.IsEnabled=!busy&&healthy&&Snapshots.SelectedItem is Snapshot{valid:true,restored:false};
        PinCopy.IsEnabled=ApplySnapshot.IsEnabled=!busy&&healthy&&Snapshots.SelectedItem is Snapshot{valid:true};
        PolicyGroup.IsEnabled=!busy&&healthy;
        if(tray!=null)
        {
            tray.Text="Reborn Server · "+State.Text;
            trayStart!.Enabled=!busy&&stopped;
            trayRestart!.Enabled=trayStop!.Enabled=trayStopExit!.Enabled=!busy&&running;
        }
    }

    async void StartupClick(object sender,RoutedEventArgs e)
    {
        if(busy||current==null)return;
        bool enable=current.startup!="Automatic";
        if(MessageBox.Show(this,enable?"Автоматически запускать службу при загрузке Windows?":
            "Отключить запуск службы при загрузке Windows? После перезагрузки сервер понадобится запустить вручную.",
            "Reborn Server",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)
            await Command("startup",enable?"auto":"manual");
    }

    void Paths()
    {
        var l=Server.Layout;
        PathDetails.Text=$"Сервер     {l.Root}\nБаза           {l.Data}\nЖурналы   {l.Logs}\nКопии        {l.Backups}\nОбновления    {l.Updates}";
        try{PathDetails.Text+=$"\nСвободно на диске базы   {new DriveInfo(Path.GetPathRoot(l.Data)!).AvailableFreeSpace/1073741824.0:N1} ГБ";}
        catch(IOException){PathDetails.Text+="\nСвободное место неизвестно";}
    }

    void FilterJournal(object sender,RoutedEventArgs e)=>DisplayJournal();
    void DisplayJournal()
    {
        var term=LogQuery.Text.Trim();
        var rows=entries.Where(x=>(OnlyIssues.IsChecked!=true||x.Issue)&&
            (x.Original.Contains(term,StringComparison.OrdinalIgnoreCase)||x.Text.Contains(term,StringComparison.OrdinalIgnoreCase)))
            .Select(x=>x.Original).ToArray();
        LogCount.Text=$"Строк · {rows.Length} из {entries.Length}";
        string next=rows.Length>0?string.Join("\n",rows):entries.Length==0?"Нет доступных записей.":"По заданным условиям ничего не найдено.";
        if(LogText.Text!=next)LogText.Text=next;
    }

    async Task ReadCopies(string? select=null)
    {
        select??=(Snapshots.SelectedItem as Snapshot)?.name;
        var stock=await Server.Query<Inventory>("backup-list");
        BindVault(stock);
        Retention.Text=$"Ежедневно в {stock.time} · Лимиты {stock.daily} ежедневных и {stock.manual} ручных. ◆ Защищена. Проверяются SHA-256 и целостность SQLite. Время указано по местным часам.";
        Stock.Text=stock.items.Length==0?"Копий пока нет":$"Локальные копии · {stock.items.Length}";
        Snapshots.ItemsSource=stock.items;
        Snapshots.SelectedItem=stock.items.FirstOrDefault(x=>x.name==select)??stock.items.FirstOrDefault();
        if(Snapshots.SelectedItem==null)SnapshotInfo.Text="Создайте копию или дождитесь ежедневного резервирования.";
        else Snapshots.ScrollIntoView(Snapshots.SelectedItem);
    }

    void SnapshotSelected(object sender,SelectionChangedEventArgs e)
    {
        PinCopy.Content=Snapshots.SelectedItem is Snapshot{pinned:true}?"Снять защиту":"Защитить";
        if(Snapshots.SelectedItem is Snapshot s)
            SnapshotInfo.Text=s.name+(s.sent?"  ·  Отправлена":"")+"\n"+(s.valid?"SHA-256  "+s.sha256:"Копия повреждена или недоступна. Восстановление заблокировано.");
        SyncControls();
    }

    async Task Maintain(string action,Snapshot? selected=null)
    {
        if(busy||!healthy)return;
        maintenance=true;
        SyncControls();
        BackupNotice.Text="Подождите, идёт проверка…";
        await gate.WaitAsync();
        try
        {
            string? select=null;
            string done="Проверка завершена.";
            if(action=="backup")
            {
                var saved=await Server.Query<System.Text.Json.JsonElement>("backup");
                select=saved.GetProperty("name").GetString();
                done="Копия создана и проверена.";
            }
            else if(action=="restore"&&selected is {valid:true,restored:false})
            {
                var result=await Server.Query<System.Text.Json.JsonElement>("restore",selected.name);
                done="Восстановлена отдельная база. "+result.GetProperty("database").GetString();
            }
            await ReadCopies(select);
            BackupNotice.Text=done;
        }
        catch(Exception ex){BackupNotice.Text="Ошибка операции. "+ex.Message;}
        finally{maintenance=false;gate.Release();SyncControls();}
        await Refresh();
    }

    async void BackupAction(object sender,RoutedEventArgs e)
    {
        if(sender!=RestoreCopy){await Maintain(sender==MakeBackup?"backup":"backup-list");return;}
        if(Snapshots.SelectedItem is Snapshot snapshot&&MessageBox.Show(this,
            "Восстановить копию за "+snapshot.Stamp+" в отдельную папку Restored? Рабочая база не изменится.",
            "Тестовое восстановление",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)
            await Maintain("restore",snapshot);
    }
}
