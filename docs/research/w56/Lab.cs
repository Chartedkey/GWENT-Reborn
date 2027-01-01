using System;
using GwentUnity;
using GwentGameplay;
using GwentWebServiceClient.DTO;
using GwentWebServiceClient.Services;
using Newtonsoft.Json;
using System.Reflection;
using System.Runtime.Serialization;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using State = GwentWebServiceClient.Services.UserItem.ItemState;
using Category = GwentWebServiceClient.DTO.ItemTemplate.ItemCategory;
class Lab {
    const BindingFlags Flags = BindingFlags.Instance | BindingFlags.NonPublic;
    static T Blank<T>() => (T)FormatterServices.GetUninitializedObject(typeof(T));
    static void Set(object target,string key,object value) =>
        target.GetType().GetField(key,Flags).SetValue(target,value);
    static void Require(bool ok, string step) {
        if (!ok) throw new InvalidDataException(step);
    }
    static T Read<T>() => JsonConvert.DeserializeObject<T>(Console.ReadLine());
    static void Reply(object obj) {
        Console.WriteLine(JsonConvert.SerializeObject(obj));
        Console.Out.Flush();
    }
    static void CheckCards(AppCMOpenPack pack, List<CardPack.ReceivedCard> cards) {
        var valid = typeof(AppCMOpenPack).GetMethod("CheckIfCardsAreValid",Flags);
        Require((bool)valid.Invoke(pack,new object[]{cards}),"Client validity check failed");
        var make = typeof(AppCMOpenPack).GetMethod("GenerateCardInstance",Flags);
        foreach (var offered in cards) {
            var card = (Card)make.Invoke(pack,new object[]{offered.Id});
            Require(!offered.IsHidden && card.Definition.IsPremium == (offered.Id%100==1) &&
                    card.Definition.TemplateId == (int)(offered.Id/100), "Wrong card instance");
        }
    }
    static void Main(string[] args) {
        var output = Console.Out;
        Console.SetOut(Console.Error);
        var assets = new GwentHost.ClientAssets(args[0]);
        RedTools.GwentSettings.Initialize(assets);
        GameSharedData.Create(assets, new RedLogger.ConsoleLogger());
        var pack=Blank<AppCMOpenPack>();
        Console.SetOut(output);
        if (args[1]=="pool") {
            var pool = Read<List<CardPack.ReceivedCard>>();
            CheckCards(pack,pool);
            Reply(pool.Count);
            return;
        }
        var index = int.Parse(args[1]);
        var inv=Blank<InventoryManager>();
        Set(inv,"m_UserItems",new Dictionary<Category,List<UserItem>>());
        var items=Read<GOGItemCollection<UserItem>>().Items;
        typeof(InventoryManager).GetMethod("AddItems",Flags).Invoke(inv,new object[]{items});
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
        var selected=(UserItem)typeof(AppCMOpenPack).GetField("m_ConsumedItem",Flags).GetValue(pack);
        bool recovering=selected.State==State.Opened;
        Require(recovering ? resume.UserItem==selected && fresh.UserItemToOpen==null :
                fresh.UserItemToOpen==selected && resume.UserItem==null, "State selection");
        Reply(new { item=selected.Id, resume=recovering });
        CardPack opened=null;
        inv.RetriveUserCardPack = p => opened=p;
        if (recovering) {
            var saved=Read<GOGItemCollection<CardPack>>();
            typeof(InventoryManager).GetMethod("OnCardPackRetrieved",Flags,null,
                new Type[]{typeof(GOGItemCollection<CardPack>)},null).Invoke(inv,new object[]{saved});
        } else {
            var consumed=Read<CardPackId>();
            Require(consumed.Id>0,"Missing pack ID");
            Reply(consumed.Id);
            var contents=Read<CardPack>();
            Require(contents.Id==consumed.Id,"Mismatched pack ID");
            typeof(InventoryManager).GetMethod("OnCardPackRetrieved",Flags,null,
                new Type[]{typeof(CardPack)},null).Invoke(inv,new object[]{contents});
        }
        Require(opened!=null && opened.NonChoosableCards.Count==4 && opened.ChoosableCards.Count==3,"Contents");
        CheckCards(pack,opened.NonChoosableCards);
        CheckCards(pack,opened.ChoosableCards);
        var ids=opened.NonChoosableCards.Concat(opened.ChoosableCards).Select(x=>x.Id).ToArray();
        Reply(ids);
        if(index==-1) return; // Simulate closing before the fifth card.
        Require(index>=0 && index<3,"Invalid choice");
        Reply(new ChosenCards{ChosenCardIndex=index});
        List<UserCard> received=null;
        inv.CardChosen = list=>received=list;
        var response=Read<GOGItemCollection<UserCard>>();
        typeof(InventoryManager).GetMethod("OnSelectedCardSuccess",Flags).Invoke(inv,new object[]{response});
        Require(received!=null && received.Count==5 &&
                received.Select(c=>c.Id).Distinct().Count()==5, "Collection instances");
        for (int i=0;i<5;i++) {
            var d=received[i].CardDefinition;
            ulong expected=ids[i==4 ? 4+index : i];
            Require(d.Premium==(expected%100==1) && d.Id==expected, "Wrong card credited");
        }
        inv.RemoveItem(selected);
        Require(inv.GetUserItems(Category.CardPack).Count==items.Count-1, "Inventory removal");
        Reply(received.Select(c=>c.Id).ToArray());
    }
}
