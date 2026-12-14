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

        var english = File.ReadAllBytes(Path.Combine(args[1], PilotPolicy.Key + ".en.wem"));
        var pcm = File.ReadAllBytes(Path.Combine(args[1], PilotPolicy.Key + ".ru.wav"));
        Require(NativeVoiceFormat.IsValid(english) &&
            Convert.ToHexString(SHA256.HashData(english)).ToLowerInvariant() == PilotPolicy.EnglishSha256,
            "EN control was not verified");
        Require(PilotPolicy.IsPcm(pcm) && !PilotPolicy.IsPcm(english)
            && !PilotPolicy.IsPcm(pcm[..^1]) && !NativeVoiceFormat.IsValid(pcm), "PCM format bounds failed");
        Require(PilotPolicy.Matches("Audio/Converted/HighEnd/Battlecries/en-us/" + PilotPolicy.Key)
            && !PilotPolicy.Matches("Audio/Converted/HighEnd/Announcers/en-us/" + PilotPolicy.Key)
            && !PilotPolicy.Matches("Audio/Converted/HighEnd/Battlecries/en-us/OTHER"),
            "Prototype key scope failed");
        Console.WriteLine("PASS: pinned EN WEM, canonical PCM16, truncated-input rejection and pilot key scope.");

        int enPosts = 0;
        uint English() { enPosts++; return 19u; }
        Require(PilotPolicy.Post(() => 17u, English) == 17u && enPosts == 0,
            "An accepted primary playing ID was posted twice");
        Require(PilotPolicy.Post(() => 0u, English) == 19u && enPosts == 1,
            "A rejected PCM post did not fall back exactly once");
        Require(PilotPolicy.Post(() => 0u, null) == 0u && enPosts == 1,
            "A rejected EN post should not retry");
        try
        {
            PilotPolicy.Post(() => throw new ApplicationException(), English);
            throw new InvalidDataException("A primary post exception was hidden");
        }
        catch (ApplicationException) { Require(enPosts == 1, "An uncertain result must not replay"); }
        Console.WriteLine("PASS: one accepted post, one fallback after zero, and no retry on uncertain delivery.");
    }
}
