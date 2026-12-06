using System.Runtime.InteropServices;

namespace Reborn;

// This is an interlock for a machine whose networking has already been
// disconnected by its owner or hypervisor. It is not a packet filter.
internal static class OfflineNetwork
{
    internal const uint Loopback = 24;
    internal const uint AdminDown = 2;

    internal static bool IsIsolated() => OnlyLoopback(ReadInterfaces());

    internal static (uint Type, uint Admin, uint Oper)[] ReadInterfaces()
    {
        if (!OperatingSystem.IsWindows() || GetIfTable2(out var table) != 0)
            return [];
        try
        {
            var count = Marshal.ReadInt32(table);
            if (count < 1 || count > 16384)
                return [];
            var rows = new (uint Type, uint Admin, uint Oper)[count];
            var offset = Marshal.OffsetOf<InterfaceTable>(nameof(InterfaceTable.First)).ToInt32();
            var size = Marshal.SizeOf<InterfaceRow>();
            for (var index = 0; index < count; index++)
            {
                var row = Marshal.PtrToStructure<InterfaceRow>(IntPtr.Add(table, offset + index * size));
                rows[index] = (row.Type, row.AdminStatus, row.OperStatus);
            }
            return rows;
        }
        finally { FreeMibTable(table); }
    }

    internal static bool OnlyLoopback(IEnumerable<(uint Type, uint Admin, uint Oper)> rows)
    {
        var hasLoopback = false;
        foreach (var (type, admin, oper) in rows)
        {
            if (type == Loopback)
                hasLoopback |= admin == 1 && oper == 1;
            else if (admin != AdminDown || oper == 1)
                return false;
        }
        return hasLoopback;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct InterfaceRow
    {
        public ulong Luid;
        public uint Index;
        public Guid Guid;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 257)] public string Alias;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 257)] public string Description;
        public uint PhysicalAddressLength;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 64)] public byte[] PhysicalAddresses;
        public uint Mtu, Type, TunnelType, MediaType, PhysicalMedium, AccessType, DirectionType;
        public byte Flags;
        public uint OperStatus, AdminStatus, MediaConnectState;
        public Guid NetworkGuid;
        public uint ConnectionType;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 20)] public ulong[] Statistics;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct InterfaceTable
    {
        public uint Count;
        public InterfaceRow First;
    }

    [DllImport("iphlpapi.dll", ExactSpelling = true)]
    private static extern uint GetIfTable2(out IntPtr table);

    [DllImport("iphlpapi.dll", ExactSpelling = true)]
    private static extern void FreeMibTable(IntPtr memory);
}
