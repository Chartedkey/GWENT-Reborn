#:property PublishAot=false
// Run with the .NET 10 SDK against the actual candidate DLL. No game files needed.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;

var module = Assembly.LoadFile(Path.GetFullPath(args[0]));
var player = module.GetType("RebornVoice.WavePlayer", true)!;
var flags = BindingFlags.Instance | BindingFlags.NonPublic;
var events = new List<string>();
var instance = player.GetConstructors(flags).Single().Invoke(new object[] { (Action<string>)events.Add });
var play = player.GetMethod("Play", flags)!;
var poll = player.GetMethod("Poll", flags)!;
bool Active() => (bool)player.GetProperty("Active", flags)!.GetValue(instance)!;
bool Play(byte[] audio, float volume) => (bool)play.Invoke(instance, new object[] { audio, volume, " request=1" })!;
void Poll(bool stop) => poll.Invoke(instance, new object[] { stop });

// 100 ms of silence. Never require audio hardware or play real voices in CI.
var wav = new byte[44 + 19200];
using (var w = new BinaryWriter(new MemoryStream(wav))) {
    w.Write("RIFF"u8); w.Write(wav.Length - 8); w.Write("WAVEfmt "u8); w.Write(16);
    w.Write((short)1); w.Write((short)2); w.Write(48000); w.Write(192000);
    w.Write((short)4); w.Write((short)16); w.Write("data"u8); w.Write(wav.Length - 44);
}
if (Play(wav, 0) || Play(wav[..^1], 1) || Active()) throw new Exception("Invalid audio accepted");
events.Clear();
if (Play(wav, 1)) {
    if (!Active() || Play(wav, 1)) throw new Exception("Overlapping playback");
    for (int i = 0; i < 150 && Active(); i++) { Thread.Sleep(20); Poll(false); }
    if (!events.Any(s => s.Contains("result=done"))) throw new Exception("No completion");
    if (!Play(wav, 0.5f)) throw new Exception("Could not reopen device");
    Poll(true);
} else {
    if (!events.Any(s => s.Contains("stage=open") && s.Contains("mm_error=")))
        throw new Exception("Unexpected output failure: " + string.Join(", ", events));
    Console.WriteLine("No usable output device. Verified graceful fallback only.");
}
if (Active()) throw new Exception("Device still active");
foreach (var entry in events) Console.WriteLine(entry);
