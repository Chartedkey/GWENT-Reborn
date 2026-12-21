using System.Windows;
using System.Windows.Controls;

namespace Reborn.Panel;

internal record ProfileEvent(DateTimeOffset stamp,string kind,long revision,string summary,string? token)
{
    public string Title=>kind switch
    {
        "previous"=>"До синхронизации","publish"=>"Сохранено с устройства","restore"=>"Восстановлено",
        "manual"=>"Ручная копия","safety"=>"До восстановления","label"=>"Имя в панели",_=>"Изменение"
    };
    public string Header=>$"{Title}   ·   Версия {revision}   ·   {stamp.LocalDateTime:dd.MM.yyyy HH:mm:ss}";
}
internal record ProfileJournal(long revision,string label,ProfileEvent[] events,string summary,bool w4=false);

public partial class MainWindow
{
    ProfileJournal? journal;
    string? editing;

    async void OpenProfile(object sender,RoutedEventArgs e)
    {
        section="admin";
        showingHistory=false;
        await RenderDetails();
    }

    void ClearProfileAdmin()
    {
        journal=null;
        editing=null;
        AliasBox.Text="";
        Versions.ItemsSource=null;
        Events.ItemsSource=null;
        ProfileMessage.Text="";
        CurrentVersion.Text="";
        AdminBody.IsEnabled=false;
    }

    async Task ReadProfileAdmin(Player player,int requestId)
    {
        var data=await Server.Query<ProfileJournal>("profile-events",player.id);
        if(requestId!=request)return;
        if(editing!=player.id||AliasBox.Text==journal?.label)AliasBox.Text=data.label;
        editing=player.id;
        if(journal is {} previous&&previous.revision==data.revision&&previous.label==data.label&&
            previous.events.SequenceEqual(data.events))return;
        journal=data;
        CurrentVersion.Text=data.revision==0?"Профиль ещё не передан":
            $"Сейчас   ·   Версия {data.revision}\n{data.summary}";
        var token=(Versions.SelectedItem as ProfileEvent)?.token;
        var list=data.events.Where(x=>x.token!=null).ToArray();
        Versions.ItemsSource=list;
        Versions.SelectedItem=list.FirstOrDefault(x=>x.token==token);
        NoCopies.Visibility=list.Length==0?Visibility.Visible:Visibility.Collapsed;
        Events.ItemsSource=data.events.Where(x=>x.token==null);
        AdminBody.IsEnabled=true;
        SaveCopy.IsEnabled=!data.w4&&data.revision>0;
        if(data.w4)CurrentVersion.Text+="\nW4 · Для сохранения и восстановления прогресса вместе с наградами используйте раздел «Резервные копии».";
        RestoreVersion.IsEnabled=!data.w4&&Versions.SelectedItem!=null;
    }

    void PickVersion(object sender,SelectionChangedEventArgs e)
    {
        RestoreVersion.IsEnabled=journal?.w4==false&&Versions.SelectedItem is ProfileEvent;
    }

    async void ProfileAction(object sender,RoutedEventArgs e)
    {
        if(busy||journal is not {} data||Players.SelectedItem is not Player p||editing!=p.id)return;
        var revision=data.revision.ToString();
        string[] command;
        string prompt, result;
        if(sender==SaveCopy)
        {
            command=["profile-copy",p.id,revision];
            prompt=$"Сохранить версию {revision} в базе сервера? Хранятся последние пять ручных копий.";
            result="Копия сохранена.";
        }
        else if(sender==SaveAlias)
        {
            var name=AliasBox.Text.Trim();
            if(name==data.label)return;
            command=["profile-label",p.id,data.label,name];
            prompt=name.Length==0?"Снова показывать игровой ник?":$"Показывать в панели имя «{name}»? Игровой ник сохранится.";
            result="Имя в панели обновлено.";
        }
        else if(sender==RestoreVersion&&Versions.SelectedItem is ProfileEvent {token:{} key} selected)
        {
            command=["profile-restore",p.id,revision,key];
            prompt=$"Сейчас · версия {revision}\n{data.summary}\n\n{selected.Header}\n{selected.summary}\n\n"+
                "Заменить коллекцию, колоды, ресурсы и прогресс? Даже при одинаковых суммах состав карт может отличаться. "+
                "Текущая версия сохранится. История матчей и другие игроки останутся без изменений.";
            result="Восстановлено. Разрешите синхронизацию в «Компьютерах» и сверьте профиль в лаунчере.";
        }
        else return;
        maintenance=true;
        SyncControls();
        await gate.WaitAsync();
        try
        {
            if(Players.SelectedItem is not Player currentPlayer||currentPlayer.id!=p.id)return;
            if(MessageBox.Show(this,$"Игровой ник «{p.nickname}» · {p.id[..8]}\n\n"+prompt,
                "Управление профилем",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            var reply=await Server.Query<System.Text.Json.JsonElement>(command);
            if(reply.TryGetProperty("changed",out var changed)&&!changed.GetBoolean())
                result="Данные уже совпадают. Версия сохранена без изменений.";
            if(editing==p.id)ProfileMessage.Text=result;
        }
        catch(Exception ex)
        {
            if(editing==p.id)ProfileMessage.Text=ex.Message+" Обновите данные перед повтором.";
        }
        finally
        {
            maintenance=false;
            gate.Release();
            SyncControls();
            await Refresh(true);
        }
    }
}
