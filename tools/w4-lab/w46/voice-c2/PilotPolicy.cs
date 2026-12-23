using System;
using System.IO;

namespace RebornVoice
{
    internal static partial class PilotPolicy
    {
        internal const int MaxFile = 1408 * 1024;
        internal const int MaxPack = 40 * 1024 * 1024;
        internal sealed class Line
        {
            internal readonly int Card, Size;
            internal readonly string Key, Pin, Path;
            internal Line(int card, string key, string pin, int size)
            {
                Card = card;
                Key = key;
                Pin = pin;
                Size = size;
                Path = "Audio/Converted/HighEnd/Battlecries/en-us/" + key;
            }
        }

        internal static Line[] Select(string mode)
        {
            if (mode == "collection-ru") return Collection;
            if (mode == "starters-ru") return Starters;
            if (mode == "leaders-ru") return Leaders;
            if (mode == "foltest-ru") return Array.FindAll(Leaders, line => line.Card == 200168);
            return null;
        }

        internal static bool IsLeader(int card)
        {
            foreach (var line in Leaders)
                if (line.Card == card) return true;
            return false;
        }

        internal static int Slot(Line[] lines, int card, string path)
        {
            for (int i = 0; i < lines.Length; ++i)
                if (lines[i].Card == card && lines[i].Path == path) return i;
            return -1;
        }

        internal static bool IsPcm(byte[] bytes)
        {
            // The offline preparation emits only canonical little-endian PCM16 WAV.
            if (bytes.Length < 48 || bytes.Length > MaxFile) return false;
            using (var stream = new MemoryStream(bytes, false))
            using (var reader = new BinaryReader(stream))
            {
                return reader.ReadUInt32() == 0x46464952 && reader.ReadUInt32() == bytes.Length - 8
                    && reader.ReadUInt32() == 0x45564157 && reader.ReadUInt32() == 0x20746d66
                    && reader.ReadUInt32() == 16 && reader.ReadUInt16() == 1
                    && reader.ReadUInt16() == 2 && reader.ReadUInt32() == 48000
                    && reader.ReadUInt32() == 192000 && reader.ReadUInt16() == 4
                    && reader.ReadUInt16() == 16 && reader.ReadUInt32() == 0x61746164
                    && reader.ReadUInt32() == bytes.Length - 44 && (bytes.Length - 44) % 4 == 0;
            }
        }
    }
}
