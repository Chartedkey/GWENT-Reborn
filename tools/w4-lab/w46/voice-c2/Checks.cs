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

        foreach (var key in PilotPolicy.Keys) {
            var path = "Audio/Converted/HighEnd/Battlecries/en-us/" + key;
            var slot = PilotPolicy.Slot(200168, path);
            Require(slot >= 0 && PilotPolicy.Keys[slot] == key, "Failed mapping");
            Require(PilotPolicy.Slot(200166, path) == -1 && PilotPolicy.Slot(200168, path+"4") == -1 &&
                 PilotPolicy.Slot(200168, path.Replace("en-us", "pl-pl")) == -1, "Overbroad key");
            var pcm = File.ReadAllBytes(Path.Combine(args[1], key + ".ru.wav"));
            Require(PilotPolicy.IsPcm(pcm) && !PilotPolicy.IsPcm(pcm[..^1]), "Invalid WAV boundary");
            var samples = WavePlayer.Samples(pcm, 1f);
            Require(samples.SequenceEqual(pcm.Skip(44)), "Unexpected PCM payload");
            Require(samples.Any(b => b != 0), "Silent sample");
            var quiet = WavePlayer.Samples(pcm, 0.5f);
            for (int i = 0; i < samples.Length; i += 2)
                Require(BitConverter.ToInt16(quiet, i) == BitConverter.ToInt16(samples, i) / 2, "Gain");
            Require(Convert.ToHexString(SHA256.HashData(pcm)).ToLowerInvariant() == PilotPolicy.Pins[slot], "Wrong key");
        }
        Console.WriteLine("PASS: all Foltest keys, PCM format, volume scaling, scope and truncation checks.");
    }
}
