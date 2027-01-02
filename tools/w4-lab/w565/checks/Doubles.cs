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
public class UIShopOpenKegPanel{}
public class TrollAnimationController{
 public List<UnityEngine.SkinnedMeshRenderer> nodes;
 public UnityEngine.ParticleSystemRenderer[] particles;
 public bool activeInHierarchy=true;
 public TrollAnimationController gameObject=>this;
 public TrollAnimationController transform=>this;
 public void Reset(){
   nodes=[new(),new(),new()];
   particles=new string[] { "KegCharge","TrollSplinterMat","KegOpeningExplosion" }.Select(n=>new UnityEngine.ParticleSystemRenderer{sharedMaterial=new(){name=n}}).ToArray();
 }
 public UnityEngine.SkinnedMeshRenderer Find(string path)=>nodes.ElementAtOrDefault(path.Contains("Loop")?0:path.Contains("19_36")?1:2);
 public T[] GetComponentsInChildren<T>(bool inactive)=>(T[])(object)particles;
}
namespace UnityEngine {
 public class Object {public static TrollAnimationController Shop=new(); public static T FindObjectOfType<T>() where T:new()=>typeof(T)==typeof(TrollAnimationController)?(T)(object)Shop:new T();}
 public class Renderer{
  public Material sharedMaterial=new(){name="troll_barrel"};
  public bool occupied,tinted,fail;
  public void GetPropertyBlock(MaterialPropertyBlock b){b.isEmpty=!occupied;}
  public void SetPropertyBlock(MaterialPropertyBlock b){if(fail&&b!=null)throw new IOException();tinted=b!=null; occupied=false;}
 }
 public class SkinnedMeshRenderer:Renderer {public T GetComponent<T>()=>(T)(object)this;}
 public class ParticleSystemRenderer:Renderer {}
 public class Material{ public string name;public bool HasProperty(string name)=>true;}
 public class MaterialPropertyBlock{ public bool isEmpty;public void SetColor(string p,Color value){} }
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
