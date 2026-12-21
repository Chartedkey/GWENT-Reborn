using System.Windows;
using System.Windows.Controls;

namespace Reborn.Panel;

internal record DeviceRow(string id,string name,string player,string nickname,bool online,string installation,string activity,bool profiles=false,string? activePlayer=null)
{
    public string SyncText=>profiles?"Отключить синхронизацию":"Разрешить синхронизацию";
    public string Caption=>$"{nickname} · {name} · ID {player}";
    public string Fingerprint=>id[..16].ToUpperInvariant();
    public string Presence=>!online?"Не в сети":activity switch {
        "menu"=>"В меню", "playing"=>"В матче", "busy"=>"Занят", _=>"В сети"
    };
}
internal record NetworkView(string address,bool enabled,bool active,bool awaitingAddress,bool damaged,int port,string[] addresses,
                            DeviceRow[] devices,string? card,DeviceRow? pending,long seconds,string? replacing=null,
                            string? previous=null,bool automatic=false,bool beaconError=false);

public partial class MainWindow
{
    NetworkView? network;
    async Task ReadDevices()
    {
        try
        {
            var view=await Server.Query<NetworkView>("devices","status");
            network=view;
            var addresses=view.addresses.Append("127.0.0.1").ToArray();
            if(!addresses.SequenceEqual(Address.Items.Cast<string>()))
            {
                var prior=Address.SelectedItem as string;
                Address.ItemsSource=addresses;
                Address.SelectedItem=addresses.Contains(prior)?prior:addresses.Contains(view.address)?view.address:addresses.First();
            }
            NetworkState.Text=view.damaged?"Не удалось прочитать настройки подключения":
                view.active?$"Подключения разрешены   ·   {view.address}:{view.port}":
                view.awaitingAddress?$"Ожидание домашней сети · {view.address}. Проверьте адрес и адаптер. При необходимости отключите домашнюю сеть в панели и выберите адрес заново. Привязки сохранятся.":
                view.enabled?$"Адрес {view.address}:{view.port} недоступен. Проверьте сеть и включите подключение заново.":
                "Подключения выключены";
            if(view.active&&view.address!="127.0.0.1")
            {
                if(view.previous!=null)NetworkState.Text+=$"\nАдрес изменился с {view.previous} на {view.address}.";
                NetworkState.Text+=view.automatic?"\nАвтоматическая смена адреса включена.":"\nДля автоматической смены адреса нужно распознать домашний адаптер и роутер.";
                if(view.beaconError)NetworkState.Text+=" Не удалось отправить объявление о сервере.";
            }
            ComputersList.ItemsSource=view.devices;
            DeviceCount.Text=$"Доверенные компьютеры   ·   {view.devices.Length} из 2";
            NoneLinked.Visibility=view.devices.Length==0?Visibility.Visible:Visibility.Collapsed;
            PairText.Text=view.pending is {} p?
                $"Запрос от «{p.Caption}»   ·   {p.Fingerprint}   ·   {view.seconds} с. Сверьте отпечаток с компьютером игрока.":
                view.card!=null?$"Карточка действует ещё {view.seconds} с. Передайте её только владельцу подключаемого компьютера.":
                view.devices.Length==2?"Для смены компьютера используйте «Заменить» у синхронизированного профиля.":
                "Для каждого компьютера создайте отдельную одноразовую карточку. Подтвердите запрос после сверки отпечатка.";
        }
        catch(Exception e){network=null;NetworkState.Text=e.Message;}
    }

    void SyncDevices()
    {
        if(!healthy)network=null;
        if(network==null)
        {
            ComputersList.ItemsSource=null;
            PairText.Text="";
            DeviceCount.Text="Доверенные компьютеры";
            NoneLinked.Visibility=Visibility.Collapsed;
            if(!healthy)NetworkState.Text="Запустите службу в разделе «Обзор».";
        }
        var enabled=network?.enabled==true;
        NetworkActions.IsEnabled=!busy&&network is {damaged:false};
        Address.IsEnabled=!enabled;
        Address.Visibility=enabled?Visibility.Collapsed:Visibility.Visible;
        NetworkToggle.Content=enabled?"Отключить":"Включить";
        bool pending=network?.pending!=null,card=network?.card!=null;
        MakeCard.IsEnabled=network is {active:true,devices.Length:<2}&&!pending&&!card;
        CopyCard.Visibility=card?Visibility.Visible:Visibility.Collapsed;
        ApproveDevice.Visibility=pending?Visibility.Visible:Visibility.Collapsed;
        CancelCard.Visibility=card||pending?Visibility.Visible:Visibility.Collapsed;
        CancelCard.Content=pending?"Отклонить":"Отменить";
    }

    async void DeviceClick(object sender,RoutedEventArgs e)
    {
        if(busy||network==null)return;
        bool Confirm(string prompt)=>MessageBox.Show(this,prompt,"Доступ к серверу",MessageBoxButton.YesNo,
            MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes;
        if(sender==NetworkToggle)
        {
            if(network.enabled)
            {
                if(Confirm("Отключить новые соединения и сбросить присутствие? Привязки сохранятся. Уже начатый прямой матч продолжится."))
                    await Command("devices","disable");
            }
            else if(Address.SelectedItem is string ip&&Confirm($"Разрешить HTTPS на {ip}:{network.port}? Выберите адрес доверенной домашней сети. Настройка сохранится после перезапуска."))
                await Command("devices","enable",ip);
        }
        else if(sender==MakeCard)await Command("devices","invite");
        else if(sender==CopyCard)
        {
            await Refresh(true);
            if(network?.card is string card)
            {
                try{Clipboard.SetText(card);PairText.Text="Карточка скопирована. Не публикуйте её.";}
                catch(System.Runtime.InteropServices.ExternalException){PairText.Text="Буфер обмена занят. Повторите копирование.";}
            }
        }
        else if(sender==ApproveDevice&&network.pending is {} p)
        {
            bool replacing=network.replacing!=null;
            string question=replacing?"Разрешить восстановление профиля и отозвать доступ у предыдущего компьютера":"Привязать профиль и разрешить подключение";
            if(Confirm($"{question} «{p.Caption}»? Сверьте отпечаток {p.Fingerprint}."))await Command("devices",replacing?"approve-replacement":"approve",p.id);
        }
        else if(sender==CancelCard)await Command("devices","cancel");
        else if(sender is Button {Tag:"sync",DataContext:DeviceRow linked})
        {
            if(Confirm(linked.profiles?$"Отключить обмен для «{linked.Caption}»? Сохранённая копия останется на сервере.":
                $"Разрешить «{linked.Caption}» обмен коллекцией, колодами, ресурсами и опытом? Игрок должен отдельно подтвердить перенос в лаунчере."))
                await Command("devices",linked.profiles?"sync-off":"sync-on",linked.id);
        }
        else if(sender is Button {Tag:"replace",DataContext:DeviceRow old})
        {
            var player=players.FirstOrDefault(x=>DeviceFor(x)?.id==old.id);
            try
            {
                player??=(await Server.Query<Player[]>("profile-list")).FirstOrDefault(x=>DeviceFor(x)?.id==old.id);
                if(player==null||(await Server.Query<SnapshotView>("profile-view",player.id)).revision==0)
                {MessageBox.Show(this,"Сначала сохраните профиль с прежнего компьютера.");return;}
                if(Confirm($"Создать карточку восстановления для «{old.Caption}»? Убедитесь, что прогресс сохранён. После подтверждения старое устройство потеряет доступ."))
                    await Command("devices","replace",old.id);
            }
            catch(Exception ex){MessageBox.Show(this,ex.Message);}
        }
        else if(sender is Button {DataContext:DeviceRow d}&&Confirm($"Отозвать доступ у «{d.Caption}»? Повторный вход потребует новой карточки. Текущий прямой матч не прервётся."))
            await Command("devices","revoke",d.id);
    }
}

