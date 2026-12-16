using System.Text.Json;
using Reborn;

internal sealed partial class LauncherForm
{
    private record Transfer(string code,string? stamp=null,string? name=null,string? here=null,string? there=null);
    private string SyncNotice(string code) => code switch
    {
        "published" or "acknowledged" or "downloaded" or "current" => T("Профиль синхронизирован.", "Profile in sync."),
        "restored" => T("Профиль восстановлен.", "Profile restored."),
        "unconfirmed" or "offline" => T("Нет подтверждения сервера. Прогресс сохранён локально. Повторите синхронизацию позже.", "Server unavailable. Progress remains local. Sync later."),
        "disabled" => T("В разделе «Компьютеры» сервера 0.2.7 разрешите синхронизацию.", "Allow sync under Computers in Server 0.2.7."),
        "wrong-server" or "diverged" => T("Сервер или версия профиля изменились. Автозамена заблокирована.", "Server or profile revision changed. Replacement blocked."),
        "local-changed" or "conflict" => T("Версии различаются. Откройте «Синхронизация» перед следующей игрой.", "Versions differ. Open Sync before playing again."),
        "occupied" or "identity-conflict" => T("Проверьте ID выбранного профиля. Замена заблокирована.", "Check the selected player ID. Replacement blocked."),
        "restore-required" => T("Откройте «Синхронизация» для восстановления.", "Open Sync to restore."),
        "consent-required" => T("Профиль хранится локально. Для переноса откройте «Синхронизация».", "Profile stored locally. Select Sync to transfer."),
        "unlinked" => T("Сначала подключитесь к Reborn Server.", "Connect to Reborn Server first."),
        _ => T("Профиль не синхронизирован. Проверьте подключение, профиль и завершите открытие бочек.", "Profile not synced. Check connection, profile and finish opening kegs.")
    };

    private async void SyncProfile()
    {
        if (busy) return;
        if (!packageVerified || preferences.LinkedPlayer is not long uid || !lanDesired || lanConnection==null || lanPlayer != uid)
        {
            MessageBox.Show(this,SyncNotice("unlinked"),"Reborn Server");
            return;
        }
        busy=true;
        table.Enabled=false;
        try
        {
            status.Text=T("Сравнение профилей…","Comparing profiles…");
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(45));
            var preview=JsonSerializer.Deserialize<Transfer>(await offline.TransferAsync(AppContext.BaseDirectory,
                [uid.ToString(),"preview"],timeout.Token))!;
            string operation=preview.code;
            if(preview.stamp!=null)
            {
                string summary=T("Карты / Колоды / Уровень / Опыт / Руда / Обрывки / Пыль / Бочки","Cards / Decks / Level / XP / Ore / Scraps / Powder / Kegs");
                string prompt=$"{preview.name} · ID {uid}\n\n{summary}\n"+
                    T("На компьютере","Computer")+"  "+(preview.here==""?"—":preview.here)+"\n"+
                    T("На сервере","Server")+"  "+(preview.there==""?"—":preview.there)+"\n\n";
                bool choose=operation=="choose";
                prompt+=operation switch {
                    "choose"=>T("Версии различаются. «Да» — оставить локальную. «Нет» — взять серверную. «Отмена» — ничего не менять.","Versions differ. Yes keeps local, No uses server, Cancel changes nothing."),
                    "server"=>T("Заменить локальные данные версией сервера?","Replace local data with the server version?"),
                    "restore"=>T("Восстановить профиль на этом компьютере?","Restore this profile here?"),
                    _=>T("Сохранить локальную версию на сервере?","Save this local profile on the server?")
                };
                prompt+=T("\n\nВключится автоматическая синхронизация при запуске и после игры через Reborn Server. Балансы не суммируются.",
                          "\n\nThis enables automatic sync before and after play through Reborn Server. Balances are not combined.");
                var answer=MessageBox.Show(this,prompt,"Reborn Server",choose?MessageBoxButtons.YesNoCancel:MessageBoxButtons.OKCancel,
                    MessageBoxIcon.Question,choose?MessageBoxDefaultButton.Button3:MessageBoxDefaultButton.Button2);
                if(answer==DialogResult.Cancel){status.Text=T("Перенос отменён.","Transfer cancelled.");return;}
                if(choose)operation=answer==DialogResult.Yes?"local":"server";
                using var apply=new CancellationTokenSource(TimeSpan.FromSeconds(45));
                operation=JsonSerializer.Deserialize<Transfer>(await offline.TransferAsync(AppContext.BaseDirectory,
                    [uid.ToString(),operation,preview.stamp],apply.Token))!.code;
            }
            status.Text=SyncNotice(operation);
            MessageBox.Show(this,status.Text,"Reborn Server");
        }
        catch(Exception){status.Text=SyncNotice("invalid");}
        finally{busy=false;table.Enabled=true;RefreshPlay();}
    }
}
