using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;

namespace RebornVoice
{
    // Used only on the game's main thread. A cache entry belongs to a verified
    // recording, not to a card: several deliberately share the same battlecry.
    internal sealed class ClipCache
    {
        internal const int Budget = 16 * 1024 * 1024;
        private sealed class Entry
        {
            internal string Pin;
            internal byte[] Wav;
        }
        private readonly Dictionary<string, LinkedListNode<Entry>> index =
            new Dictionary<string, LinkedListNode<Entry>>(StringComparer.Ordinal);
        private readonly LinkedList<Entry> order = new LinkedList<Entry>();
        private readonly string folder;
        internal int Used { get; private set; }

        internal ClipCache(string path) { folder = path; }

        internal static ClipCache Open(string session)
        {
            // Game/Client/Plugins/RebornVoice.C4 or C5 holds only the temporary MODE marker.
            var dir = new DirectoryInfo(LocalPack.Require(session));
            if ((dir.Name != "RebornVoice.C4" && dir.Name != "RebornVoice.C5") || dir.Parent.Name != "Plugins" ||
                dir.Parent.Parent.Name != "Client" || dir.Parent.Parent.Parent.Name != "Game")
                throw new InvalidDataException("Unexpected voice session location");
            string root = dir.Parent.Parent.Parent.Parent.FullName;
            return new ClipCache(LocalPack.Require(Path.Combine(Path.Combine(root, "Dependencies"), dir.Name)));
        }

        internal byte[] Get(PilotPolicy.Line line)
        {
            LinkedListNode<Entry> hit;
            if (index.TryGetValue(line.Pin, out hit))
            {
                order.Remove(hit);
                order.AddFirst(hit);
                return hit.Value.Wav;
            }
            // Only a selected, compiled card/key pair can reach this point.
            var file = new FileInfo(Path.Combine(folder, line.Key + ".ru.wav"));
            if (!LocalPack.ReadableLocalFile(file, PilotPolicy.MaxFile) || file.Length != line.Size)
                return null;
            while (Used + line.Size > Budget)
            {
                var old = order.Last.Value;
                order.RemoveLast();
                index.Remove(old.Pin);
                Used -= old.Wav.Length;
            }
            var wav = new byte[line.Size];
            using (var stream = file.OpenRead())
            {
                int offset = 0;
                while (offset < wav.Length)
                {
                    int n = stream.Read(wav, offset, wav.Length - offset);
                    if (n == 0) return null;
                    offset += n;
                }
                if (stream.ReadByte() != -1) return null;
            }
            if (!PilotPolicy.IsPcm(wav)) return null;
            using (var sha = SHA256.Create())
            {
                string hash = BitConverter.ToString(sha.ComputeHash(wav)).Replace("-", "");
                if (!String.Equals(hash, line.Pin, StringComparison.OrdinalIgnoreCase)) return null;
            }
            index.Add(line.Pin, order.AddFirst(new Entry { Pin = line.Pin, Wav = wav }));
            Used += wav.Length;
            return wav;
        }
    }
}
