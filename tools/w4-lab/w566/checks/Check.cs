using System.Reflection;
using System.Text.Json;
using Reborn;
using GwentWebServiceClient.Services;
using UnityEngine;
using GwentUnity;
using State = GwentWebServiceClient.Services.UserItem.ItemState;

class Check {
    static void Expect(bool value,string label) { if(!value) throw new Exception(label); }
    static void Main(string[] args) {
        var temp = Directory.CreateTempSubdirectory("w564-");
        try { Attach(temp.FullName,Path.GetFullPath(args[0])); }
        finally { temp.Delete(true); }
        var active=new UserItem { Id=3000000123, State=State.New };
        var regular=new UserItem { Id=1001, State=State.New };
        var open=new UserItem { Id=1000000004, State=State.Opened };
        var premium=new UserItem { Id=4000000000000000UL, State=State.New };
        Expect(!KegGold.IsNext([regular,premium],true,0),"ordinary first");
        Expect(!KegGold.IsNext([premium,open],true,0),"unfinished first");
        Expect(KegGold.IsNext([premium,regular],true,0),"premium first");
        Expect(!KegGold.IsNext([new(){Id=premium.Id+1000000000UL,State=State.New}],true,0),"outside range");
        Environment.SetEnvironmentVariable("GWENT_GAMES_DIR",Path.GetFullPath("123"));
        void Run(string key, bool port, bool token, UserItem item, bool show) {
            Environment.SetEnvironmentVariable("REBORN_KEG_VISUAL",key);
            Environment.SetEnvironmentVariable("REBORN_LAN_HTTP",port?"5555":null);
            Environment.SetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN",token?"fixture":null);
            var gold=new KegGold();
            gold.OnInitializeMelon();
            InventoryManager.Instance.Items=[item,regular];
            GUI.Labels=0;
            Time.unscaledTime+=2; gold.OnUpdate();
            UnityEngine.Object.Panel.activeInHierarchy=false;
            gold.OnGUI();
            Expect(GUI.Labels==0,"hidden panel");
            UnityEngine.Object.Panel.activeInHierarchy=true;
            gold.OnGUI();
            InventoryManager.Instance.Items=[regular]; gold.OnGUI();
            Expect(GUI.Labels==(show?1:0),"caption gate");
        }
        Run("server",true,true,premium,true);
        Run("server",true,false,premium,false);
        Run("server",false,true,premium,false);
        Run("server",true,true,active,false);
        Run("123",false,false,active,true);
        Run("123",true,true,active,false);
        Console.WriteLine("PASS server and isolated captions");
    }
    static void Attach(string root,string package) {
        var storage = new PortableStorage(root);
        var target = storage.PathFor("Game/Client/Mods/RebornKegGold.dll");
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        var method=typeof(OfflineRuntime).Assembly.GetType("Reborn.GoldSession").GetMethod("TryAttach",BindingFlags.Static|BindingFlags.NonPublic);
        IDisposable Try(bool test=true,bool linked=false,bool waiting=false,long uid=123) {
            string status=JsonSerializer.Serialize(new{mode=linked?"linked":"other",result=waiting?"retry":"read",
                panel=linked?"123":"",gold=test?uid.ToString():""});
            return (IDisposable)method.Invoke(null,[package,storage,status]);
        }
        Directory.CreateDirectory(storage.PathFor("Logs"));
        Expect(Try(false)==null&&Try(linked:true)==null&&Try(waiting:true)==null&&Try(uid:0)==null&&!File.Exists(target),"normal, linked, waiting, invalid");
        Expect(method.Invoke(null,[package,storage,"{}"])==null,"missing marker");
        for (int i=0;i<2;++i) {
            using(var mod=Try(uid:1797000000000001)) Expect(mod!=null&&File.Exists(target),"attach");
            Expect(!File.Exists(target),"cleanup");
        }
        var server=method.DeclaringType.GetMethod("Server",BindingFlags.Static|BindingFlags.NonPublic);
        using(var mod=(IDisposable)server.Invoke(null,[package,storage])) Expect(mod!=null&&File.Exists(target),"linked attach");
        Expect(!File.Exists(target),"linked cleanup");
        var events=File.ReadAllText(storage.PathFor("Logs/runtime.log"));
        Expect(events.Contains("[KegVisual] attached")&&!events.Contains("1797000000000001"),"safe launch trace");
        File.WriteAllText(target,"foreign");
        Expect(Try()==null&&File.ReadAllText(target)=="foreign","foreign file");
        Console.WriteLine("PASS real launcher attach, cleanup and foreign module guard");
    }
}
