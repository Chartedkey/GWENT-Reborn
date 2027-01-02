using System.Reflection;
using System.Text.Json;
using Reborn;
using GwentWebServiceClient.Services;
using UnityEngine;
using GwentUnity;
using State = GwentWebServiceClient.Services.UserItem.ItemState;

class Check {
    static void Expect(bool value,string label) { if(!value) throw new Exception(label); }
    static async Task Main(string[] args) {
        var temp = Directory.CreateTempSubdirectory("w564-");
        try { await Attach(temp.FullName,Path.GetFullPath(args[0])); }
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
            InventoryManager.Instance.Items=[regular];
            Time.unscaledTime+=2;gold.OnUpdate();
            Expect(shop.nodes.All(r=>!r.tinted)&&shop.particles.All(r=>!r.tinted),"regular restored");
            gold.OnApplicationQuit();
        }
        Run(null,false,false);Run("456",false,false);Run("123",true,false);Run("123",false,true);
        Run("123",false,false,missing:true);Run("123",false,false,fail:true);Run("123",false,false,busy:true);
        Console.WriteLine("PASS selection, profile and LAN guards, three phases, effects, restore, missing node, exception, occupied renderer");
    }
    static async Task Attach(string root,string package) {
        var storage = new PortableStorage(root);
        var target = storage.PathFor("Game/Client/Mods/RebornKegGold.dll");
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        var method=typeof(OfflineRuntime).Assembly.GetType("Reborn.GoldSession").GetMethod("TryAttach",BindingFlags.Static|BindingFlags.NonPublic);
        async Task<IDisposable> Try(bool test=true,bool linked=false,bool waiting=false,long uid=123) {
            Func<Task<string>> list=()=>Task.FromResult(JsonSerializer.Serialize(new{active=uid,profiles=new[]{new{id=123,kegTest=test,kegVisual=test,linked,waiting}}}));
            var t=(Task)method.Invoke(null,[package,storage,list,CancellationToken.None]);
            await t;return (IDisposable)t.GetType().GetProperty("Result").GetValue(t);
        }
        Expect(await Try(false)==null&&await Try(linked:true)==null&&await Try(waiting:true)==null&&await Try(uid:444)==null&&!File.Exists(target),"normal, linked, waiting, different");
        using(var mod=await Try()) Expect(mod!=null&&File.Exists(target),"attach");
        Expect(!File.Exists(target),"cleanup");
        File.WriteAllText(target,"foreign");
        Expect(await Try()==null&&File.ReadAllText(target)=="foreign","foreign file");
        Console.WriteLine("PASS real launcher attach, cleanup and foreign module guard");
    }
}
