using static HomeNetwork;
internal static class AddressTests
{
    internal static void Run()
    {
        var saved=new Binding("wired","router-1");
        var moved=new Candidate("192.168.7.20","wired","router-1");
        if(Select(saved,[moved])!=moved.Address||
           Select(saved,[])!=null||Select(saved,[moved with {Home=null}])!=null||
           Select(saved,[moved with {Home="router-2"}])!=null||
           Select(saved,[moved with {Adapter="vpn"}])!=null||
           Select(saved,[moved,moved with {Address="192.168.7.21"}])!=null||
           Select(saved,[moved,moved with {Adapter="vpn"}])!=moved.Address||
           Nearby("127.0.0.1").Length!=0)
            throw new InvalidOperationException("Home adapter selection");
        Console.Error.WriteLine("PASS home adapter, gateway change, ambiguity, loopback and VPN isolation");
    }
}
