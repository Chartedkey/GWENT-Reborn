using System;

namespace RebornVoice
{
    internal static class NativeVoiceFormat
    {
        private const int MaxFile = 1024 * 1024;

        internal static bool IsValid(byte[] bytes)
        {
            // Validate the structural format seen in all 904 original card voice blobs.
            // A successful structure check does not attest the codec payload or language.
            if (bytes.Length < 96 || bytes.Length > MaxFile ||
                BitConverter.ToUInt32(bytes,0) != 0x46464952 || // RIFF
                BitConverter.ToUInt32(bytes,4) != bytes.Length - 8 ||
                BitConverter.ToUInt32(bytes,8) != 0x45564157 || // WAVE
                BitConverter.ToUInt32(bytes,12) != 0x20746d66 || // fmt
                BitConverter.ToUInt32(bytes,16) != 66 ||
                BitConverter.ToUInt16(bytes,20) != 0xffff ||
                BitConverter.ToUInt16(bytes,22) != 2) return false;
            var rate = BitConverter.ToUInt32(bytes,24);
            if (rate != 44100 && rate != 48000) return false;
            for (var offset = 86; offset <= bytes.Length - 8;)
            {
                var size = BitConverter.ToUInt32(bytes,offset+4);
                if (size > bytes.Length - offset - 8) return false;
                if (BitConverter.ToUInt32(bytes,offset) == 0x61746164) return size > 0;
                offset += 8 + (int)size + (int)(size & 1);
            }
            return false;
        }
    }
}
