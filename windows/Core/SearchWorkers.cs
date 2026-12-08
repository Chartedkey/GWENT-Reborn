namespace Reborn;

public static class SearchWorkers
{
    public const int Automatic = 0;
    public const int Default = 1;
    private const ulong GiB = 1024UL * 1024 * 1024;

    public static bool IsExplicit(int count) => count is 1 or 2 or 4 or 6;

    public static int Resolve(int preference, int logicalProcessors, ulong availableMemoryBytes)
    {
        if (preference != Automatic)
            return IsExplicit(preference) ? preference : Default;

        // Leave one logical CPU and 2 GiB for the client and local services.
        // A 1 GiB allowance per worker leaves room above the measured RSS.
        var memorySlots = availableMemoryBytes / GiB;
        var cpuSlots = Math.Max(1, logicalProcessors) - 1;
        var slots = Math.Min((ulong)cpuSlots, memorySlots > 2 ? memorySlots - 2 : 0);
        return slots switch { >= 6 => 6, >= 4 => 4, >= 2 => 2, _ => Default };
    }
}
