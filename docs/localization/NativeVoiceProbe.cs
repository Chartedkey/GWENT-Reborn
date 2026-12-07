using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using GwentGameplay;
using GwentUnity.Audio;
using HarmonyLib;
using MelonLoader;

[assembly: MelonInfo(typeof(RebornVoice.NativeVoiceProbe), "Reborn Voice Pilot", "0.1.0", "GWENT: Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

namespace RebornVoice
{
    // Private experiment. Never included in the portable distribution.
    public sealed class NativeVoiceProbe : MelonPlugin
    {
        private const string CardVoicePath = "Audio/Converted/HighEnd/Battlecries/en-us/";
        private const int MaxFile = 1024 * 1024;
        private const int MaxLines = 32;
        private const int MaxPack = 8 * 1024 * 1024;
        private static volatile Dictionary<string, AudioDataWrapper> clips;
        [ThreadStatic] private static int currentCard;
        private static readonly HashSet<int> pilotCards = new HashSet<int>
            {112101, 131101, 142103, 162101, 200159, 200162, 200165, 200169};
        private static readonly HashSet<string> allowed = new HashSet<string>(StringComparer.Ordinal)
        {
            "CIRI_CIRILLA_01040512", "CIRI_CIRILLA_01040548", "CIRI_Q111_00536478", "CIRI_Q310_00579530",
            "ERDN_EREDIN_01040754", "ERDN_EREDIN_01040841", "ERDN_Q501_00534051",
            "VO_IORW_100241_4474", "VO_IORW_101048_0181", "VO_IORW_101064_0046", "VO_IORW_102216_0006",
            "LETO_LETHO_01038588", "LETO_Q403_00319901", "LETO_SQ102_00590678", "LETO_SQ102_00593857",
            "SAY.Battlecries.193", "SAY.Battlecries.194", "SAY.Battlecries.195",
            "SAY.Battlecries.236", "SAY.Battlecries.237", "SAY.Battlecries.238",
            "SAY.Battlecries.130", "SAY.Battlecries.131", "SAY.Battlecries.132",
            "RADV_MQ3035_01064716", "RADV_MQ3035_01064777", "RADV_MQ3035_01064783",
            "RADV_Q302_00512777", "RADV_RADOVID_01040720"
        };

        public override void OnApplicationStarted()
        {
            var folder = Environment.GetEnvironmentVariable("REBORN_VOICE_PROBE_DIR");
            if (string.IsNullOrEmpty(folder) || folder.Length < 3 || folder[1] != ':' || !Path.IsPathRooted(folder)) return;
            try
            {
                var method = AccessTools.DeclaredMethod(typeof(VoiceStreamer), "GetStreamAudioData",
                    new[] {typeof(string), typeof(bool)});
                var prefix = AccessTools.DeclaredMethod(typeof(NativeVoiceProbe), "UseLocalVoice");
                var trigger = AccessTools.DeclaredMethod(typeof(CardVoiceManager), "TriggerVoiceover", new[] {typeof(Card)});
                var enter = AccessTools.DeclaredMethod(typeof(NativeVoiceProbe), "EnterCard");
                var exit = AccessTools.DeclaredMethod(typeof(NativeVoiceProbe), "ExitCard");
                if (method == null || prefix == null || trigger == null || enter == null || exit == null) return;
                var harmony = new HarmonyLib.Harmony("gwent.reborn.private.voice.pilot");
                harmony.Patch(method, prefix: new HarmonyMethod(prefix));
                harmony.Patch(trigger, prefix: new HarmonyMethod(enter), finalizer: new HarmonyMethod(exit));
                ThreadPool.QueueUserWorkItem(_ => Preload(folder));
            }
            catch (Exception error) { LoggerInstance.Warning("Pilot unavailable: " + error.GetType().Name); }
        }

        private void Preload(string folder)
        {
            var loaded = new Dictionary<string, AudioDataWrapper>(StringComparer.Ordinal);
            try
            {
                folder = Path.GetFullPath(folder);
                if (new DriveInfo(Path.GetPathRoot(folder)).DriveType != DriveType.Fixed) return;
                for (var directory = new DirectoryInfo(folder); directory != null; directory = directory.Parent)
                    if ((directory.Attributes & FileAttributes.ReparsePoint) != 0) return;
                var manifest = new FileInfo(Path.Combine(folder, "SHA256SUMS"));
                if (!manifest.Exists || manifest.Length > 8192 ||
                    (manifest.Attributes & FileAttributes.ReparsePoint) != 0) return;
                var lines = File.ReadAllLines(manifest.FullName);
                if (lines.Length > MaxLines) return;
                var total = 0;
                using (var sha = SHA256.Create())
                {
                    foreach (var line in lines)
                    {
                        if (line.Length < 71 || line.Substring(64,2) != "  " ||
                            !line.EndsWith(".wem", StringComparison.Ordinal)) continue;
                        var key = line.Substring(66, line.Length - 70);
                        if (!allowed.Contains(key) || loaded.ContainsKey(key)) continue;
                        var file = new FileInfo(Path.Combine(folder,key+".wem"));
                        if (!file.Exists || file.Length <= 0 || file.Length > MaxFile ||
                            (file.Attributes & FileAttributes.ReparsePoint) != 0) continue;
                        var data = File.ReadAllBytes(file.FullName);
                        if (data.Length > MaxPack - total || !NativeVoiceFormat.IsValid(data)) continue;
                        var actual = BitConverter.ToString(sha.ComputeHash(data)).Replace("-","");
                        if (!actual.Equals(line.Substring(0,64),StringComparison.OrdinalIgnoreCase)) continue;
                        var address = Marshal.AllocHGlobal(data.Length);
                        Marshal.Copy(data,0,address,data.Length);
                        // Wwise may retain these buffers after PostEvent. The pilot owns them
                        // for the process lifetime, independently of the game's audio cache.
                        loaded.Add(key,new AudioDataWrapper {DataPointer=address,
                            DataSize=(uint)data.Length,DisposeAfterUse=false,Data=data});
                        total += data.Length;
                    }
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (ArgumentException) { }
            clips = loaded;
            LoggerInstance.Msg("Native pilot cached " + loaded.Count + " candidate clips.");
        }

        private static void EnterCard(Card card, out int __state)
        {
            __state = currentCard;
            currentCard = card == null ? 0 : card.Template.Id;
        }

        private static Exception ExitCard(Exception __exception, int __state)
        {
            currentCard = __state;
            return __exception;
        }

        private static bool UseLocalVoice(string key, ref AudioDataWrapper __result)
        {
            var ready = clips;
            if (ready == null || !pilotCards.Contains(currentCard) || key == null ||
                !key.StartsWith(CardVoicePath,StringComparison.OrdinalIgnoreCase)) return true;
            AudioDataWrapper clip;
            if (!ready.TryGetValue(key.Substring(CardVoicePath.Length),out clip)) return true;
            __result = clip;
            return false; // The caller still posts exactly one original Wwise event.
        }

    }
}
