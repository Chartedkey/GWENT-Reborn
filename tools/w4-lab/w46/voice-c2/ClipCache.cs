using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

namespace RebornVoice
{
    // Used only on the game's main thread. A cache entry belongs to a verified
    // recording, not to a card: several deliberately share the same battlecry.
    internal sealed class ClipCache
    {
        private const int MiB = 1024 * 1024;
        internal readonly int Budget;
        private readonly string extra;

        [StructLayout(LayoutKind.Sequential)]
        private struct MemoryStatus
        {
            internal uint Length, Load;
            internal ulong Total, Available, TotalPageFile, AvailablePageFile;
            internal ulong TotalVirtual, AvailableVirtual, ExtendedVirtual;
        }

        [DllImport("kernel32.dll", ExactSpelling = true)]
        private static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);

        internal static int BudgetFor(bool wide, ulong total, ulong free)
        {
            const ulong GiB = 1024UL * MiB;
            if (!wide || free > total) return 16 * MiB;
            if (total >= 15 * GiB && free >= 4 * GiB) return 128 * MiB;
            if (total >= 7 * GiB && free >= 2 * GiB) return 64 * MiB;
            if (free >= GiB) return 32 * MiB;
            return 16 * MiB;
        }

        private static int AutomaticBudget()
        {
            try
            {
                var status = new MemoryStatus { Length = (uint)Marshal.SizeOf(typeof(MemoryStatus)) };
                if (GlobalMemoryStatusEx(ref status))
                    return BudgetFor(IntPtr.Size == 8, status.Total, status.Available);
            }
            catch (Exception) { } // Older runtimes can lack this API.
            return 16 * MiB;
        }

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

        internal ClipCache(string path, string extension = null, int budget = 16 * MiB)
        {
            folder = path;
            extra = extension;
            Budget = budget;
        }

        internal static ClipCache Open(string session)
        {
            // Game/Client/Plugins/RebornVoice.C4 or C5 holds only the temporary MODE marker.
            var dir = new DirectoryInfo(LocalPack.Require(session));
            if ((dir.Name != "RebornVoice.C4" && dir.Name != "RebornVoice.C5") || dir.Parent.Name != "Plugins" ||
                dir.Parent.Parent.Name != "Client" || dir.Parent.Parent.Parent.Name != "Game")
                throw new InvalidDataException("Unexpected voice session location");
            string root = dir.Parent.Parent.Parent.Parent.FullName;
            string parent = Path.Combine(root, "Dependencies");
            string path = LocalPack.Require(Path.Combine(parent, dir.Name));
            if (dir.Name == "RebornVoice.C4") return new ClipCache(path);
            string extension = null;
            try { extension = LocalPack.Require(Path.Combine(parent, "RebornVoice.C6")); }
            catch (IOException) { } // 1.0.0 remains usable without the extension.
            catch (UnauthorizedAccessException) { }
            return new ClipCache(path, extension, AutomaticBudget());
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
            string source = PilotPolicy.IsAmbush(line.Card) ? extra : folder;
            if (source == null || line.Size > Budget) return null;
            var file = new FileInfo(Path.Combine(source, line.Key + ".ru.wav"));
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
