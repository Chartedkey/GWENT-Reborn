using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using Mono.Cecil;
using Mono.Cecil.Cil;
using RebornVoice;

internal static class Checks
{
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidDataException(message);
    }

    private static void Main(string[] args)
    {
        using var module = ModuleDefinition.ReadModule(Path.Combine(args[0], "Assembly-CSharp.dll"));
        foreach (var name in new[] { "TriggerVoiceover", "HandleOnRequestAudio" })
        {
            var route = module.GetType("GwentUnity.Audio.CardVoiceManager").Methods.Single(m => m.Name == name);
            var calls = route.Body.Instructions.Where(i => i.OpCode.Code is Code.Call or Code.Callvirt).ToArray();
            var read = calls.Single(i => i.Operand is MethodReference m && m.Name == "GetStreamAudioData");
            var post = calls.Single(i => i.Operand is MethodReference m && m.Name == "PostEvent");
            Require(read.OpCode.Code == Code.Callvirt &&
                ((MethodReference)read.Operand).FullName ==
                "GwentUnity.Audio.AudioDataWrapper GwentUnity.Audio.VoiceStreamer::GetStreamAudioData(System.String,System.Boolean)",
                "Unexpected native GetStreamAudioData call");
            Require(post.OpCode.Code == Code.Call && read.Offset < post.Offset &&
                ((MethodReference)post.Operand).FullName ==
                "System.UInt32 AkSoundEngine::PostEvent(System.UInt32,UnityEngine.GameObject,System.UInt32,AkCallbackManager/EventCallback,System.Object,System.UInt32,AkExternalSourceInfo)",
                "Unexpected native Wwise post");
            var usesOriginalCallback = route.Body.Instructions.Any(i => i.OpCode.Code == Code.Ldftn &&
                i.Operand is MethodReference m && m.Name == "OnCardVoiceoverFinished");
            Require(usesOriginalCallback, "Missing original Wwise callback");
            if (name == "HandleOnRequestAudio")
                Require(calls.Count(i => i.Operand is MethodReference m && m.Name == "OnFinished") == 1, "Request fallback");
            Console.WriteLine("PASS: native read, post and callback in " + name);
        }

        var legacy = PilotPolicy.Select("foltest-ru");
        var leaders = PilotPolicy.Select("leaders-ru");
        Require(legacy.Length == 3 && legacy.All(x => x.Card == 200168), "Legacy scope");
        Require(leaders.Length == 60 && leaders.Select(x => x.Card).Distinct().Count() == 19, "Coverage");
        Require(PilotPolicy.Select("disabled") == null, "Disabled mode");
        foreach (var line in leaders) {
            var key = line.Key;
            var path = "Audio/Converted/HighEnd/Battlecries/en-us/" + key;
            var slot = PilotPolicy.Slot(leaders, line.Card, path);
            Require(slot >= 0 && leaders[slot] == line, "Failed mapping");
            Require((PilotPolicy.Slot(legacy, line.Card, path) >= 0) == (line.Card == 200168), "C.2 isolation");
            foreach (var other in leaders.Where(o => o.Card != line.Card))
                Require(PilotPolicy.Slot(leaders, other.Card, path) == -1, "Cross-leader playback");
            Require(PilotPolicy.Slot(leaders, line.Card, path+"X") == -1 &&
                 PilotPolicy.Slot(leaders, line.Card, path.Replace("en-us", "pl-pl")) == -1, "Overbroad key");
            var pcm = File.ReadAllBytes(Path.Combine(args[1], key + ".ru.wav"));
            Require(PilotPolicy.IsPcm(pcm) && !PilotPolicy.IsPcm(pcm[..^1]), "Invalid WAV boundary");
            var samples = WavePlayer.Samples(pcm, 1f);
            Require(samples.SequenceEqual(pcm.Skip(44)), "Unexpected PCM payload");
            Require(samples.Any(b => b != 0), "Silent sample");
            var quiet = WavePlayer.Samples(pcm, 0.5f);
            for (int i = 0; i < samples.Length; i += 2)
                Require(BitConverter.ToInt16(quiet, i) == BitConverter.ToInt16(samples, i) / 2, "Gain");
            Require(Convert.ToHexString(SHA256.HashData(pcm)).ToLowerInvariant() == line.Pin, "Wrong key");
        }
        Console.WriteLine("PASS: all 60 leader keys, PCM format, volume scaling, scope and truncation checks.");
        if (args.Length < 3) return;
        var all = PilotPolicy.Select("collection-ru");
        Require(all.Length == 1013 && all.Select(row => row.Key).Distinct().Count() == 894, "Combined keys");
        const int MiB = 1024 * 1024;
        const ulong GiB = 1024UL * MiB;
        Require(ClipCache.BudgetFor(false, 32 * GiB, 8 * GiB) == 16 * MiB &&
                ClipCache.BudgetFor(true, 16 * GiB, 0) == 16 * MiB &&
                ClipCache.BudgetFor(true, 4 * GiB, GiB) == 32 * MiB &&
                ClipCache.BudgetFor(true, 8 * GiB, 2 * GiB) == 64 * MiB &&
                ClipCache.BudgetFor(true, 16 * GiB, 4 * GiB) == 128 * MiB, "Budget limits");
        var reveals = all.Where(l => PilotPolicy.IsAmbush(l.Card)).ToArray();
        Require(reveals.Length == 15 && reveals.Select(l => l.Card).Distinct().Count() == 5 &&
                reveals.All(l => !PilotPolicy.IsLeader(l.Card)), "Ambush scope");
        Require(new ClipCache(args[2]).Get(reveals[0]) == null, "Old pack fallback");
        var clips = new ClipCache(args[2], Path.Combine(args[2], "..", "RebornVoice.C6"), 128 * MiB);
        int peak = 0;
        var first = clips.Get(all[0]);
        Require(first != null && ReferenceEquals(first, clips.Get(all[0])), "Cache hit");
        foreach (var line in all)
        {
            Require(PilotPolicy.Slot(all, line.Card, line.Path) >= 0, "Missing key");
            Require(PilotPolicy.Slot(all, 200158, line.Path) < 0, "Silent leader");
            Require(PilotPolicy.Slot(all, line.Card, line.Path.Replace("en-us", "de-de")) < 0, "Language");
            var data = clips.Get(line);
            Require(data != null && data.Length == line.Size && PilotPolicy.IsPcm(data), "Checked clip " + line.Key);
            Require(clips.Used <= clips.Budget, "Cache overflow");
            peak = Math.Max(peak, clips.Used);
            foreach (var other in all.Where(x => x.Key == line.Key && line != x))
                Require(ReferenceEquals(data, clips.Get(other)), "Shared recording duplicated");
        }
        Require(!ReferenceEquals(first, clips.Get(all[0])), "Old clip not evicted");
        var testDir = Directory.CreateTempSubdirectory();
        try
        {
            var empty = new ClipCache(testDir.FullName);
            Require(empty.Get(all[0]) == null, "Missing clip");
            first[45] ^= 1;
            var testPath = Path.Combine(testDir.FullName, all[0].Key + ".ru.wav");
            File.WriteAllBytes(testPath, first);
            Require(empty.Get(all[0]) == null && empty.Used == 0, "Damaged clip");
            first[45] ^= 1;
            File.WriteAllBytes(testPath, first);
            Require(empty.Get(all[0]) != null, "Repaired clip");
        }
        finally { testDir.Delete(true); }
        Console.WriteLine("PASS 1013 routes, sharing, eviction, corruption and recovery. Peak cached bytes " + peak);
    }
}
