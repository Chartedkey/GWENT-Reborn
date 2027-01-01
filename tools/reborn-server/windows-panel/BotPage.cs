using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace Reborn.Panel;

internal sealed record BotDeck(string key,string name,string faction);
internal sealed record Roster(string token,long revision,Rival[] bots,Rival[] defaults,BotDeck[] decks,bool canUndo);
internal sealed record Rival(string id,string name,string faction,string tier,int style,bool enabled,string[] decks)
{
    internal static readonly Dictionary<string,string> Factions=new()
    {
        ["NorthernKingdom"]="Северные королевства", ["Skellige"]="Скеллиге",
        ["Scoiatael"]="Скоя’таэли", ["Nilfgaard"]="Нильфгаард", ["Monster"]="Чудовища", ["*"]="Особые"
    };
    public string Summary=>(enabled?tier:"Вне подбора")+"  ·  "+Factions[faction];
    public string Tone=>enabled?"#DFBC80":"#B4AAA1";
}

public partial class MainWindow
{
    static readonly string[] BotLevels=["Easy","Normal","Hard","Impossible"];
    Roster? roster;
    Rival? selectedBot;
    bool fillingBots,botPending,botDirty;

    void SetupBots()
    {
        fillingBots=true;
        BotFaction.ItemsSource=new[]{"Все фракции"}.Concat(Rival.Factions.Values);
        BotLevel.ItemsSource=new[]{"Все уровни"}.Concat(BotLevels);
        BotTier.ItemsSource=BotLevels;
        BotLook.ItemsSource=Enumerable.Range(1,8).Select(i=>$"Комплект {i}");
        BotLevel.SelectedIndex=BotFaction.SelectedIndex=0;
        BotName.TextChanged+=EditBot;
        BotTier.SelectionChanged+=EditBot;
        BotLook.SelectionChanged+=EditBot;
        BotEnabled.Click+=EditBot;
        fillingBots=false;
        BotEditor.Visibility=Visibility.Collapsed;
        BotControls();
    }

    void BotControls()
    {
        ReloadBots.IsEnabled=healthy&&!busy&&!botPending&&!botDirty;
        BotBody.IsEnabled=healthy&&!busy&&!botPending&&roster!=null;
        BotList.IsEnabled=BotSearch.IsEnabled=BotLevel.IsEnabled=BotFaction.IsEnabled=!botDirty;
        BotSave.IsEnabled=botDirty;
        UndoBot.IsEnabled=roster?.canUndo==true&&!botDirty;
        if(!healthy) BotNotice.Text="Запустите службу в разделе «Обзор», чтобы открыть список.";
    }

    void EditBot(object sender,RoutedEventArgs e)
    {
        if(fillingBots||selectedBot==null)return;
        var old=selectedBot;
        var keys=SelectedKeys();
        BotDeckCount.Text=$"Колоды  ·  {keys.Length} из {BotDecks.Children.Count}";
        botDirty=!(BotName.Text==old.name && BotTier.SelectedItem as string==old.tier &&
            BotLook.SelectedIndex==old.style && BotEnabled.IsChecked==old.enabled && keys.SequenceEqual(old.decks));
        BotNotice.Text=botDirty?"Сохраните изменения или отмените ввод, чтобы выбрать другого соперника.":"";
        BotControls();
    }

    string[] SelectedKeys()=>BotDecks.Children.OfType<CheckBox>().Where(c=>c.IsChecked==true)
        .Select(c=>(string)c.Tag).OrderBy(k=>k,StringComparer.Ordinal).ToArray();

    void MarkDecks(object sender,RoutedEventArgs e)
    {
        foreach(CheckBox c in BotDecks.Children)c.IsChecked=sender==AllBotDecks;
        EditBot(sender,e);
    }

    void ShowBot(Rival? bot)
    {
        fillingBots=true;
        selectedBot=bot;
        botDirty=false;
        BotDecks.Children.Clear();
        BotEditor.Visibility=bot==null?Visibility.Collapsed:Visibility.Visible;
        if(bot!=null&&roster!=null)
        {
            BotTitle.Text=bot.name;
            BotRole.Text=bot.id switch{
                "strategist"=>"Сильные колоды всех фракций",
                "experimenter"=>"Необычные колоды всех фракций",
                _=>Rival.Factions[bot.faction]};
            var allowed=roster.defaults.Single(b=>b.id==bot.id).decks;
            foreach(var deck in roster.decks.Where(d=>allowed.Contains(d.key)).OrderBy(d=>d.name))
            {
                var faction=Rival.Factions[deck.faction];
                var box=new CheckBox{Tag=deck.key,ToolTip=faction+" · "+deck.name,
                    Content=new TextBlock{Text=deck.name,TextWrapping=TextWrapping.Wrap},
                    FontFamily=new FontFamily("Segoe UI"),FontSize=15,Margin=new Thickness(5,5,8,5),
                    Foreground=Brushes.Cornsilk,VerticalContentAlignment=VerticalAlignment.Center};
                box.Click+=EditBot;
                BotDecks.Children.Add(box);
            }
            DeckScroll.ScrollToTop();
            PopulateBot(bot);
        }
        fillingBots=false;
        BotControls();
    }

    void PopulateBot(Rival bot)
    {
        bool wasFilling=fillingBots;
        fillingBots=true;
        BotName.Text=bot.name;
        BotTier.SelectedItem=bot.tier;
        BotLook.SelectedIndex=bot.style;
        BotEnabled.IsChecked=bot.enabled;
        foreach(CheckBox c in BotDecks.Children)c.IsChecked=bot.decks.Contains((string)c.Tag);
        BotDeckCount.Text=$"Колоды  ·  {bot.decks.Length} из {BotDecks.Children.Count}";
        fillingBots=wasFilling;
    }

    void BotReset(object sender,RoutedEventArgs e)
    {
        if(roster==null||selectedBot==null)return;
        PopulateBot(roster.defaults.Single(b=>b.id==selectedBot.id));
        EditBot(sender,e);
    }

    void BotCancel(object sender,RoutedEventArgs e)
    {
        if(selectedBot!=null)PopulateBot(selectedBot);
        EditBot(sender,e);
    }

    void BotFilter(object sender,RoutedEventArgs e)
    {
        if(fillingBots||roster==null||botDirty)return;
        var list=roster.bots.Where(b=>
            b.name.Contains(BotSearch.Text.Trim(),StringComparison.OrdinalIgnoreCase)&&
            (BotFaction.SelectedIndex<=0||Rival.Factions[b.faction]==BotFaction.SelectedItem as string)&&
            (BotLevel.SelectedIndex<=0||b.tier==BotLevel.SelectedItem as string)).ToArray();
        BotFound.Text=list.Length==0?"Нет совпадений":$"Найдено  ·  {list.Length}";
        fillingBots=true;
        BotList.ItemsSource=list;
        BotList.SelectedItem=list.FirstOrDefault(b=>b.id==selectedBot?.id)??list.FirstOrDefault();
        fillingBots=false;
        ShowBot(BotList.SelectedItem as Rival);
        if(selectedBot!=null)BotList.ScrollIntoView(selectedBot);
    }

    void BotSelection(object sender,SelectionChangedEventArgs e)
    {
        if(!fillingBots&&!botDirty)ShowBot(BotList.SelectedItem as Rival);
    }

    async Task ReadBots(object? update=null)
    {
        if(botPending||busy||!healthy||update==null&&botDirty)return;
        botPending=true;
        BotControls();
        BotNotice.Text=update==null?"Загрузка списка…":"Сохранение…";
        try
        {
            Roster next;
            if(update==null)next=await Server.Query<Roster>("bots-list");
            else
            {
                using var doc=JsonDocument.Parse(await Server.Execute(JsonSerializer.Serialize(update),"bots-save"));
                var data=doc.RootElement.GetProperty("result");
                if(data.TryGetProperty("conflict",out _))
                {
                    BotNotice.Text="Список изменился. Отмените ввод и нажмите «Обновить», чтобы увидеть новую версию.";
                    return;
                }
                next=data.Deserialize<Roster>()??throw new InvalidDataException();
            }
            roster=next;
            botDirty=false;
            BotStats.Text=$"В подборе  {next.bots.Count(b=>b.enabled)} из {next.bots.Length}     ·     Колод  {next.decks.Length}     ·     Версия  {next.revision}";
            BotFilter(this,new RoutedEventArgs());
            BotNotice.Text=update==null?"":"Список сохранён на сервере.";
        }
        catch(Exception ex){BotNotice.Text="Проверьте службу и обновите список. "+ex.Message;}
        finally{botPending=false;BotControls();}
    }

    async Task SaveRival()
    {
        if(roster==null||selectedBot==null||!botDirty)return;
        string name=BotName.Text.Trim();
        var keys=SelectedKeys();
        bool enabled=BotEnabled.IsChecked==true;
        if(!Regex.IsMatch(name,@"\A[A-Za-zА-Яа-яЁё0-9][A-Za-zА-Яа-яЁё0-9 _-]{0,15}\z"))
            BotNotice.Text="Введите от 1 до 16 символов. Начните с буквы или цифры. Допустимы пробел, дефис и подчёркивание.";
        else if(roster.bots.Any(b=>b.id!=selectedBot.id&&b.name.Equals(name,StringComparison.OrdinalIgnoreCase)))
            BotNotice.Text="Это имя уже занято другим соперником.";
        else if(keys.Length==0)BotNotice.Text="Выберите хотя бы одну колоду.";
        else if(!enabled&&!roster.bots.Any(b=>b.id!=selectedBot.id&&b.enabled))
            BotNotice.Text="Оставьте хотя бы одного соперника в подборе.";
        else
        {
            var bot=new {selectedBot.id,name,selectedBot.faction,tier=(string)BotTier.SelectedItem,
                         style=BotLook.SelectedIndex,enabled,decks=keys};
            await ReadBots(new {roster.token,bot});
        }
    }

    async void BotRefresh(object sender,RoutedEventArgs e)=>await ReadBots();
    async void BotSaveClick(object sender,RoutedEventArgs e)=>await SaveRival();
    async void BotUndoClick(object sender,RoutedEventArgs e)
    {
        if(roster!=null&&MessageBox.Show(this,"Вернуть предыдущую версию всего списка соперников? Прогресс игроков сохранится.",
            "Отмена правки",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)
            await ReadBots(new {roster.token,undo=true});
    }
}
