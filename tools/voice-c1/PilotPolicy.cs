using System;
using System.IO;

namespace RebornVoice
{
    internal static class PilotPolicy
    {
        internal const string Key = "CIRI_CIRILLA_01040512";
        internal const string EnglishSha256 = "ba293c763110b6ebb047c890d0371b1cbbcfa9390bf949c3dac2f7417d602247";
        internal const int Card = 112101;
        internal const int MaxFile = 1024 * 1024;
        internal const uint VorbisCodec = 4;
        internal const uint PcmCodec = 1;

        internal static bool Matches(string path)
        {
            return path == "Audio/Converted/HighEnd/Battlecries/en-us/" + Key;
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
