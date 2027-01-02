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
        Expect(!KegGold.IsNext([regular,active],active.Id),"ordinary first");
        Expect(!KegGold.IsNext([active,open],active.Id),"unfinished first");
        Expect(!KegGold.IsNext([active],active.Id+1),"other owner");
        Expect(KegGold.IsNext([active,regular],active.Id),"premium first");
        InventoryManager.Instance.Items=[active,regular];
        var shop=UnityEngine.Object.Shop;
        Environment.SetEnvironmentVariable("GWENT_GAMES_DIR",Path.GetFullPath("123"));
        Environment.SetEnvironmentVariable("REBORN_LAN_HTTP",null);
        Environment.SetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN",null);
        void Run(string id,bool lan,bool enabled,bool missing=false,bool fail=false,bool busy=false) {
            Environment.SetEnvironmentVariable("REBORN_KEG_VISUAL",id);
            Environment.SetEnvironmentVariable("REBORN_LAN_HTTP",lan ? "5555" : null);
            var gold=new KegGold();
            shop.Reset();
            if (missing) shop.nodes.RemoveAt(2);
            if (fail) shop.nodes[1].fail=true;
            if (busy) shop.nodes[1].occupied=true;
            InventoryManager.Instance.Items=[active,regular];
            gold.OnInitializeMelon();
            Time.unscaledTime+=2;gold.OnUpdate();
            Expect(shop.nodes.All(r=>r.tinted==enabled), "all phases or full rollback");
            Expect(shop.particles.All(r=>r.tinted==enabled),"particles");
            Expect(!busy||shop.nodes[1].occupied,"existing overrides");
            if (enabled) {
                gold.OnGUI();
                Expect(GUI.Labels==1,"caption before click");
                active.State=State.Opened;
                Time.unscaledTime+=.2f; gold.OnUpdate(); gold.OnGUI();
                Expect(GUI.Labels==1 && shop.nodes.All(r=>r.tinted),"same opening retains tint without caption");
                Time.unscaledTime+=3; gold.OnUpdate();
                Expect(shop.particles.All(r=>r.tinted),"processing delay");
                var resume=new KegGold();
                resume.OnInitializeMelon();
                resume.OnUpdate();
                resume.OnGUI();
                Expect(GUI.Labels==1,"no caption for an existing opening");
                active.State=State.New;
            }
            InventoryManager.Instance.Items=[regular];
            Time.unscaledTime+=2;gold.OnUpdate();
            Expect(shop.nodes.All(r=>!r.tinted)&&shop.particles.All(r=>!r.tinted),"regular restored");
            gold.OnApplicationQuit();
        }
        Run(null,false,false);Run("456",false,false);Run("123",true,false);Run("123",false,true);
        Run("123",false,false,missing:true);Run("123",false,false,fail:true);Run("123",false,false,busy:true);
        Console.WriteLine("PASS selection, profile and LAN guards, three phases, effects, restore, missing node, exception, occupied renderer");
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
        var events=File.ReadAllText(storage.PathFor("Logs/runtime.log"));
        Expect(events.Contains("[KegVisual] attached")&&!events.Contains("1797000000000001"),"safe launch trace");
        File.WriteAllText(target,"foreign");
        Expect(Try()==null&&File.ReadAllText(target)=="foreign","foreign file");
        Console.WriteLine("PASS real launcher attach, cleanup and foreign module guard");
    }
}
