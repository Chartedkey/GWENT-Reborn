using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.Json;
using System.Windows;

namespace Reborn.Panel;

internal record Package(Version Version, Uri Url, long Size, string Hash);
internal static class Updates
{
    const string Repo="Chartedkey/GWENT-Reborn";
    const string Prefix="server-win-v";
    const string Asset="RebornServerSetup.exe";
    public static readonly Version Current=Version.Parse(typeof(Updates).Assembly.GetName().Version!.ToString(3));
    static readonly HttpClient Client=new(new HttpClientHandler { AllowAutoRedirect=false, UseCookies=false })
        { DefaultRequestHeaders={ {"User-Agent","RebornServer/"+Current} } };

    public static Package? Parse(JsonElement release)
    {
        var tag=release.GetProperty("tag_name").GetString();
        if(tag==null||!tag.StartsWith(Prefix,StringComparison.Ordinal)||
           !Version.TryParse(tag[Prefix.Length..],out var version)||version<=Current||
           version.Build<0||tag!=Prefix+version.ToString(3)||
           release.GetProperty("draft").GetBoolean()||release.GetProperty("prerelease").GetBoolean())return null;
        if(!release.TryGetProperty("immutable",out var frozen)||frozen.ValueKind!=JsonValueKind.True||
           release.GetProperty("html_url").GetString()!=$"https://github.com/{Repo}/releases/tag/{tag}")
            throw new InvalidDataException("Выпуск сервера не закреплён.");
        var asset=release.GetProperty("assets").EnumerateArray().Single(x=>x.GetProperty("name").GetString()==Asset);
        var hash=asset.GetProperty("digest").GetString();
        var size=asset.GetProperty("size").GetInt64();
        var url=$"https://github.com/{Repo}/releases/download/{tag}/{Asset}";
        if(size is <=0 or > 268435456 || hash is not {Length:71} || !hash.StartsWith("sha256:",StringComparison.Ordinal)
            || !hash[7..].All(Uri.IsHexDigit)||asset.GetProperty("browser_download_url").GetString()!=url)
            throw new InvalidDataException("Некорректные реквизиты пакета.");
        return new(version,new Uri(url),size,hash[7..]);
    }
    public static async Task<Package?> Check()
    {
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(25));
        Package? best=null;
        for(int page=1;page<=10;page++)
        {
            using var response=await Client.GetAsync($"https://api.github.com/repos/{Repo}/releases?per_page=50&page={page}",
                HttpCompletionOption.ResponseHeadersRead,timeout.Token);
            response.EnsureSuccessStatusCode();
            await response.Content.LoadIntoBufferAsync(8*1024*1024,timeout.Token);
            using var data=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(timeout.Token));
            foreach(var element in data.RootElement.EnumerateArray())
                if(Parse(element) is {} package&&(best==null||package.Version>best.Version))best=package;
            if(data.RootElement.GetArrayLength()<50||best!=null)break;
        }
        return best;
    }

    internal static async Task VerifyCopy(Stream input,Stream output,Package package,CancellationToken token)
    {
        using var hash=IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        byte[] buffer=new byte[81920];
        long received=0;
        int n;
        while((n=await input.ReadAsync(buffer,token))>0)
        {
            if((received+=n)>package.Size)throw new InvalidDataException("Неверная длина пакета");
            hash.AppendData(buffer,0,n);
            await output.WriteAsync(buffer.AsMemory(0,n),token);
        }
        if(received!=package.Size||!Convert.ToHexString(hash.GetHashAndReset()).Equals(package.Hash,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Размер или SHA-256 не совпадает.");
    }

    public static async Task<string> Download(Package package)
    {
        using var timeout=new CancellationTokenSource(TimeSpan.FromMinutes(5));
        var token=timeout.Token;
        var url=package.Url;
        for(int redirect=0;redirect<4;redirect++)
        {
            using var response=await Client.GetAsync(url,HttpCompletionOption.ResponseHeadersRead,token);
            if((int)response.StatusCode is 301 or 302 or 303 or 307 or 308)
            {
                url=response.Headers.Location??throw new InvalidDataException();
                if(!url.IsAbsoluteUri||url.Scheme!="https"||!url.IsDefaultPort||url.UserInfo!=""||
                    url.Host is not ("release-assets.githubusercontent.com" or "objects.githubusercontent.com"))
                    throw new InvalidDataException("Неподдерживаемый адрес загрузки");
                continue;
            }
            response.EnsureSuccessStatusCode();
            // Stage away from user-writable temp and outside the tree being replaced.
            var layout=Server.Layout;
            string directory=layout.Updates;
            if(layout.Single)
            {
                layout.VerifyRoot();
                layout.VerifyFolder(directory);
            }
            if(Directory.CreateDirectory(directory).Attributes.HasFlag(FileAttributes.ReparsePoint))throw new IOException("Недопустимый каталог");
            string path=Path.Combine(directory,Guid.NewGuid().ToString("N")+".exe");
            try
            {
                await using var stream=await response.Content.ReadAsStreamAsync(token);
                await using(var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                    await VerifyCopy(stream,file,package,token);
                if(FileVersionInfo.GetVersionInfo(path).FileVersion!=package.Version+".0")
                    throw new InvalidDataException("Версия установщика отличается от версии выпуска");
                return path;
            }
            catch{File.Delete(path);throw;}
        }
        throw new InvalidDataException("Слишком много перенаправлений");
    }
}

public partial class MainWindow
{
    Package? candidate;
    bool updating, installing;
    async Task CheckUpdates(bool manual)
    {
        if(updating)return;
        updating=true;
        SyncControls();
        Update.Content="Проверяем обновления…";
        try
        {
            candidate=await Updates.Check();
            Update.Content=candidate==null?"Проверить обновления":"Установить "+candidate.Version;
            if(manual&&candidate==null)MessageBox.Show(this,"Новых выпусков сервера нет.","Обновления");
        }
        catch(Exception e)
        {
            Update.Content="Повторить проверку";
            if(manual)MessageBox.Show(this,e.Message,"Проверка обновлений недоступна");
        }
        finally{updating=false;SyncControls();}
    }

    async void UpdateClick(object sender,RoutedEventArgs e)
    {
        if(updating||busy)return;
        if(candidate==null)await CheckUpdates(true);
        if(candidate is not {} release||busy||exiting)return;
        if(MessageBox.Show(this,$"Установить Reborn Server {release.Version} ({release.Size/1048576.0:N1} МБ)? Панель закроется, работающая служба будет перезапущена после создания копии.",
            "Обновление сервера",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        installing=updating=true;
        SyncControls();
        Update.Content="Загрузка и проверка…";
        try
        {
            var path=await Updates.Download(release);
            await gate.WaitAsync();
            try
            {
                var setup=new ProcessStartInfo(path){WorkingDirectory=Path.GetDirectoryName(path)!,UseShellExecute=false,
                    ArgumentList={"--update",Environment.ProcessId.ToString()}};
                using var proc=Process.Start(setup)??throw new IOException("Установщик не запущен");
                exiting=true;
                Close();
            }
            finally{gate.Release();}
        }
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Обновление отменено");}
        finally{installing=updating=false;SyncControls();Update.Content="Установить "+release.Version;}
    }
}
