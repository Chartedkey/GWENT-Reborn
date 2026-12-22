using System;
using System.IO;

namespace RebornVoice
{
    internal static class PilotPolicy
    {
        internal const int Card = 200168;
        internal const int MaxPack = 2 * 1024 * 1024;
        internal static readonly string[] Keys = { "VO_FLTS_000811_0001", "VO_FLTS_000811_0002", "VO_FLTS_000811_0004" };
        internal static readonly string[] Pins = { "f407718be26e9c2fcdd60a2a936d7372bb53be5c7b13463afadde14584e15971", "ef71aaab81b7ffc320dd8f6621c17bce51e80e4722f3bc9a80ce114d1deba6f2", "98457718feb4d8a98815f2214a7290e09612bab466796754343cd9ff4c592730" };
        internal const int MaxFile = 1024 * 1024;
        internal const uint VorbisCodec = 4;
        internal const uint PcmCodec = 1;

        internal static int Slot(int card, string path)
        {
            if (card != Card) return -1;
            for (int i=0; i<Keys.Length; ++i)
                if (path == "Audio/Converted/HighEnd/Battlecries/en-us/" + Keys[i]) return i;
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

        internal static uint Post(Func<uint> chosen, Func<uint> englishOnRejection)
        {
            uint playingId = chosen();
            return playingId == 0 && englishOnRejection != null ? englishOnRejection() : playingId;
        }
    }
}
