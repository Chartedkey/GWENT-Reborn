using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Reflection.Emit;
using GwentUnity;
using System.Security.Cryptography;
using System.Threading;
using GwentGameplay;
using GwentUnity.Audio;
using HarmonyLib;
using MelonLoader;
using UnityEngine;

[assembly: MelonInfo(typeof(RebornVoice.VoicePilot), "RebornVoice", "0.6.0", "GWENT: Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

namespace RebornVoice
{
    public sealed class VoicePilot : MelonPlugin
    {
        private const string PatchId = "com.chartedkey.gwent-reborn.voice-c2";
        private static MethodInfo nativeRead;
        private static MethodInfo nativePost;
        private HarmonyLib.Harmony harmony;
        private MethodInfo patchedMethod, requestMethod;

        private static volatile byte[][] cache;
        private static ClipCache clips;
        private static readonly WavePlayer player = new WavePlayer(Write);
        private static int mainThread;
        [ThreadStatic] private static int current;
        private static int nextId;
        private static PilotPolicy.Line[] catalog;
        private static string label = "[Voice C.2] ";

        public override void OnApplicationStarted()
        {
            string requested = Environment.GetEnvironmentVariable("REBORN_VOICE_C11_MODE");
            catalog = PilotPolicy.Select(requested);
            if (catalog == null) return;
            bool full = requested == "collection-ru";
            bool combined = full || requested == "starters-ru";
            if (requested == "leaders-ru") label = "[Voice C.3] ";
            if (combined) label = full ? "[Voice C.6] " : "[Voice C.4] ";
            string directory;
            string mode;
            try
            {
                directory = Environment.GetEnvironmentVariable("REBORN_VOICE_C11_PACK");
                if (string.IsNullOrEmpty(directory))
                {
                    string client = Path.GetDirectoryName(Application.dataPath);
                    if (string.IsNullOrEmpty(client)) return;
                    string name = full ? "RebornVoice.C5" : combined ? "RebornVoice.C4" : requested == "leaders-ru" ? "RebornVoice.C3" : "RebornVoice.C2";
                    directory = Path.Combine(Path.Combine(client, "Plugins"), name);
                }
                mode = LocalPack.ReadMode(directory);
                if (mode != requested) throw new InvalidDataException("Unexpected voice mode");
            }
            catch (Exception error)
            {
                Write("unavailable stage=pack reason=" + error.GetType().Name);
                return;
            }

            if (harmony != null) return;
            MethodInfo original = null;
            try
            {
                clips = combined ? ClipCache.Open(directory) : null;
                mainThread = Thread.CurrentThread.ManagedThreadId;
                harmony = new HarmonyLib.Harmony(PatchId);
                original = AccessTools.DeclaredMethod(typeof(CardVoiceManager),
                    "TriggerVoiceover", new[] { typeof(Card) });
                nativeRead = AccessTools.DeclaredMethod(typeof(VoiceStreamer),
                    "GetStreamAudioData", new[] { typeof(string), typeof(bool) });
                nativePost = AccessTools.DeclaredMethod(typeof(AkSoundEngine),
                    "PostEvent", new[] { typeof(uint), typeof(GameObject), typeof(uint),
                        typeof(AkCallbackManager.EventCallback), typeof(object), typeof(uint), typeof(AkExternalSourceInfo) });
                if (ReferenceEquals(original, null) || ReferenceEquals(nativeRead, null) ||
                    ReferenceEquals(nativePost, null))
                    throw new MissingMethodException("Original Wwise route does not match");
                harmony.Patch(original, Hook("Enter"), null, Hook("Rewrite"), Hook("Exit"), null);
                patchedMethod = original;
                if (!combined) ThreadPool.QueueUserWorkItem(_ => Preload(directory));
                if (full) PatchRequests();
                Write("installed mode=" + mode);
            }
            catch (Exception error)
            {
                try
                {
                    if (!ReferenceEquals(original, null)) harmony.Unpatch(original, HarmonyPatchType.All, PatchId);
                }
                catch (Exception) { }
                harmony = null;
                patchedMethod = null;
                Write("unavailable stage=hook reason=" + error.GetType().Name);
            }
        }

        private void PatchRequests()
        {
            try
            {
                requestMethod = AccessTools.DeclaredMethod(typeof(CardVoiceManager),
                    "HandleOnRequestAudio", new[] { typeof(CardViewSoundRequestInfo) });
                if (requestMethod == null) throw new MissingMethodException();
                harmony.Patch(requestMethod, Hook("EnterRequest"), null, Hook("Rewrite"), Hook("Exit"), null);
            }
            catch (Exception error)
            {
                UnpatchRequests();
                Write("unavailable stage=requests reason=" + error.GetType().Name);
            }
        }

        private void UnpatchRequests()
        {
            if (requestMethod == null) return;
            try { harmony.Unpatch(requestMethod, HarmonyPatchType.All, PatchId); }
            catch (Exception error) { Write("unavailable stage=quit reason=" + error.GetType().Name); }
            requestMethod = null;
        }

        public override void OnApplicationQuit()
        {
            player.Poll(true);
            clips = null;
            cache = null;
            if (ReferenceEquals(patchedMethod, null)) return;
            try { harmony.Unpatch(patchedMethod, HarmonyPatchType.All, PatchId); }
            catch (Exception error) { Write("unavailable stage=quit reason=" + error.GetType().Name); }
            patchedMethod = null;
            UnpatchRequests();
            harmony = null;
            OnUpdate();
        }

        private static HarmonyMethod Hook(string name)
        {
            return new HarmonyMethod(AccessTools.DeclaredMethod(typeof(VoicePilot), name));
        }

        private static IEnumerable<CodeInstruction> Rewrite(IEnumerable<CodeInstruction> instructions)
        {
            var code = new List<CodeInstruction>(instructions);
            int read = -1;
            int post = -1;
            for (int i = 0; i < code.Count; ++i)
            {
                var operand = code[i].operand as MethodInfo;
                if (code[i].opcode == OpCodes.Callvirt && nativeRead.Equals(operand))
                {
                    if (read >= 0) throw new InvalidOperationException("Multiple game voice reads");
                    read = i;
                }
                if (code[i].opcode == OpCodes.Call && nativePost.Equals(operand))
                {
                    if (post >= 0) throw new InvalidOperationException("Multiple game voice posts");
                    post = i;
                }
            }

            if (read < 0 || post <= read)
                throw new InvalidOperationException("Unexpected original card voice call sites");

            code[read].opcode = OpCodes.Call;
            code[read].operand = AccessTools.DeclaredMethod(typeof(VoicePilot), "Read");
            return code;
        }

        private static void Enter(Card __0, out int __state)
        {
            __state = current;
            int id = __0 == null ? 0 : __0.Template.Id;
            current = PilotPolicy.IsAmbush(id) ? 0 : id;
        }

        // This is the game's own request at versus display or reveal time.
        // Never infer a hidden card from the turn, placement or elapsed time.
        private static void EnterRequest(CardViewSoundRequestInfo __0, out int __state)
        {
            __state = current;
            current = 0;
            if (Thread.CurrentThread.ManagedThreadId != mainThread) return;
            var card = __0?.Source?.CardView?.Card;
            if (card == null) return;
            int id = card.Template.Id;
            if (__0.TriggerType == ECardAudioTriggerType.AmbushCardRevealed &&
                card.Visibility == ECardVisibility.Both && PilotPolicy.IsAmbush(id))
                current = id;
            else if (__0.TriggerType == ECardAudioTriggerType.CardPlacedOnBoard &&
                     PilotPolicy.IsLeader(id))
                current = id;
        }

        private static Exception Exit(Exception __exception, int __state)
        {
            current = __state;
            return __exception;
        }

        private static float Volume()
        {
            if (!Application.isFocused || !SettingsRegistry.IsSpawned) return 0f;
            var settings = SettingsRegistry.Instance;
            var mute = (AudioNodeWrapper)settings.GetNodeForKey(SettingsKey.MUTE);
            var voice = (AudioNodeWrapper)settings.GetNodeForKey(SettingsKey.VOICE);
            return mute.GetValueAsBool() ? 0f : voice.GetTrueLevel();
        }

        private static AudioDataWrapper Read(VoiceStreamer streamer, string path, bool loadIfMissing)
        {
            var native = streamer.GetStreamAudioData(path, loadIfMissing);
            if (current == 0 || native == null || Thread.CurrentThread.ManagedThreadId != mainThread)
                return native;
            var ready = cache;
            if (ready == null && clips == null) return native;
            int slot = PilotPolicy.Slot(catalog, current, path);
            if (slot < 0) return native;
            string request = " request=" + Interlocked.Increment(ref nextId) + " key=" + catalog[slot].Key;
            try
            {
                float gain = Volume();
                // Both routes skip their Wwise post on a null read. Only claim this
                // request after WinMM has queued it. Never replay a queued clip by timer.
                if (gain > 0)
                {
                    var wav = clips == null ? ready[slot] : clips.Get(catalog[slot]);
                    // WinMM has a single voice channel. Prefer the latest verified
                    // line instead of mixing English over a previous Russian line.
                    if (clips != null && wav != null && player.Active) player.Poll(true);
                    if (wav != null && player.Play(wav, gain, request)) return null;
                }
            }
            catch (Exception ex)
            {
                Write("unavailable" + request + " stage=play reason=" + ex.GetType().Name);
            }
            Write("decision" + request + " source=native_en_fallback");
            return native;
        }

        private static void Preload(string directory)
        {
            try
            {
                string folder = LocalPack.Require(directory);

                var manifest = new FileInfo(Path.Combine(folder, "SHA256SUMS"));
                if (!LocalPack.ReadableLocalFile(manifest, 8192))
                    throw new InvalidDataException("Invalid checksum manifest");
                string[] lines = File.ReadAllLines(manifest.FullName);
                if (lines.Length != catalog.Length) throw new InvalidDataException();
                var payload = new byte[lines.Length][];
                int total = 0;
                for (int i=0; i<payload.Length; ++i)
                {
                    byte[] ru = ReadVerified(folder, lines, catalog[i].Key+".ru.wav", catalog[i].Pin);
                    if (ru == null || !PilotPolicy.IsPcm(ru)) throw new InvalidDataException();
                    total += ru.Length;
                    if (total > PilotPolicy.MaxPack) throw new InvalidDataException();
                    payload[i] = ru;
                }
                cache = payload;
                Write("cache_ready ru_pcm=" + payload.Length);
            }
            catch (Exception error) { Write("cache_unavailable reason=" + error.GetType().Name); }
        }

        private static byte[] ReadVerified(string folder, string[] lines, string name, string expected = null)
        {
            string found = null;
            foreach (string line in lines)
            {
                if (line.Length != 66 + name.Length || line.Substring(64) != "  " + name) continue;
                if (found != null) return null;
                found = line.Substring(0, 64);
            }
            if (found == null || (expected != null && !string.Equals(found, expected, StringComparison.OrdinalIgnoreCase)))
                return null;

            var file = new FileInfo(Path.Combine(folder, name));
            if (!LocalPack.ReadableLocalFile(file, PilotPolicy.MaxFile)) return null;
            var bytes = new byte[(int)file.Length];
            using (var input = file.OpenRead())
            {
                int offset = 0;
                while (offset < bytes.Length)
                {
                    int read = input.Read(bytes, offset, bytes.Length - offset);
                    if (read == 0) return null;
                    offset += read;
                }
                if (input.ReadByte() != -1) return null;
            }
            using (var sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "");
                return string.Equals(found, actual, StringComparison.OrdinalIgnoreCase) ? bytes : null;
            }
        }

        private static readonly object LogGate = new object();
        private static readonly Queue<string> Log = new Queue<string>();
        private static int linesRemaining = 512;

        private static void Write(string line)
        {
            if (!Monitor.TryEnter(LogGate)) return;
            try
            {
                if (linesRemaining > 0 && Log.Count < 32)
                {
                    Log.Enqueue(line);
                    --linesRemaining;
                }
            }
            finally { Monitor.Exit(LogGate); }
        }

        public override void OnUpdate()
        {
            if (player.Active)
            {
                try { player.Poll(!(Volume() > 0)); }
                catch (Exception) { player.Poll(true); }
            }
            for (int i = 0; i < 8; ++i)
            {
                string line;
                lock (LogGate)
                {
                    if (Log.Count == 0) return;
                    line = Log.Dequeue();
                }
                LoggerInstance.Msg(label + line);
            }
        }
    }
}
