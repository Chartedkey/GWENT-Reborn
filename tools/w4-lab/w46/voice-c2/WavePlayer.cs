using System;
using System.Runtime.InteropServices;

namespace RebornVoice
{
    // One short PCM clip at a time. WinMM owns the header and samples until unprepare
    // succeeds. No native callback into Unity, no changes to system or device volume.
    internal sealed class WavePlayer
    {
        [StructLayout(LayoutKind.Sequential, Pack = 2)]
        private struct Format
        {
            internal ushort Tag, Channels;
            internal uint Rate, BytesPerSecond;
            internal ushort Align, Bits, Extra;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Header
        {
            internal IntPtr Data;
            internal uint Length, Recorded;
            internal IntPtr User;
            internal uint Flags, Loops;
            internal IntPtr Next, Reserved;
        }

        private const uint Mapper = 0xffffffff;
        private const int Done = 1;
        private static readonly uint HeaderSize = (uint)Marshal.SizeOf(typeof(Header));
        private static readonly int FlagOffset = Marshal.OffsetOf(typeof(Header), "Flags").ToInt32();

        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutOpen(out IntPtr handle, uint id, ref Format format,
            IntPtr callback, IntPtr context, uint flags);
        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutPrepareHeader(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutWrite(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutUnprepareHeader(IntPtr handle, IntPtr header, uint size);
        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutReset(IntPtr handle);
        [DllImport("winmm.dll", ExactSpelling = true)]
        private static extern uint waveOutClose(IntPtr handle);

        private IntPtr handle, header, samples;
        private bool prepared, submitted;
        private int started, duration;
        private readonly Action<string> log;
        private string context;

        internal WavePlayer(Action<string> logger) { log = logger; }
        internal bool Active { get { return handle != IntPtr.Zero; } }

        internal static byte[] Samples(byte[] wav, float volume)
        {
            if (!(volume > 0 && volume <= 1) || wav == null || !PilotPolicy.IsPcm(wav))
                throw new ArgumentException("Expected PCM16 and positive voice gain");
            // Copy without the 44-byte WAV container. Leave the verified cache intact.
            byte[] data = new byte[wav.Length - 44];
            for (int i = 0; i < data.Length; i += 2)
            {
                short sample = (short)(wav[i + 44] | (wav[i + 45] << 8));
                int scaled = (int)(sample * volume);
                data[i] = (byte)scaled;
                data[i+1] = (byte)(scaled >> 8);
            }
            return data;
        }

        internal bool Play(byte[] wav, float volume, string request)
        {
            if (Active) return false;
            context = request + " source=wave_out";
            string stage = "samples";
            try
            {
                byte[] data = Samples(wav, volume);
                duration = data.Length / 192;
                var format = new Format { Tag = 1, Channels = 2, Rate = 48000, BytesPerSecond = 192000,
                    Align = 4, Bits = 16 };
                IntPtr device;
                stage = "open";
                uint error = waveOutOpen(out device, Mapper, ref format, IntPtr.Zero, IntPtr.Zero, 0);
                if (error != 0) return Failed(stage, error);
                handle = device;
                samples = Marshal.AllocHGlobal(data.Length);
                Marshal.Copy(data, 0, samples, data.Length);
                header = Marshal.AllocHGlobal((int)HeaderSize);
                Marshal.StructureToPtr(new Header { Data = samples, Length = (uint)data.Length }, header, false);
                stage = "prepare";
                error = waveOutPrepareHeader(handle, header, HeaderSize);
                if (error != 0) return Failed(stage, error);
                prepared = true;
                stage = "write";
                started = Environment.TickCount;
                error = waveOutWrite(handle, header, HeaderSize);
                if (error != 0) return Failed(stage, error);
                submitted = true;
                log("post" + context + " result=accepted duration_ms=" + duration);
                return true;
            }
            catch (Exception ex)
            {
                log("post" + context + " stage=" + stage + " result=exception reason=" + ex.GetType().Name);
                return submitted;
            }
            finally
            {
                if (!submitted) Release(false);
            }
        }

        private bool Failed(string stage, uint error)
        {
            log("post" + context + " result=rejected stage=" + stage + " mm_error=" + error);
            return false;
        }

        internal void Poll(bool stop)
        {
            if (!Active) return;
            int elapsed = unchecked(Environment.TickCount - started);
            if (submitted)
            {
                bool ended = (Marshal.ReadInt32(header, FlagOffset) & Done) != 0;
                if (!stop && !ended && elapsed < duration + 2000) return;
                log("finished" + context + " elapsed_ms=" + elapsed +
                    " result=" + (ended ? "done" : stop ? "stopped" : "timeout"));
                submitted = false;
                Release(!ended);
            }
            else Release(stop);
        }

        private void Release(bool reset)
        {
            if (!Active) return;
            try
            {
                if (reset) waveOutReset(handle);
                if (prepared && waveOutUnprepareHeader(handle, header, HeaderSize) != 0) return;
                prepared = false;
                if (waveOutClose(handle) != 0) return;
                handle = IntPtr.Zero;
                Marshal.FreeHGlobal(header);
                Marshal.FreeHGlobal(samples);
                header = samples = IntPtr.Zero;
            }
            catch (Exception ex)
            {
                // Never release memory that the driver may still be reading.
                log("unavailable stage=release reason=" + ex.GetType().Name);
            }
        }
    }
}
