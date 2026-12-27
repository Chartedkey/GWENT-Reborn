using Reborn.Casual;
using HarmonyLib;
using GwentAI.Practice;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

static void Require(bool ok, string why)
{
    if (!ok) throw new Exception(why);
}
if (args.Length != 0)
{
    using var file = File.OpenRead(args.Single());
    using var pe = new PEReader(file);
    var meta = pe.GetMetadataReader();
    var types = meta.TypeDefinitions.Select(t=>meta.GetTypeDefinition(t)).ToArray();
    foreach (var (type,fields,methods) in new (string,string,string)[] {
        ("Roster","m_Last","get_Decks Draw"),("DeckSpec","Faction Owner Versus Leader Cards Name","ToBattleDeck"),
        ("CardRef","Count Id",""),("PracticeProfiles","s_Catalog","Wear"),("CasualMatch","","TakeNext"),
        ("GameRecord","m_Casual","Game Index"),("Look","Name AvatarId BorderId TitleId",""),
        ("Catalog","Avatars PlainBorders ShowyBorders DefaultBorders OtherTitles DefaultTitles","")
    })
    {
        var found = types.Where(t=>meta.GetString(t.Name)==type).Any(t=>
            fields.Split(' ',StringSplitOptions.RemoveEmptyEntries).All(f=>t.GetFields().Any(x=>meta.GetString(meta.GetFieldDefinition(x).Name)==f)) &&
            methods.Split(' ',StringSplitOptions.RemoveEmptyEntries).All(m=>t.GetMethods().Count(x=>meta.GetString(meta.GetMethodDefinition(x).Name)==m)==1));
        Require(found, "Unexpected AI contract for " + type);
    }
    Console.WriteLine("Pinned AI metadata verified");
    return;
}

var temporary = Directory.CreateTempSubdirectory("opponents-");
string root = Path.Combine(temporary.FullName, "42");
Directory.CreateDirectory(root);
Environment.SetEnvironmentVariable("GWENT_GAMES_DIR",root);
string home = Path.Combine(root,"Opponents");
var club = new Club(home);
var rng = new Random(24601);
Require(Catalog.All.Length==78 && club.Bots.Length==7,"catalog");
Require(!Club.ValidName("<tag>") && !Club.ValidName("a\tb") && Club.ValidName("Сова-1"),"names");
foreach (var bot in club.Bots)
{
    club.Pick=bot.Id;
    var list=Catalog.All.Where(d=>d.Fits(bot)).ToArray();
    var factions=new HashSet<string>();
    for(int i=0;i<500;i++)
    {
        var first=club.Choose(Catalog.All,rng,out var who);
        Require(who.Id==bot.Id && list.Contains(first),"roles");
        var next=Club.Select(list,[first],rng);
        Require(!first.Close(next),"near repeat");
        factions.Add(first.Faction);
    }
    if(bot.Faction=="*") Require(list.Length==(bot.Id=="strategist"?14:19) && factions.Count==5,"special pool");
}
var empty=Array.Empty<Build>();
var sample=Catalog.All[0];
Require(Club.Select(empty,empty,rng)==null && Club.Select([sample],[sample],rng)==sample,"depleted pool");
var pair=(from x in Catalog.All from y in Catalog.All where x!=y && x.Close(y) select new[]{x,y}).First();
Require(Club.Select(pair,[pair[0]],rng)==pair[1],"loosen proximity first");
Directory.CreateDirectory(home);
club.Pick="strategist";
File.WriteAllText(club.Settings,club.Serialize());
new Opponents().OnApplicationStarted();
Require(Harmony.Hooks.Count==5,"hook registration");
object Call(string name,params object[] values) => Harmony.Hooks[name].Invoke(null,values);
object token=new object();
var roster=new Roster();
object[] draw=[roster,new Random(1),null,null];
Call("TakeNext",new object[]{null});
Require((bool)Call("Draw",draw) && !club.History().Any(),"practice or cancelled search");
Call("TakeNext",token);
Require(!(bool)Call("Draw",draw),"Casual draw");
var picked=(Spec)draw[3];
var selected=Catalog.All.Single(d=>d.Title==picked.Name && d.Leader==picked.Leader.Id &&
    d.Cards.SequenceEqual(picked.Cards.SelectMany(c=>Enumerable.Repeat(c.Id,c.Count)).Order()));
picked.Broken=true;
object[] retry=[roster,new Random(1),null,null];
Call("TakeNext",token);
Require(!(bool)Call("Draw",retry) && retry[3]!=picked,"replacement for invalid build");
picked.Broken=false;
Call("TakeNext",token);
var exact=new Roster { Decks=[picked] };
object[] restore=[exact,rng,null,null];
Require(!(bool)Call("Draw",restore) && restore[3]==picked,"single valid build");
var look=new Looks();
Call("Wear",look);
Require(look.AvatarId!=0 && look.Name=="Стратег" && selected.Strong,"look and deck");
var report=new Dictionary<string,object>{
    ["kind"]="casual",["ai"]="P2",["human"]="P1",["winner"]="P1",["deal"]="roster",
    ["opponent"]=new Dictionary<string,object>{{"name",look.Name}},
    ["p2_deck"]=new Dictionary<string,object>{{"leader",selected.Leader},{"cards",selected.Cards.Reverse().ToList()}},
    ["file"]="20261227-223456-18.json",["tier"]="hard"
};
var recorder=new PracticeAI.GameRecord(token);
Call("Game",new PracticeAI.GameRecord(new object()),report);
Call("Index",report);
Require(!club.History().Any(),"other match");
Call("Game",recorder,report);
Require(!club.History().Any(),"not yet saved");
Call("Index",report);
Call("Index",report);
var row=club.History().Single();
Require(row[1]=="strategist" && row[2]=="W" && row[3]==selected.Key,"match record");
var original=club.Bots.Single(b=>b.Id==club.Pick);
original.Name="Сова";
original.Style=4;
File.WriteAllText(club.Settings,club.Serialize());
var fresh=new Club(home);
var second=fresh.Choose(Catalog.All,rng,out var rival);
Require(rival.Name=="Сова" && rival.Style==4 && !second.Close(selected) && fresh.History().Single()[6]=="Стратег","restart and rename");
Require(!fresh.Finish(row[0],rival,second,"L","hard") && !fresh.Finish("../bad",rival,second,"W","hard"),"duplicate and invalid keys");
Require(!fresh.Finish("20261227-223459-19",rival,second,"abandoned","normal"),"abandoned");
fresh.Pick="auto";
for(int i=0;i<100;i++)
{
    fresh.Choose(Catalog.All,rng,out var auto);
    Require(auto.Id!="strategist","repeat opponent");
}
Require(!new Club(Path.Combine(temporary.FullName,"43","Opponents")).History().Any(),"isolated profiles");
Console.WriteLine("7 identities, 78 builds, 3500 selections, 5 hooks, cancellation, retry, history, rename and isolation OK");
temporary.Delete(true);
