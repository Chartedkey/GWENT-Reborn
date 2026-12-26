using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Reborn;

// Bounded local proxy for CPU scaling. Never opens a profile or starts a game.
public static class BotTuning
{
    const string Engine = "06f537d507333787d09872bdcd894d435f7af5d3643020feb59e00d45c184988";
    static readonly int[] Counts = [1, 2, 4, 6];
    public sealed record Sample(int Workers, double Rate);
    public sealed record Report(string Key, Sample[] Samples);

    public static SearchSpeed Speed(SearchSpeed mode, int tier) =>
        mode != SearchSpeed.Automatic ? mode : tier switch {
            0 or 1 => SearchSpeed.Fast,
            2 => SearchSpeed.Balanced, 3 => SearchSpeed.Deliberate, _ => SearchSpeed.Fast };

    public static string Key(ulong ram)
    {
        string hardware = $"{Environment.MachineName}|{Environment.GetEnvironmentVariable("PROCESSOR_IDENTIFIER")}|{Environment.ProcessorCount}|{ram >> 30}";
        return $"2-{Engine}-" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(hardware)));
    }

    public static int Select(IEnumerable<Sample> samples, int limit)
    {
        double best = 0;
        int choice = 1;
        foreach (var s in samples)
            if (s.Workers <= Math.Min(4, limit) && s.Rate > best * 1.15)
                (best, choice) = (s.Rate, s.Workers);
        return choice;
    }

    public static int Resolve(int mode, int limit, string file, string key, Func<int,double>? probe = null)
    {
        if (mode != 0) return SearchWorkers.IsExplicit(mode) ? mode : 1;
        if (limit <= 1 || !Counts.Contains(limit)) return 1;
        limit = Math.Min(4, limit);
        var counts = Counts.Where(n => n <= limit).ToArray();
        try
        {
            if (new FileInfo(file) is { Exists: true, Length: < 4096, LinkTarget: null })
            {
                var old = JsonSerializer.Deserialize<Report>(File.ReadAllText(file));
                if (old?.Key == key && old.Samples is { Length: >= 2 and <= 4 } rows &&
                    rows.All(s => s is { Rate: > 0 and < 1e12 }) &&
                    rows.Select(s => s.Workers).SequenceEqual(Counts.Take(rows.Length)) &&
                    rows[^1].Workers >= limit)
                    return Select(rows, limit);
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { }
        try
        {
            probe ??= Measure;
            var samples = counts.Select(n => new Sample(n, probe(n))).ToArray();
            if (samples.Any(s => !(s.Rate is > 0 and < 1e12))) return 1;
            var temporary = file + "." + Guid.NewGuid().ToString("N");
            try
            {
                File.WriteAllText(temporary, JsonSerializer.Serialize(new Report(key, samples)));
                File.Move(temporary, file, overwrite: true);
            }
            finally { File.Delete(temporary); }
            return Select(samples, limit);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or AggregateException or TaskSchedulerException)
        { return 1; }
    }

    // Same three redraws and turn evaluation on each lane, including scheduling costs.
    static uint Batch(uint state)
    {
        for (int i = 0; i < 128; i++)
        {
            uint total = 0;
            for (int step = 0; step < 4; step++)
            {
                uint best = 0;
                for (uint j = 0; j < 10; j++)
                {
                    state ^= state << 13; state ^= state >> 17; state ^= state << 5;
                    uint value = (state & 31) + ((state >> 8) & 7) * j;
                    best = Math.Max(best, step == 3 ? value : 100 - value);
                }
                total += best;
            }
            state = (state ^ total) | 1;
        }
        return state;
    }

    static double Measure(int count)
    {
        _ = Batch(1729);
        double rate = double.MaxValue;
        for (int pass = 0; pass < 2; pass++)
        {
            var timer = Stopwatch.StartNew();
            var batches = new int[count];
            Parallel.For(0, count, i => {
                uint state = 1729;
                while (timer.ElapsedMilliseconds < 85)
                {
                    state = Batch(state);
                    batches[i]++;
                }
                GC.KeepAlive(state);
            });
            rate = Math.Min(rate, batches.Sum() / timer.Elapsed.TotalSeconds);
        }
        return rate;
    }
}
