using System.Text;

namespace Reborn.Local;

internal sealed class RoomChannel(Stream stream)
{
    public const int MaxFrameBytes = 16 * 1024;
    private static readonly UTF8Encoding Utf8 = new(false, true);
    private readonly byte[] received = new byte[4096];
    private readonly byte[] frame = new byte[MaxFrameBytes];
    private int start;
    private int end;

    public async Task<string?> ReadAsync(CancellationToken token)
    {
        var count = 0;
        while (true)
        {
            if (start == end)
            {
                end = await stream.ReadAsync(received, token);
                start = 0;
                if (end == 0)
                    return count == 0 ? null : throw new EndOfStreamException("Incomplete room frame.");
            }

            var newline = Array.IndexOf(received, (byte)'\n', start, end - start);
            var length = (newline >= 0 ? newline : end) - start;
            if (length > frame.Length - count)
                throw new RoomFrameException();
            received.AsSpan(start, length).CopyTo(frame.AsSpan(count));
            count += length;
            start += length;
            if (newline >= 0)
            {
                start++;
                return Utf8.GetString(frame, 0, count);
            }
        }
    }

    public ValueTask WriteAsync<T>(T message, CancellationToken token)
    {
        var line = Utf8.GetBytes(Wire.Write(message) + "\n");
        if (line.Length - 1 > MaxFrameBytes)
            throw new RoomFrameException();
        return stream.WriteAsync(line, token);
    }
}

internal sealed class RoomFrameException : IOException;
