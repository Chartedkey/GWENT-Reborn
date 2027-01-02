// Exercise the same cosmetic code without a renderer. These stubs never ship.
namespace MelonLoader {
 public class MelonInfoAttribute:Attribute { public MelonInfoAttribute(Type t,string n,string v,string a){} }
 public class MelonGameAttribute:Attribute {public MelonGameAttribute(string a,string b){}}
 public class MelonMod { public virtual void OnInitializeMelon(){} public virtual void OnApplicationQuit(){} public virtual void OnGUI(){} public virtual void OnUpdate(){} }
 public static class MelonLogger { public static void Msg(string value){} }
}
namespace GwentWebServiceClient.DTO {public class ItemTemplate { public enum ItemCategory{CardPack} }}
namespace GwentWebServiceClient.Services {public class UserItem{public enum ItemState{New,Other,Opened} public ulong Id;public ItemState State;}}
namespace GwentUnity {
 using GwentWebServiceClient.Services;
 public class InventoryManager {
  public static InventoryManager Instance=new();
  public List<UserItem> Items;
  public List<UserItem> GetUserItems(GwentWebServiceClient.DTO.ItemTemplate.ItemCategory c)=>Items;
 }
}
public class UIShopOpenKegPanel { public bool activeInHierarchy=true; public UIShopOpenKegPanel gameObject=>this; }
namespace UnityEngine {
 public class Object {public static UIShopOpenKegPanel Panel=new(); public static T FindObjectOfType<T>()=>(T)(object)Panel;}
 public struct Color{public Color(float r,float g,float b,float a){} }
 public class Time{ public static float unscaledTime; }
 public enum EventType{Repaint}
 public class Event{public static Event current=new();public EventType type;}
 public enum TextAnchor{MiddleCenter}
 public class GUIStyle{ public GUIStyle(object x){} public TextAnchor alignment;public int fontSize;public GUIStyle normal=>this;public Color textColor;}
 public class Screen{public static int height=1080,width=1920;}
 public struct Rect{public Rect(float x,float y,float w,float h){} }
 public class GUI{public static GUI skin=new();public object box;public static int Labels; public static void Box(Rect r,string value,GUIStyle style){ Labels++; } }
}
