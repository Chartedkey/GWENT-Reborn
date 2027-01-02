using System;
using System.IO;
using System.Collections.Generic;
using MelonLoader;
using UnityEngine;
using GwentUnity;
using GwentWebServiceClient.Services;
using Category = GwentWebServiceClient.DTO.ItemTemplate.ItemCategory;
using State = GwentWebServiceClient.Services.UserItem.ItemState;
[assembly: MelonInfo(typeof(KegGold), "RebornKegGold", "0.3.0", "GWENT Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

public sealed class KegGold : MelonMod
{
    const ulong First = 4000000000000000UL, End = First + 1000000000UL;
    ulong legacy;
    bool active, server, logged;
    float next;
    static void Log(string value)
    {
        try { MelonLogger.Msg("[KegVisual] " + value); } catch (Exception) {}
    }
    public override void OnInitializeMelon()
    {
        try {
            string key = Environment.GetEnvironmentVariable("REBORN_KEG_VISUAL");
            bool port = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_HTTP"));
            bool token = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN"));
            server = key == "server" && port && token;
            if (!server) {
                string folder = Environment.GetEnvironmentVariable("GWENT_GAMES_DIR");
                ulong uid;
                if (port || token || !ulong.TryParse(key,out uid) || uid == 0 ||
                    string.IsNullOrEmpty(folder) || !Path.IsPathRooted(folder) ||
                    Path.GetFileName(folder.TrimEnd('/','\\')) != key) return;
                legacy = checked(uid + 3000000000UL);
            }
            active = true;
            Log("armed");
        } catch (Exception) { Disable(); }
    }

    void Disable() { active = false; Log("fallback"); }

    internal static bool IsNext(List<UserItem> items, bool server, ulong legacy)
    {
        if (items == null) return false;
        UserItem first = null;
        foreach (var item in items) {
            if (item == null || item.State == State.Opened) return false;
            if (first == null && item.State == State.New) first = item;
        }
        if (first == null) return false;
        return server ? first.Id >= First && first.Id < End : legacy != 0 && first.Id == legacy;
    }

    UIShopOpenKegPanel panel;
    public override void OnUpdate()
    {
        if (!active || Time.unscaledTime < next) return;
        try {
            next = Time.unscaledTime + .2f;
            panel = UnityEngine.Object.FindObjectOfType<UIShopOpenKegPanel>();
        } catch (Exception) { Disable(); }
    }

    public override void OnGUI()
    {
        if (!active || panel == null) return;
        try {
            if (Event.current.type != EventType.Repaint || !panel.gameObject.activeInHierarchy) return;
            var inventory = InventoryManager.Instance;
            if (inventory == null || !IsNext(inventory.GetUserItems(Category.CardPack),server,legacy)) {
                if (logged) Log("restored");
                logged=false;
                return;
            }
            int size = Math.Max(14,Math.Min(32,Screen.height / 46));
            var style = new GUIStyle(GUI.skin.box);
            style.alignment = TextAnchor.MiddleCenter;
            style.fontSize = size;
            style.normal.textColor = new Color(1f,.83f,.38f,1);
            float width = Math.Min(Screen.width-20, size*27);
            GUI.Box(new Rect((Screen.width-width)/2,Screen.height*.12f,width,3.2f*size),
                    "ЗОЛОТАЯ БОЧКА\n5 анимированных карт",style);
            if (!logged) { Log("caption"); logged = true; }
        } catch (Exception) { Disable(); }
    }
}
