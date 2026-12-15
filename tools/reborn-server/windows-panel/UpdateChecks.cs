using System.IO;
using System.Security.Cryptography;
using System.Text.Json;

namespace Reborn.Panel;

internal static class UpdateChecks
{
    public static async Task Run()
    {
        const string repo="https://github.com/Chartedkey/GWENT-Reborn/releases";
        const string test="server-win-v9.0.0";
        byte[] payload=[5,6,7];
        var hash=Convert.ToHexString(SHA256.HashData(payload));
        Package? Read(string tag=test,bool frozen=true,string origin=repo,string checksum="") =>
            Updates.Parse(JsonSerializer.SerializeToElement(new {tag_name=tag, draft=false, prerelease=false, immutable=frozen,
                html_url=repo+"/tag/"+tag,
                assets=new[]{new {name="RebornServerSetup.exe",size=payload.Length,digest="sha256:"+(checksum==""?hash:checksum),
                    browser_download_url=origin+"/download/"+tag+"/RebornServerSetup.exe"}}}));
        if(Read("mac-v0.1.8-test.24")!=null||Read("v0.3.3-test.30")!=null||
           Read("server-win-v"+Updates.Current)!=null||Read("server-win-v0.0.1")!=null)
            throw new Exception("Unrelated or outdated release selected");
        foreach(var invalid in new Func<Package?>[]{()=>Read(frozen:false),()=>Read(origin:"https://example.org"),()=>Read(checksum:"junk")})
        {
            try{invalid();throw new Exception("Invalid feed accepted");}
            catch(InvalidDataException){}
        }
        var package=Read()??throw new Exception("Release rejected");
        using var sink=new MemoryStream();
        await Updates.VerifyCopy(new MemoryStream(payload),sink,package,CancellationToken.None);
        if(!payload.SequenceEqual(sink.ToArray()))throw new Exception("Package bytes changed");
        foreach(var invalid in new byte[][]{[5,6],[5,6,7,8],[5,6,8]})
        {
            try
            {
                await Updates.VerifyCopy(new MemoryStream(invalid),Stream.Null,package,CancellationToken.None);
                throw new Exception("Corruption undetected");
            }
            catch(InvalidDataException){}
        }
    }
}
