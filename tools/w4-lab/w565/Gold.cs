// Optional cosmetic overlay for the Windows offline laboratory only.
using System;
using System.IO;
using System.Collections.Generic;
using MelonLoader;
using UnityEngine;
using GwentUnity;
using GwentWebServiceClient.Services;
using Category = GwentWebServiceClient.DTO.ItemTemplate.ItemCategory;
using State = GwentWebServiceClient.Services.UserItem.ItemState;
[assembly: MelonInfo(typeof(KegGold), "RebornKegGold", "0.2.0", "GWENT Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

public sealed class KegGold : MelonMod
{
    ulong reward;
    float next;
    bool active, showing, caption, opening, captionLogged, missingShop;
    TrollAnimationController shop;
    readonly List<Renderer> changed = new List<Renderer>();

    static void Log(string value)
    {
        try { MelonLogger.Msg("[KegVisual] " + value); } catch (Exception) {}
    }
    public override void OnInitializeMelon()
    {
        try {
            string key = Environment.GetEnvironmentVariable("REBORN_KEG_VISUAL");
            string folder = Environment.GetEnvironmentVariable("GWENT_GAMES_DIR");
            ulong uid;
            if (string.IsNullOrEmpty(key) || !ulong.TryParse(key,out uid) || uid == 0 ||
                !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP")) ||
                !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN")) ||
                string.IsNullOrEmpty(folder) || !Path.IsPathRooted(folder) ||
                Path.GetFileName(folder.TrimEnd('/','\\')) != key) { Log("gate_denied"); return; }
            reward = checked(uid + 3000000000UL);
            active = true;
            Log("armed");
        } catch (Exception) { Disable(); }
    }

    // Same priority as AppCMOpenPack. Never infer type from card rarity, name or stock count.
    internal static bool IsNext(List<UserItem> items, ulong id)
    {
        if (items == null || id == 0) return false;
        UserItem first = null;
        foreach (var item in items) {
            if (item == null || item.State == State.Opened) return false;
            if (first == null && item.State == State.New) first = item;
        }
        return first != null && first.Id == id;
    }

    // A resumed opening must never arm the overlay. Follow only the same item
    // observed as New in this shop, until the client removes it after selection.
    static bool StillOpening(List<UserItem> items, ulong id)
    {
        if (items == null) return false;
        bool found = false;
        foreach (var item in items) {
            if (item == null) return false;
            if (item.State != State.Opened) continue;
            if (item.Id != id || found) return false;
            found = true;
        }
        return found;
    }

    void Clear()
    {
        caption = opening = false;
        foreach (var r in changed)
            try { if (r != null) r.SetPropertyBlock(null); } catch (Exception) {}
        changed.Clear();
        if (showing) Log("restored");
        showing = false;
    }
    void Disable() { active = false; Clear(); Log("fallback"); }
    public override void OnApplicationQuit() { Clear(); }

    // Only on renderers owned by this shop. Never instantiate or edit a shared material.
    bool Tint(Renderer r, string expected, string property, Color color)
    {
        if (r == null) return false;
        var mat = r.sharedMaterial;
        if (mat == null || mat.name != expected || !mat.HasProperty(property)) return false;
        var block = new MaterialPropertyBlock();
        r.GetPropertyBlock(block);
        if (!block.isEmpty) return false;
        block.SetColor(property,color);
        changed.Add(r);
        r.SetPropertyBlock(block);
        return true;
    }

    void Apply()
    {
        var gold = new Color(2.3f,1.65f,.20f,1f);
        foreach (var path in new [] {
            "Troll_Loop_01/Troll_Idle_Mesh_GRP/Troll_Barrel",
            "Troll_Crush_19_36/Troll_Crush_Mesh_GRP/barrel/barrel 1",
            "Troll_Crush_36_45/Troll_Idle_Mesh_GRP/Troll_Barrel" }) {
            var node = shop.transform.Find(path);
            if (node == null || !Tint(node.GetComponent<SkinnedMeshRenderer>(),"troll_barrel","_Color",gold)) {
                Clear(); Log("label_only"); return;
            }
        }
        foreach (var r in shop.GetComponentsInChildren<ParticleSystemRenderer>(true)) {
            var warm = new Color(.86f,.55f,.13f,.5f);
            if (!Tint(r,"KegCharge","__TintColor",warm) &&
                !Tint(r,"TrollSplinterMat","_TintColor",warm))
                Tint(r,"KegOpeningExplosion","_RimCol",new Color(1,.62f,.09f,1));
        }
        Log(changed.Count > 3 ? "gold_fx" : "gold");
    }

    public override void OnUpdate()
    {
        if (!active) return;
        try {
            if (Time.unscaledTime < next) return;
            next = Time.unscaledTime + (shop == null ? .25f : .10f);
            if (shop == null || !shop.gameObject.activeInHierarchy) {
                if (showing) Clear();
                shop = UnityEngine.Object.FindObjectOfType<TrollAnimationController>();
            }
            if (shop != null) next = Time.unscaledTime + .10f;
            else if (UnityEngine.Object.FindObjectOfType<UIShopOpenKegPanel>() == null) { caption = false; return; }
            var inventory = InventoryManager.Instance;
            var items = inventory == null ? null : inventory.GetUserItems(Category.CardPack);
            if (showing && StillOpening(items,reward)) {
                if (!opening) Log("opening");
                opening = true;
                caption = false;
                return;
            }
            if (!IsNext(items,reward)) { Clear(); return; }
            opening = false;
            if (!showing && shop != null) { Apply(); showing = true; }
            caption = UnityEngine.Object.FindObjectOfType<UIShopOpenKegPanel>() != null;
            if (caption && shop == null && !missingShop) { Log("no_shop"); missingShop = true; }
        } catch (Exception) { Disable(); }
    }

    public override void OnGUI()
    {
        if (!active || !caption) return;
        try {
            if (Event.current.type != EventType.Repaint) return;
            int size = Math.Max(14,Math.Min(32,Screen.height / 46));
            var style = new GUIStyle(GUI.skin.box);
            style.alignment = TextAnchor.MiddleCenter;
            style.fontSize = size;
            style.normal.textColor = new Color(1f,.83f,.38f,1);
            float width = Math.Min(Screen.width-20, size*27);
            GUI.Box(new Rect((Screen.width-width)/2,Screen.height*.12f,width,3.2f*size),
                    "ЗОЛОТАЯ БОЧКА\n5 анимированных карт",style);
            if (!captionLogged) { Log("caption"); captionLogged = true; }
        } catch (Exception) { Disable(); }
    }
}
