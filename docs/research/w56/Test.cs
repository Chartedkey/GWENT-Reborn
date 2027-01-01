// Standalone selection test against an existing local 0.9.24.3.432 client. No Unity instance or network.
using System;
using System.IO;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.Serialization;
using GwentUnity;
using GwentWebServiceClient.DTO;
using GwentWebServiceClient.Services;
using Category = GwentWebServiceClient.DTO.ItemTemplate.ItemCategory;
using State = GwentWebServiceClient.Services.UserItem.ItemState;
class Probe {
    const BindingFlags Flags = BindingFlags.Instance | BindingFlags.NonPublic;
    static T Blank<T>() => (T)FormatterServices.GetUninitializedObject(typeof(T));
    static void Set(object target,string key,object value) =>
        target.GetType().GetField(key,Flags).SetValue(target,value);
    static UserItem Item(ulong id, bool premium, State state, Category category=Category.CardPack) =>
        new UserItem {
            Id=id,State=state,ItemDefinition=new ItemDefinition {
                Id=1,ItemTemplate=new ItemTemplate(null){Id=1,Category=category,Consumable=true},
                Parameters=new ItemDefinitionParameters { ChoosableCount=1, NonChoosableCount=4,
                    Restrictions=new ItemDefinitionParameters.ChoosableRestrictions { Premium=premium } }
            }
        };
    static void Check(string name,UserItem expected,params UserItem[] list) {
        CheckBatches(name,expected,list);
    }
    static void CheckBatches(string name,UserItem expected,params UserItem[][] batches) {
        var inv=Blank<InventoryManager>();
        Set(inv,"m_UserItems",new Dictionary<Category,List<UserItem>>());
        foreach(var list in batches)
            typeof(InventoryManager).GetMethod("AddItems",Flags).Invoke(inv,new object[]{new List<UserItem>(list)});
        var pack=Blank<AppCMOpenPack>();
        var fresh=Blank<AppCardPackOpenPackState>();
        var resume=Blank<AppCardPackRetrievePackState>();
        Set(pack,"m_InventoryManager",inv);
        Set(pack,"m_OpenCardPackState",fresh);
        Set(pack,"m_RetrieveCardPackState",resume);
        try {
            typeof(AppCMOpenPack).GetMethod("OpenCardPack",Flags).Invoke(pack,null);
        } catch(TargetInvocationException ex) when (ex.InnerException is NullReferenceException &&
                 ex.InnerException.TargetSite.Name=="TransitionTo" &&
                 ex.InnerException.TargetSite.DeclaringType.FullName=="GwentUnity.FiniteStateMachineApplicationExtensions") {
            // No state machine in this process. Verify both assignments before transition.
        }
        if (typeof(AppCMOpenPack).GetField("m_ConsumedItem",Flags).GetValue(pack)!=expected ||
            fresh.UserItemToOpen!=(expected.State==State.New ? expected:null) ||
            resume.UserItem!=(expected.State==State.Opened ? expected:null))
            throw new Exception("Wrong item: "+name);
        Console.WriteLine($"PASS {name} item={expected.Id} {expected.State}");
    }
    [MethodImpl(MethodImplOptions.NoInlining)]
    static void Test() {
        var regular=Item(1001,false,State.New);
        var reward=Item(1002,true,State.New);
        var pending=Item(1003,true,State.Opened);
        var other=Item(1004,false,State.Opened);
        Check("reward only",reward,reward);
        Check("regular first",regular,regular,reward);
        Check("reward first",reward,reward,regular);
        Check("resume reward",pending,regular,pending);
        Check("resume regular",other,reward,other);
        CheckBatches("new reward appended",regular,new[]{regular},new[]{reward});
        CheckBatches("resending reversed batch",regular,new[]{regular,reward},new[]{reward,regular});
        Check("new behind seen",reward,Item(1006,false,State.Seen),reward);
        Check("season category separate",regular,Item(1005,true,State.New,Category.SpringCardPack),regular);
    }
    static void Main() {
        Test();
    }
}
