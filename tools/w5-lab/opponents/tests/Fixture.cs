// Capture the plugin's actual callbacks. No Unity or game binaries in this fixture.
using System.Reflection;
using Reborn.Casual;
namespace MelonLoader
{
    public sealed class MelonInfoAttribute(Type type,string name,string version,string author) : Attribute
    { public object[] Values => [type,name,version,author]; }
    public sealed class MelonGameAttribute(string developer,string game) : Attribute
    { public object[] Values => [developer,game]; }
    public class MelonPlugin
    {
        public virtual void OnApplicationStarted() {}
        public virtual void OnUpdate() {}
        public MelonPlugin LoggerInstance => this;
        public void Msg(string line) => Console.WriteLine(line);
    }
}
namespace HarmonyLib
{
    public enum HarmonyPatchType { All }
    public record HarmonyMethod(MethodInfo Method);
    public class Harmony(string id)
    {
        public static Dictionary<string,MethodInfo> Hooks = new();
        public void Patch(MethodInfo target,HarmonyMethod pre,HarmonyMethod post,object t,object f,object m)
        {
            if(string.IsNullOrEmpty(id)) throw new Exception();
            Hooks.Add(target.Name,(pre ?? post).Method);
        }
        public void Unpatch(MethodInfo target,HarmonyPatchType type,string owner) => Hooks.Remove(target.Name);
    }
}
namespace GwentAI.Practice
{
    class CasualMatch { static object TakeNext() => null; }
    class PracticeProfiles
    {
        public static object s_Catalog = new Looks();
        static bool Wear(object look) => true;
    }
    class Looks
    {
        public ulong[] Avatars = [11,12,13,14,15,16,17,18,19], PlainBorders = [22], ShowyBorders = [23],
            DefaultBorders = [20], OtherTitles = [31,32], DefaultTitles = [30];
        public ulong AvatarId = 0, BorderId = 0, TitleId = 0;
        public string Name = "stock";
    }
    class SearchSettings
    {
        public int Iterations=500,TimeBudgetMs=2000;
        public double Extend=1.5,RootSample=0;
        public object Prior=new();
    }
    record Tier(int Count,double Sample);
    class Tiers
    {
        public static Tier Easy=new(200,1),Normal=new(500,0),Hard=new(0,0),Impossible=new(100000,0);
        public static TierBudget Apply(Tier t,TierBudget b)
        {
            if (t.Count>0) b.Iterations=t.Count;
            if (t.Sample>0) b.RootSample=t.Sample;
            b.ThinkMs=2000;
            return b;
        }
    }
    struct TierBudget
    {
        public int ThinkMs,Iterations;
        public double Extend,RootSample;
        public TierBudget() { Extend=1.5; }
    }
    class PracticeAI
    {
        public static SearchSettings s_Settings=new();
        public static Tier s_Tier=Tiers.Normal;
        public static int s_ThinkMs=2000;
        public static int ThinkMs()=>20000;
        public static int Iterations()=>50000;
        public class GameRecord(object token)
        {
            public object m_Casual = token;
            object Game() => null;
            static object Index(Dictionary<string,object> game) => null;
        }
    }
    class Card(int id,int count) { public int Id=id, Count=count; }
    class Spec(Build d)
    {
        public string Name=d.Title,Faction=d.Faction,Owner=null,Versus=null;
        public Card Leader = new(d.Leader,1);
        public Card[] Cards = d.Cards.GroupBy(i=>i).Select(g=>new Card(g.Key,g.Count())).ToArray();
        public bool Broken = false;
        public object ToBattleDeck() => Broken ? throw new InvalidOperationException() : this;
    }
    class Roster
    {
        public string m_Last = null;
        public Spec[] Decks { get; set; } = Catalog.All.Select(d=>new Spec(d)).ToArray();
        public Spec Draw(Random random,string human,object taste,string humanFaction) => null;
    }
}
