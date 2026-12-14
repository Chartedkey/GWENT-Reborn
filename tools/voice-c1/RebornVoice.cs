using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Reflection.Emit;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using GwentGameplay;
using GwentUnity.Audio;
using HarmonyLib;
using MelonLoader;
using UnityEngine;

[assembly: MelonInfo(typeof(RebornVoice.VoicePilot), "RebornVoice C.1", "0.1.1", "GWENT: Reborn")]
[assembly: MelonGame("CDProjektRED", "Gwent")]

namespace RebornVoice
{
    public sealed class VoicePilot : MelonPlugin
    {
        private const string PatchId = "com.chartedkey.gwent-reborn.voice-c1";
        private static MethodInfo nativeRead;
        private static MethodInfo nativePost;
        private HarmonyLib.Harmony harmony;
        private MethodInfo patchedMethod;

        private sealed class Cache
        {
            internal AudioDataWrapper English;
            internal AudioDataWrapper Russian;
        }

        private sealed class Call
        {
            internal int Id;
            internal string Key;
            internal string Source;
            internal AudioDataWrapper Selected;
            internal AudioDataWrapper English;
        }

        private static volatile Cache cache;
        [ThreadStatic] private static Call current;
        private static int nextId;

        public override void OnApplicationStarted()
        {
            string requested = Environment.GetEnvironmentVariable("REBORN_VOICE_C11_MODE");
            if (requested != "en-wem" && requested != "ru-pcm") return;
            string directory;
            string mode;
            try
            {
                directory = Environment.GetEnvironmentVariable("REBORN_VOICE_C11_PACK");
                if (string.IsNullOrEmpty(directory))
                {
                    string client = Path.GetDirectoryName(Application.dataPath);
                    if (string.IsNullOrEmpty(client)) return;
                    directory = Path.Combine(Path.Combine(client, "Plugins"), "RebornVoice.C1");
                }
                if (directory.Length < 3 || directory[1] != ':' || !Path.IsPathRooted(directory))
                    return;
                if (!Directory.Exists(directory)) return;
                RequireLocalPack(directory);
                var marker = new FileInfo(Path.Combine(directory, "MODE"));
                if (!ReadableLocalFile(marker, 16)) return;
                mode = File.ReadAllText(marker.FullName).Trim();
                if (mode != requested) return;
            }
            catch (Exception error)
            {
                Write("unavailable reason=" + error.GetType().Name);
                return;
            }

            if (harmony != null) return;
            harmony = new HarmonyLib.Harmony(PatchId);
            MethodInfo original = null;
            try
            {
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
                ThreadPool.QueueUserWorkItem(_ => Preload(directory, mode));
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
                Write("unavailable reason=" + error.GetType().Name);
            }
        }

        public override void OnApplicationQuit()
        {
            if (ReferenceEquals(patchedMethod, null)) return;
            try { harmony.Unpatch(patchedMethod, HarmonyPatchType.All, PatchId); }
            catch (Exception error) { Write("unavailable reason=" + error.GetType().Name); }
            patchedMethod = null;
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
            code[post].operand = AccessTools.DeclaredMethod(typeof(VoicePilot), "Post");
            return code;
        }

        private static void Enter(Card __0, out Call __state)
        {
            __state = current;
            current = __0 != null && __0.Template.Id == PilotPolicy.Card
                ? new Call { Id = Interlocked.Increment(ref nextId) } : null;
        }

        private static Exception Exit(Exception __exception, Call __state)
        {
            current = __state;
            return __exception;
        }

        private static AudioDataWrapper Read(VoiceStreamer streamer, string path, bool loadIfMissing)
        {
            var call = current;
            if (call != null)
            {
                call.Key = path == null ? "" : path.Substring(path.LastIndexOf('/') + 1);
                call.Source = "native_en";
                var ready = cache;
                if (ready != null && ready.English != null && PilotPolicy.Matches(path))
                {
                    call.English = ready.English;
                    call.Selected = ready.Russian ?? ready.English;
                    call.Source = ready.Russian == null ? "en_cache" : "ru_pcm";
                    return call.Selected;
                }
            }

            var native = streamer.GetStreamAudioData(path, loadIfMissing);
            if (call != null && native == null)
                Write("decision request=" + call.Id + " key=" + call.Key + " source=native_en result=not_available");
            return native;
        }

        private static uint Post(uint eventId, GameObject target, uint flags,
            AkCallbackManager.EventCallback callback, object cookie, uint count, AkExternalSourceInfo external)
        {
            var call = current;
            if (call == null)
                return AkSoundEngine.PostEvent(eventId, target, flags, callback, cookie, count, external);

            bool cached = call.Selected != null && external.pInMemory == call.Selected.DataPointer;
            bool russian = cached && call.Source == "ru_pcm";
            string source = cached ? call.Source : "native_en";
            if (russian && (count != 1 || external.idCodec != PilotPolicy.VorbisCodec))
            {
                external.pInMemory = call.English.DataPointer;
                external.uiMemorySize = call.English.DataSize;
                external.idCodec = PilotPolicy.VorbisCodec;
                source = "en_cache_fallback";
                russian = false;
            }
            uint codec = russian ? PilotPolicy.PcmCodec : external.idCodec;
            return PilotPolicy.Post(
                () => Submit(call, source, codec, eventId, target, flags, callback, cookie, count, external),
                russian ? (Func<uint>)(() =>
                {
                    external.pInMemory = call.English.DataPointer;
                    external.uiMemorySize = call.English.DataSize;
                    return Submit(call, "en_cache_fallback", PilotPolicy.VorbisCodec, eventId,
                        target, flags, callback, cookie, count, external);
                }) : null);
        }

        private static uint Submit(Call call, string source, uint codec, uint eventId, GameObject target, uint flags,
            AkCallbackManager.EventCallback callback, object cookie, uint count, AkExternalSourceInfo external)
        {
            string context = " request=" + call.Id + " key=" + call.Key + " source=" + source
                + " codec=" + codec + " event=" + eventId;
            external.idCodec = codec;
            try
            {
                uint id = AkSoundEngine.PostEvent(eventId, target, flags, (originalCookie, type, info) =>
                {
                    if (type == AkCallbackType.AK_EndOfEvent)
                    {
                        var completed = info as AkEventCallbackInfo;
                        Write("finished" + context + " playing_id=" + (completed == null ? 0u : completed.playingID));
                    }
                    if (callback != null) callback(originalCookie, type, info);
                }, cookie, count, external);
                Write("post" + context + " playing_id=" + id + " result=" + (id == 0 ? "rejected" : "accepted"));
                return id;
            }
            catch (Exception error)
            {
                Write("post" + context + " result=exception reason=" + error.GetType().Name);
                throw;
            }
        }

        private static void Preload(string directory, string mode)
        {
            try
            {
                string folder = Path.GetFullPath(directory);
                RequireLocalPack(folder);

                var manifest = new FileInfo(Path.Combine(folder, "SHA256SUMS"));
                if (!ReadableLocalFile(manifest, 1024))
                    throw new InvalidDataException("Invalid checksum manifest");
                string[] lines = File.ReadAllLines(manifest.FullName);
                if (lines.Length > 2) throw new InvalidDataException("Unexpected manifest entries");
                var ready = new Cache();
                byte[] en = ReadVerified(folder, lines, PilotPolicy.Key + ".en.wem", PilotPolicy.EnglishSha256);
                if (en == null || !NativeVoiceFormat.IsValid(en))
                    throw new InvalidDataException("Invalid original WEM");
                ready.English = PinForSession(en);

                if (mode == "ru-pcm")
                {
                    byte[] ru = ReadVerified(folder, lines, PilotPolicy.Key + ".ru.wav");
                    if (ru != null && PilotPolicy.IsPcm(ru)) ready.Russian = PinForSession(ru);
                }
                cache = ready;
                Write("cache_ready en_wem=1 ru_pcm=" + (ready.Russian == null ? 0 : 1));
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
            if (!ReadableLocalFile(file, PilotPolicy.MaxFile)) return null;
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

        private static void RequireLocalPack(string folder)
        {
            if (new DriveInfo(Path.GetPathRoot(folder)).DriveType != DriveType.Fixed)
                throw new IOException("Non-local drive");
            for (var parent = new DirectoryInfo(folder); parent != null; parent = parent.Parent)
                if ((parent.Attributes & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Linked pack directory");
        }

        private static bool ReadableLocalFile(FileInfo file, int maximum)
        {
            return file.Exists && file.Length > 0 && file.Length <= maximum
                && (file.Attributes & FileAttributes.ReparsePoint) == 0;
        }

        private static AudioDataWrapper PinForSession(byte[] audio)
        {
            var pointer = Marshal.AllocHGlobal(audio.Length);
            try
            {
                Marshal.Copy(audio, 0, pointer, audio.Length);
                // At most two immutable buffers. Wwise may still use them when
                // MelonLoader shuts down; process termination reclaims them.
                return new AudioDataWrapper { DataPointer = pointer, DataSize = (uint)audio.Length, DisposeAfterUse = false };
            }
            catch
            {
                Marshal.FreeHGlobal(pointer);
                throw;
            }
        }

        // MelonLogger can write to disk. Queue bounded lines for the next update;
        // never call it from the patched game method or the native callback.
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
            for (int i = 0; i < 8; ++i)
            {
                string line;
                lock (LogGate)
                {
                    if (Log.Count == 0) return;
                    line = Log.Dequeue();
                }
                LoggerInstance.Msg("[Voice C.1] " + line);
            }
        }
    }
}
