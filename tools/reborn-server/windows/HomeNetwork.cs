using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;

// Persist only the fingerprint. Never guess a replacement interface or listen on all IPs.
internal static class HomeNetwork
{
    internal record Candidate(string Address,string Adapter,string? Home);
    internal record Binding(string Adapter,string Home);

    [DllImport("iphlpapi.dll")]
    static extern uint GetIpNetTable(IntPtr table,ref int size,bool order);

    // Read the Windows IPv4 neighbour cache. MIB_IPNETROW has six DWORDs, including
    // the eight-byte hardware address field. No active probes or firewall changes.
    static string? Router(int index,IPAddress gateway)
    {
        if(!OperatingSystem.IsWindows())return null;
        int size=0;
        if(GetIpNetTable(IntPtr.Zero,ref size,false)!=122||size<4||size>4*1024*1024)return null;
        int allocated=size;
        var ptr=Marshal.AllocHGlobal(size);
        try
        {
            if(GetIpNetTable(ptr,ref size,false)!=0)return null;
            int count=Marshal.ReadInt32(ptr);
            if(count<0||count>(allocated-4)/24)return null;
            for(int i=0;i<count;i++)
            {
                var row=ptr+4+24*i;
                if(Marshal.ReadInt32(row)!=index||Marshal.ReadInt32(row,4)!=6||
                   Marshal.ReadInt32(row,16)!=BitConverter.ToInt32(gateway.GetAddressBytes())||
                   Marshal.ReadInt32(row,20) is not (3 or 4))continue;
                byte[] mac=new byte[6];
                Marshal.Copy(row+8,mac,0,6);
                if(mac.All(v=>v==0)||(mac[0]&1)!=0)return null;
                return Convert.ToHexString(mac);
            }
            return null;
        }
        finally{Marshal.FreeHGlobal(ptr);}
    }

    internal static Candidate[] Nearby(string previous)
    {
        List<Candidate> found=[];
        if(!OperatingSystem.IsWindows()||previous=="127.0.0.1"||!IPAddress.TryParse(previous,out var address))return [];
        var bytes=address.GetAddressBytes();
        if(bytes.Length!=4||!(bytes[0]==10||bytes[0]==192&&bytes[1]==168||bytes[0]==172&&bytes[1] is >=16 and <=31))return [];
        bytes[3]=0;
        var block=new System.Net.IPNetwork(new IPAddress(bytes),24);
        foreach(var n in NetworkInterface.GetAllNetworkInterfaces())
        {
            if(n.OperationalStatus!=OperationalStatus.Up||!n.Supports(NetworkInterfaceComponent.IPv4)
                ||n.NetworkInterfaceType is not (NetworkInterfaceType.Ethernet or NetworkInterfaceType.Wireless80211))continue;
            var properties=n.GetIPProperties();
            var addresses=properties.UnicastAddresses.Where(u=>u.Address.AddressFamily==AddressFamily.InterNetwork
                &&u.PrefixLength==24&&block.Contains(u.Address)&&OperatingSystem.IsWindows()&&u.DuplicateAddressDetectionState==DuplicateAddressDetectionState.Preferred).ToArray();
            if(addresses.Length==0)continue;
            var gateways=properties.GatewayAddresses.Select(x=>x.Address)
                .Where(a=>a.AddressFamily==AddressFamily.InterNetwork&&block.Contains(a)).ToArray();
            string? home=null;
            if(gateways.Length==1&&properties.GetIPv4Properties() is {} v4&&Router(v4.Index,gateways[0]) is {} router)
                home=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                    System.Text.Encoding.UTF8.GetBytes($"{n.Id}|{gateways[0]}|{router}")));
            foreach(var u in addresses)found.Add(new(u.Address.ToString(),n.Id,home));
        }
        return found.ToArray();
    }

    internal static string? Select(Binding saved,Candidate[] options)
    {
        var same=options.Where(c=>c.Adapter==saved.Adapter).ToArray();
        return same.Length==1&&same[0].Home==saved.Home?same[0].Address:null;
    }

    internal static void Announce(IPAddress ip)
    {
        byte[] bytes=ip.GetAddressBytes();
        bytes[3]=255;
        // Also reach the Windows launcher running on the server if broadcast loopback is filtered.
        using(var local=new UdpClient(new IPEndPoint(IPAddress.Loopback,0)))
        {
            var notice=System.Text.Encoding.ASCII.GetBytes("RebornServer/1 "+ip);
            local.Send(notice,notice.Length,new IPEndPoint(IPAddress.Loopback,18767));
        }
        using var udp=new UdpClient(new IPEndPoint(ip,0)){EnableBroadcast=true,Ttl=1};
        var message="RebornServer/1"u8.ToArray();
        udp.Send(message,message.Length,new IPEndPoint(new IPAddress(bytes),18767));
    }
}

