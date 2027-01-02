using System;
using System.IO;
using System.Reflection;
using GwentUnity;
using GwentVisuals;
using HarmonyLib;
using MelonLoader;
using Newtonsoft.Json.Linq;
using UnityEngine;

[assembly: MelonInfo(typeof(RebornOffline.Client),"RebornOffline","0.1.0","GWENT Reborn")]
[assembly: MelonGame("CDProjektRED","Gwent")]

namespace RebornOffline {
    public sealed partial class Client : MelonMod {
        static bool installed, inMenu, lastMenu;
        internal static bool Allowed(string uid, string folder, string port, string token) {
            ulong id;
            return String.IsNullOrEmpty(port) && String.IsNullOrEmpty(token)
                && ulong.TryParse(uid,out id) && id > 0 && id.ToString() == uid
                && !String.IsNullOrEmpty(folder) && Path.IsPathRooted(folder)
                && Path.GetFileName(folder.TrimEnd('/','\\')) == uid;
        }
        public override void OnInitializeMelon() {
            try {
                var uid = Environment.GetEnvironmentVariable("REBORN_OFFLINE_PANEL");
                if (!Allowed(uid,Environment.GetEnvironmentVariable("GWENT_GAMES_DIR"),
                    Environment.GetEnvironmentVariable("REBORN_LAN_HTTP"),
                    Environment.GetEnvironmentVariable("REBORN_LAN_LOCAL_TOKEN"))) return;
                schedule=JObject.Parse(Plan.Json);
                schedule["account"]=uid;
                var h=new HarmonyLib.Harmony("com.chartedkey.reborn.offline");
                Patch(h,typeof(AppMainMenuStateV2),"PrepareState",null,"Entered");
                Patch(h,typeof(AppMainMenuStateV2),"OnLeaveState","Left",null);
                InstallDaily();
                installed=true;
                MelonLogger.Msg("[OfflinePanel] ready");
            } catch (Exception) { DisablePanel(); }
        }
        static void Patch(HarmonyLib.Harmony h, Type type, string name, string before, string after) {
            var target=AccessTools.DeclaredMethod(type,name);
            if (ReferenceEquals(target,null)) throw new MissingMethodException();
            h.Patch(target,before==null?null:new HarmonyMethod(AccessTools.DeclaredMethod(typeof(Client),before)),
                after==null?null:new HarmonyMethod(AccessTools.DeclaredMethod(typeof(Client),after)));
        }
        static void Entered(){ inMenu=true; lastMenu=false; }
        static void Left(){ inMenu=false; lastMenu=false; visible=false; bar.Hide(); refreshes=0; }
        public override void OnUpdate(){
            if(!installed || disabled || !inMenu) return;
            ProgressUpdate(true);
            // Keep the first refresh armed while the profile manager starts up.
            lastMenu = lastLevel != 0;
        }
    }
}
