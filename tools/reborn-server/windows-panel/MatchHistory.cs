namespace Reborn.Panel;

internal record Match(string match_id,string status,string p1,string p2,int side,
    DateTimeOffset? received,int? seconds,int? f1,int? f2,string? winner,int[]? rounds,string? reason,
    string mode,int? xp,int? crowns,Dictionary<string,int>? goods)
{
    public bool Confirmed=>status=="agreed"&&received!=null&&rounds is {Length:2}&&winner is "p1" or "p2" or "draw";
    public bool Won=>Confirmed&&winner=="p"+side;
    public string Label=>status switch
    {
        "agreed" when Confirmed=>winner=="draw"?"Ничья":Won?"Победа":"Поражение",
        "agreed"=>"Согласован · архив", "pending"=>"Ожидается подтверждение",
        "conflicted"=>"Расхождение данных", "aborted"=>"Прерван", _=>"Неизвестно"
    };
    static string Faction(int? f)=>f switch {
        2=>"Чудовища",4=>"Нильфгаард",8=>"Королевства Севера",16=>"Скоя’таэли",32=>"Скеллиге",_=>"—"
    };
    public string Pair=>Confirmed?$"{p1}   {rounds![0]} : {rounds[1]}   {p2}":$"{p1}   ·   {p2}";
    public string ModeName=>mode=="casual"?"Casual":"Friend Match";
    public string Detail=>status=="conflicted"?"Матч не учтён в статистике":received==null?"Архив без даты":
        string.Join("   ·   ",new[]{mode=="friend"?$"{Faction(f1)}   /   {Faction(f2)}":null,
            Confirmed&&reason=="conceded"?"Сдача":null}.Where(x=>x!=null));
    public string Stamp=>received==null?"":received.Value.ToLocalTime().ToString("dd.MM.yyyy  HH:mm")+
        (status=="conflicted"||seconds==null?"":"   ·   "+TimeSpan.FromSeconds(seconds.Value).ToString("c"));
    public string Awards
    {
        get
        {
            if(xp==null)return "";
            var parts=new List<string>{$"+{xp} XP",$"Короны +{crowns}"};
            if(goods!=null)
                foreach(var (key,name) in new[]{("Gold","Руда"),("Scraps","Обрывки"),("Powder","Пыль"),
                        ("kegs","Бочки"),("cards","Карты"),("premium","Премиальные карты")})
                    if(goods.TryGetValue(key,out var n)&&n>0)parts.Add($"{name} +{n}");
            return (status=="conflicted"?"Ранее начислено   ":"")+string.Join("   ·   ",parts);
        }
    }
    public string Tint=>!Confirmed?"#E5BB75":Won?"#86D79A":winner=="draw"?"#B2CFE7":"#F4AB91";
}

internal record MatchTotals(int total,int wins,int losses,int draws,int pending,int conflicted,
    int aborted,int archived,int credited,long xp,long crowns)
{
    public int Played=>wins+losses+draws;
    public string Summary=>$"Матчей {Played}   ·   Побед {wins}   ·   Поражений {losses}   ·   Ничьих {draws}";
    public string Describe(string title)
    {
        var rate=Played>0?$"   ·   Доля побед {100.0*wins/Played:0.#}%":"";
        var lines=new List<string>{title+rate,Summary};
        if(credited>0)lines.Add($"Матчей с данными W4   {credited}   ·   +{xp:N0} XP   ·   Короны +{crowns:N0}");
        if(pending>0)lines.Add($"Ожидают подтверждения   {pending}");
        if(conflicted>0)lines.Add($"Расхождения   {conflicted}");
        if(aborted>0)lines.Add($"Прерваны   {aborted}");
        if(archived>0)lines.Add($"Архив без даты   {archived}");
        return string.Join("\n",lines);
    }
}

internal record MatchPage(Dictionary<string,MatchTotals> totals,int page,int pages,Match[] items)
{
    public static string Title(string mode)=>mode switch
    {
        "casual"=>"Casual", "friend"=>"Friend Match", _=>"Все матчи"
    };
    public string Describe(string mode)
    {
        var sections=new List<string>();
        foreach(var key in mode=="all"?new[]{"all","casual","friend"}:new[]{mode})
            sections.Add(totals[key].Describe(Title(key)));
        sections.Add("В статистику входят подтверждённые партии с датой. Награды показаны по записям W4.");
        return string.Join("\n\n",sections);
    }
}
