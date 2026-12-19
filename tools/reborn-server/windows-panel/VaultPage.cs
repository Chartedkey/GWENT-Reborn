using Microsoft.Win32;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Windows;

namespace Reborn.Panel;

internal record Destination(string state,long? free,DateTimeOffset? checkedAt);

public partial class MainWindow
{
    Inventory? inventory;
    bool forget;

    [DllImport("mpr.dll",CharSet=CharSet.Unicode)]
    static extern int WNetGetConnection(string local,StringBuilder remote,ref int length);

    // Elevated WPF sessions don't necessarily inherit Explorer's drive mappings.
    internal static string ResolveFolder(string path)
    {
        if(path.Length==0)return "";
        if(!Path.IsPathFullyQualified(path)||path.StartsWith(@"\\?\")||path.StartsWith(@"\\.\"))
            throw new IOException("Укажите полный путь к папке.");
        path=Path.GetFullPath(path);
        if(path.StartsWith(@"\\"))return path;
        string drive=path[..2];
        int length=2048;
        var remote=new StringBuilder(length);
        if(WNetGetConnection(drive,remote,ref length)==0)
            return Path.Combine(remote.ToString(),path[3..]);
        if(new DriveInfo(drive).DriveType is DriveType.Fixed or DriveType.Removable)return path;
        using var key=Registry.CurrentUser.OpenSubKey(@"Network\"+drive[0]);
        if(key?.GetValue("RemotePath") is string saved&&saved.StartsWith(@"\\"))
            return Path.Combine(saved,path[3..]);
        throw new IOException(@"Буква сетевого диска недоступна. Введите путь вида \\NAS\Backups\Reborn.");
    }

    static string LinkLabel(string state)=>state switch {
        "ready"=>"Доступна", "waiting"=>"Проверка…", "off"=>"Отключена",
        "offline"=>"Нет связи", "denied"=>"Нет доступа", "conflict"=>"Конфликт копий",
        "invalid"=>"Ошибка настроек", _=>"Нет данных"
    };

    void LinkStatus(Destination info)
    {
        VaultLink.Text=LinkLabel(info.state);
        VaultSpace.Text=info.free is long space?$"{space/1073741824.0:N1} ГБ":"—";
        string hint=info.state switch {
            "off"=>"Копии остаются на сервере. Для защиты от потери диска выберите дополнительную папку.",
            "ready"=>"Папка доступна для записи. Внешние копии не удаляются автоматически.",
            "denied"=>"Проверьте права службы или данные пользователя NAS. Локальные копии сохранены.",
            "offline"=>"Проверьте подключение, место и папку. Повторная попытка через минуту.",
            "conflict"=>"Обнаружены повреждённые или разные копии. Проверьте снимки, перезапись заблокирована.",
            "invalid"=>"Проверьте файл backup-policy.json в папке данных и параметры накопителя.",
            _=>"Служба проверяет запись в папку. Локальные копии доступны независимо от сети."
        };
        LinkDetail.Text=(info.checkedAt is {} at?$"Проверено {at.LocalDateTime:g}   ·   ":"")+hint;
    }

    void ClearVault()
    {
        inventory=null;
        VaultLink.Text=VaultSpace.Text=VaultCount.Text=VaultLast.Text="—";
        LinkDetail.Text=NetworkSummary.Text="Нет данных от службы";
        ShareSecret.Clear();
    }

    async Task RefreshVault()
    {
        try{LinkStatus(await Server.Query<Destination>("backup-status"));}
        catch{LinkDetail.Text="Нет свежих данных о внешней папке.";VaultLink.Text=VaultSpace.Text="—";}
    }

    void BindVault(Inventory stock)
    {
        bool preserve=inventory!=null&&PolicyGroup.IsExpanded;
        inventory=stock;
        VaultLast.Text=stock.items.FirstOrDefault(x=>x.valid)?.created?.LocalDateTime.ToString("dd.MM  HH:mm")??"—";
        VaultCount.Text=$"{stock.items.Length}  ·  {stock.items.Sum(x=>x.size??0)/1048576.0:N1} МБ";
        LinkStatus(new(stock.state,stock.free,stock.checkedAt));
        if(!preserve)FillPolicy();
    }

    void FillPolicy()
    {
        if(inventory is not {} p)return;
        KeepDaily.Text=p.daily.ToString();
        KeepManual.Text=p.manual.ToString();
        DailyTime.Text=p.time;
        ExternalFolder.Text=p.path;
        ShareUser.Clear();
        ShareSecret.Clear();
        forget=false;
        CredentialHint.Text=p.credentials?
            "Доступ сохранён для этой папки. Для замены заполните оба поля. Отключение удалит сохранённый доступ.":
            "Для сетевой папки при необходимости укажите отдельную учётную запись с доступом только к резервным копиям.";
    }

    void ResetPolicy(object sender,RoutedEventArgs e)=>FillPolicy();

    void BrowseDestination(object sender,RoutedEventArgs e)
    {
        var dialog=new OpenFolderDialog{Title="Закрытая папка резервных копий"};
        if(dialog.ShowDialog(this)==true)ExternalFolder.Text=dialog.FolderName;
    }

    async void ForgetDestination(object sender,RoutedEventArgs e)
    {
        if(MessageBox.Show(this,"Прекратить отправку и удалить сохранённые данные доступа? Внешние копии останутся в папке. Для местных копий снова действуют лимиты.",
            "Отключить папку",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        FillPolicy();
        ExternalFolder.Clear();
        forget=true;
        await Configure();
    }

    async void SavePolicy(object sender,RoutedEventArgs e)=>await Configure();

    async Task Configure()
    {
        if(inventory is not {} old||busy||!healthy)return;
        if(!int.TryParse(KeepDaily.Text,out int daily)||daily is <1 or >90||
           !int.TryParse(KeepManual.Text,out int manual)||manual is <1 or >90||
           !TimeOnly.TryParseExact(DailyTime.Text,"HH:mm",System.Globalization.CultureInfo.InvariantCulture,
             System.Globalization.DateTimeStyles.None,out _))
        {BackupNotice.Text="Введите время ЧЧ:ММ и лимиты от 1 до 90.";return;}
        string folder=ExternalFolder.Text.Trim(), user=ShareUser.Text.Trim();
        if((user.Length==0)!=(ShareSecret.Password.Length==0))
        {BackupNotice.Text="Введите и имя, и пароль либо очистите оба поля.";return;}
        await VaultOperation(async ()=>{
            var path=await Task.Run(()=>ResolveFolder(folder));
            if(user.Length>0&&!path.StartsWith(@"\\"))
                throw new IOException("Учётная запись нужна только для сетевой папки.");
            if(!forget&&(path!=old.path||daily<old.daily||manual<old.manual||user.Length>0))
            {
                string location=path==""?"Только локальные копии":"Отправлять все сохранённые снимки базы в закрытую папку\n"+path;
                if(MessageBox.Show(this,location+"\n\nСнимки содержат данные всех игроков. При уменьшении лимита старые незащищённые копии могут быть удалены. Сохранить настройки?",
                    "Резервирование",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)
                    return "Изменения отменены.";
            }
            string input=JsonSerializer.Serialize(new{daily,manual,time=DailyTime.Text,path,user,password=ShareSecret.Password,clear=forget});
            ShareSecret.Clear();
            await Server.Execute(input,"backup-config");
            PolicyGroup.IsExpanded=false;
            return path==""?"Сохранено. Используется локальное хранение.":"Настройки сохранены. Служба проверит папку в фоне.";
        });
    }

    async Task VaultOperation(Func<Task<string>> operation)
    {
        if(busy||!healthy)return;
        maintenance=true;
        SyncControls();
        await gate.WaitAsync();
        try
        {
            BackupNotice.Text="Выполняется операция…";
            string result=await operation();
            await ReadCopies();
            BackupNotice.Text=result;
        }
        catch(Exception ex){BackupNotice.Text="Операция не завершена. "+ex.Message;}
        finally{maintenance=false;gate.Release();SyncControls();}
        await Refresh();
    }

    async void ProtectSnapshot(object sender,RoutedEventArgs e)
    {
        if(Snapshots.SelectedItem is not Snapshot{valid:true} item)return;
        await VaultOperation(async ()=>{
            await Server.Run("backup-pin",item.name,item.sha256!,(!item.pinned).ToString());
            return item.pinned?"Защита снята.":"Копия защищена от автоматического удаления.";
        });
    }

    async void ReplaceAll(object sender,RoutedEventArgs e)
    {
        if(Snapshots.SelectedItem is not Snapshot{valid:true} item||busy)return;
        if(!item.restored)
        {
            MessageBox.Show(this,"Сначала нажмите «Восстановить отдельно» и проверьте снимок в папке Restored.",
                "Проверка снимка",MessageBoxButton.OK,MessageBoxImage.Information);
            return;
        }
        if(MessageBox.Show(this,$"Заменить базу ВСЕХ игроков снимком за {item.Stamp}?\n\nБолее поздние изменения и матчи останутся только в защищённой страховочной копии. Привязки и настройки не изменятся. Перед повторным подключением сверьте профили.\n\nСлужба будет остановлена и запущена снова.",
            "Восстановление всей базы",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        await VaultOperation(async ()=>{
            var reply=await Server.Query<JsonElement>("restore-all",item.name,item.sha256!,"--confirm");
            await Server.Run("probe");
            return "База восстановлена. Перед включением сети сверьте профили. Для отмены выберите защищённую копию "+reply.GetProperty("name").GetString();
        });
        MessageBox.Show(this,BackupNotice.Text,"Восстановление базы");
    }
}
