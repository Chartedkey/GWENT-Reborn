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
        var route = module.GetType("GwentUnity.Audio.CardVoiceManager").Methods.Single(m => m.Name == "TriggerVoiceover");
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
        Console.WriteLine("PASS: original card IL has one expected read and one expected Wwise post with its callback.");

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
    }
}
