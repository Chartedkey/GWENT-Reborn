using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Server.Kestrel.Core;
using Microsoft.Extensions.Logging;

// Remote commands are typed and bound to the approved device. Profile transfer
// additionally requires a local administrator to opt in this particular device.
internal sealed class DeviceLink(Action<string> log, Func<object,Task<bool>>? save=null,
    Func<object,Task<JsonElement>>? sync=null, Func<Task<JsonElement>>? roster=null)
{
    const int Port=18766;
    record Device(string id,string name,string player,string nickname,string installation,bool profiles=false);
    Device? replacement;
    readonly HashSet<string> transfers=new();
    record Config(string address,bool enabled,Device[] devices,HomeNetwork.Binding? binding=null,string? previous=null);
    record Seen(string player,string address,long tick,string activity);
    record Offer(string invitation,long tick);
    readonly object gate=new();
    readonly string file=Path.Combine(Program.State,"devices-v1.json");
    readonly string key=Path.Combine(Program.State,"devices-v1.pfx");
    Config state=new("",false,[]);
    bool damaged;
    WebApplication? app;
    bool awaitingAddress;
    X509Certificate2? identity;
    string? ticket;
    Device? pending;
    long deadline;
    int attempts;
    readonly Dictionary<string,Seen> online=new();
    readonly Dictionary<string,string> chosenProfiles=new();
    string Active(Device d)=>d.profiles?chosenProfiles.GetValueOrDefault(d.id,d.player):d.player;
    bool Available(Device owner,string uid)=>ValidPlayer(uid)
        && !state.devices.Any(d=>d!=owner&&(Active(d)==uid||d.player==uid))
        && (pending==null||pending.player!=uid)
        && (Active(owner)==uid||!online.Values.Any(s=>s.activity is "playing" or "busy"));
    Offer? offer;
    string? session;

    static bool Private(IPAddress a) => a.GetAddressBytes() is
        [10,_,_,_] or [192,168,_,_] or [172,>=16 and <=31,_,_];

    static IEnumerable<UnicastIPAddressInformation> Interfaces() =>
        NetworkInterface.GetAllNetworkInterfaces().Where(n=>n.OperationalStatus==OperationalStatus.Up)
            .SelectMany(n=>n.GetIPProperties().UnicastAddresses)
            .Where(i=>Private(i.Address)&&i.PrefixLength>=8&&i.PrefixLength<=32);

    static bool ValidHost(string address) => address=="127.0.0.1" ||
        Interfaces().Any(i=>i.Address.ToString()==address);

    static bool LocalPeer(string host,IPAddress remote) =>
        host=="127.0.0.1" ? remote.Equals(IPAddress.Loopback) :
        Private(remote)&&Interfaces().Any(i=>i.Address.ToString()==host &&
            (i.Address.Equals(remote)||new System.Net.IPNetwork(
                new IPAddress(i.Address.GetAddressBytes().Zip(i.IPv4Mask.GetAddressBytes(),(x,y)=>(byte)(x&y)).ToArray()),
                i.PrefixLength).Contains(remote)));

    // Data already has a protected ACL for the service, SYSTEM and administrators.
    static void Save(string path,byte[] bytes)
    {
        string temp=path+".tmp";
        using(var f=new FileStream(temp,FileMode.Create,FileAccess.Write,FileShare.None))
        {
            f.Write(bytes);
            f.Flush(true);
        }
        File.Move(temp,path,true);
    }

    void Commit(Config next)
    {
        Save(file,JsonSerializer.SerializeToUtf8Bytes(next));
        state=next;
    }

    public async Task Start()
    {
        try
        {
            if(!File.Exists(file))return;
            state=JsonSerializer.Deserialize<Config>(File.ReadAllBytes(file))??throw new InvalidDataException();
            if(state.address==null||state.devices is not {Length: <=2}||
                state.devices.Any(d=>!Hex(d.id)||!Label(d.name)||!ValidPlayer(d.player)||!Guid.TryParseExact(d.installation,"D",out _))||
                state.devices.Select(d=>d.id).Distinct().Count()!=state.devices.Length)
                throw new InvalidDataException();
        }
        catch(Exception)
        {
            damaged=true;
            state=new("",false,[]);
            log("Device configuration unavailable. Network disabled.");
            return;
        }
        // At boot DHCP can finish after the Windows service starts. Wait for
        // this exact address, never substitute a different adapter or wildcard.
        if(state.enabled)
        {
            awaitingAddress=true;
            await Resume();
        }
    }

    // Called by the serialized control loop, even if the panel is closed.
    public bool Waiting=>state.enabled&&state.address!="127.0.0.1";
    long nextProbe;
    bool beaconError;
    public async Task Resume()
    {
        if(!state.enabled||Environment.TickCount64<nextProbe)return;
        nextProbe=Environment.TickCount64+1800;
        try
        {
            var old=state.address;
            var options=HomeNetwork.Nearby(old);
            string? target=null;
            if(state.binding is {} binding)
            {
                target=HomeNetwork.Select(binding,options);
                // Losing the router cache alone must not tear down a working socket.
                if(target==null&&app!=null&&options.Any(c=>c.Adapter==binding.Adapter&&
                    c.Address==old&&c.Home==null))return;
            }
            else if(ValidHost(old))
            {
                target=old;
                var exact=options.Where(c=>c.Address==old).ToArray();
                if(exact.Length==1&&exact[0].Home is {} home)
                {
                    lock(gate)Commit(state with {binding=new(exact[0].Adapter,home)});
                }
            }
            if(target!=old)
            {
                if(app!=null)await Stop();
                awaitingAddress=true;
                if(target==null)return;
                lock(gate)Commit(state with {address=target,previous=old});
                log("Home network address changed on verified adapter");
            }
            if(app==null)
            {
                awaitingAddress=false;
                await Listen();
                if(app==null){nextProbe=Environment.TickCount64+14000;return;}
            }
            if(state.devices.Length>0&&options.Any(c=>c.Address==state.address))
            {
                try{HomeNetwork.Announce(IPAddress.Parse(state.address));beaconError=false;}
                catch(SocketException){beaconError=true;}
            }
        }
        catch(Exception e) when(e is NetworkInformationException or IOException or UnauthorizedAccessException or SocketException)
        {
            nextProbe=Environment.TickCount64+8000;
            log("Home network check unavailable "+e.GetType().Name);
        }
    }

    X509Certificate2 Certificate()
    {
        if(!File.Exists(key))
        {
            if(state.devices.Length!=0)throw new InvalidDataException();
            using var rsa=RSA.Create(2048);
            var request=new CertificateRequest("CN=Reborn Server",rsa,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
            request.CertificateExtensions.Add(new X509BasicConstraintsExtension(false,false,0,true));
            request.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(new OidCollection {new("1.3.6.1.5.5.7.3.1")},false));
            var san=new SubjectAlternativeNameBuilder();
            san.AddDnsName("reborn-server.invalid");
            request.CertificateExtensions.Add(san.Build());
            var now=DateTimeOffset.UtcNow;
            using var cert=request.CreateSelfSigned(now.AddMinutes(-5),now.AddYears(3));
            Save(key,cert.Export(X509ContentType.Pfx));
        }
        var result=X509CertificateLoader.LoadPkcs12FromFile(key,null);
        if(result.HasPrivateKey && result.NotAfter>DateTime.Now)return result;
        result.Dispose();
        throw new InvalidDataException();
    }

    async Task Listen()
    {
        try
        {
            if(!ValidHost(state.address))throw new IOException();
            identity=Certificate();
            var builder=WebApplication.CreateSlimBuilder();
            builder.Logging.ClearProviders();
            builder.WebHost.ConfigureKestrel(k=>{
                k.AddServerHeader=false;
                k.Limits.MaxConcurrentConnections=12;
                k.Limits.MaxRequestBodySize=1024;
                k.Limits.MaxRequestHeadersTotalSize=4096;
                k.Limits.RequestHeadersTimeout=TimeSpan.FromSeconds(5);
                k.Limits.KeepAliveTimeout=TimeSpan.FromSeconds(5);
                k.Listen(IPAddress.Parse(state.address),Port,listen=>{
                    listen.Protocols=HttpProtocols.Http1;
                    listen.UseHttps(https=>{
                        https.ServerCertificate=identity;
                        https.SslProtocols=SslProtocols.Tls12|SslProtocols.Tls13;
                        https.HandshakeTimeout=TimeSpan.FromSeconds(5);
                    });
                });
            });
            app=builder.Build();
            app.Run(Handle);
            await app.StartAsync();
            log("Device listener ready");
        }
        catch(Exception e)
        {
            log("Device listener unavailable "+e.GetType().Name);
            await Stop();
        }
    }

    public async Task Stop()
    {
        awaitingAddress=false;
        var previous=app;
        lock(gate)
        {
            app=null;
            Cancel();
            online.Clear();
            session=null;
            offer=null;
        }
        if(previous!=null)
        {
            using var limit=new CancellationTokenSource(4_000);
            try{await previous.StopAsync(limit.Token);}
            catch(OperationCanceledException){}
            await previous.DisposeAsync();
        }
        identity?.Dispose();
        identity=null;
    }

    void Cancel(){replacement=null;pending=null;ticket=null;deadline=0;}
    // A restore requires a paused profile channel. Local commands are serialized
    // and sync-off already excludes in-flight transfers. Never restore during play.
    public bool CanRestore(string installation,long player)
    {
        lock(gate)
        {
            Expire();
            return !damaged && !state.devices.Any(d=>d.installation==installation &&
                (d.profiles || transfers.Contains(d.id) || online.ContainsKey(d.id)));
        }
    }

    void Expire()
    {
        long now=Environment.TickCount64;
        if(now>=deadline)Cancel();
        foreach(var id in online.Keys.ToArray())
            if(now-online[id].tick>=20_000)online.Remove(id);
        if(online.Count<2){offer=null;session=null;}
        if(offer!=null&&now-offer.tick>=150_000)offer=null;
    }

    public async Task<string> Local(JsonElement args, Func<string,long,string,Task> register)
    {
        try
        {
            var op=args.GetProperty("op").GetString();
            string value=args.GetProperty("value").GetString()??"";
            if(damaged&&op!="status")throw new InvalidDataException();
            if(op=="enable")
            {
                if(state.enabled||app!=null||!ValidHost(value))throw new InvalidOperationException();
                Commit(state with {enabled=true,address=value,binding=null,previous=null});
                nextProbe=0;beaconError=false;
                await Listen();
            }
            else if(op=="disable")
            {
                lock(gate)Commit(state with {enabled=false});
                await Stop();
                log("Device listener disabled");
            }
            if(op is "approve" or "approve-replacement")
            {
                Device selected;
                lock(gate)
                {
                    Expire();
                    if(pending==null||pending.id!=value||(replacement!=null)!=(op=="approve-replacement"))throw new InvalidOperationException();
                    selected=pending;
                }
                // Only a local administrator can reach this serialized command.
                // Existing (installation, local ID) is idempotent on retry.
                await register(selected.installation,long.Parse(selected.player),selected.nickname);
                lock(gate)
                {
                    Expire();
                    if(pending!=selected)throw new InvalidOperationException();
                    if(replacement is {} old)
                    {
                        if(transfers.Contains(old.id)||!state.devices.Contains(old))throw new InvalidOperationException();
                        Commit(state with {devices=state.devices.Select(d=>d==old?selected:d).ToArray()});
                        chosenProfiles.Remove(old.id);online.Clear();session=null;offer=null;
                    }
                    else Commit(state with {devices=[..state.devices,selected]});
                    Cancel();
                    log("Device approved "+value[..12]);
                }
            }
            lock(gate)
            {
                Expire();
                switch(op)
                {
                    case "enable" or "disable" or "status": break;
                    case "sync-on" or "sync-off" when !transfers.Contains(value)&&state.devices.Any(d=>d.id==value):
                        Commit(state with {devices=state.devices.Select(d=>d.id==value?d with {profiles=op=="sync-on"}:d).ToArray()});
                        Cancel();
                        if(op=="sync-off"&&chosenProfiles.Remove(value)){online.Remove(value);session=null;offer=null;}
                        log("Profile transfer "+op);break;
                    case "replace" when app!=null&&state.devices.Any(d=>d.id==value&&d.profiles):
                    case "invite" when app!=null&&state.devices.Length<2:
                        Cancel();
                        if(op=="replace")replacement=state.devices.Single(d=>d.id==value);
                        ticket=Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
                        attempts=5;
                        deadline=Environment.TickCount64+180_000;
                        log("Device enrollment opened");break;
                    case "cancel":
                        Cancel();log("Device enrollment cancelled");break;
                    case "approve" or "approve-replacement": break;
                    case "revoke" when !transfers.Contains(value)&&state.devices.Any(d=>d.id==value):
                        Commit(state with {devices=state.devices.Where(d=>d.id!=value).ToArray()});
                        chosenProfiles.Remove(value);online.Clear();session=null;offer=null;Cancel();
                        log("Device revoked "+value[..12]);break;
                    default:throw new InvalidOperationException();
                }
                string? card=ticket==null?null:$"RS1 {state.address} {identity!.GetCertHashString(HashAlgorithmName.SHA256).ToLowerInvariant()} {ticket}";
                if(card!=null&&replacement!=null)card="RS2 "+replacement.player+card[3..];
                return JsonSerializer.Serialize(new {ok=true,result=new {
                    state.address,state.enabled,active=app!=null,awaitingAddress,damaged,port=Port,
                    state.previous,automatic=state.binding!=null,beaconError,
                    addresses=Interfaces().Select(i=>i.Address.ToString()).Distinct().ToArray(),
                    devices=state.devices.Select(d=>new {d.id,d.name,d.player,d.nickname,d.installation,d.profiles,activePlayer=Active(d),online=online.ContainsKey(d.id),
                        activity=online.GetValueOrDefault(d.id)?.activity??"offline"}).ToArray(),
                    card,pending,replacing=replacement?.id,seconds=Math.Max(0,(deadline-Environment.TickCount64+999)/1000)
                }});
            }
        }
        catch(Exception e)
        {
            log("Device command refused "+e.GetType().Name);
            return """{"ok":false,"error":"Запрос недоступен. Обновите список и проверьте журнал."}""";
        }
    }

    static bool Hex(string? s)=>s is {Length:64} && s.All(char.IsAsciiHexDigitLower);
    static bool ValidPlayer(string? value)=>value!=null&&Regex.IsMatch(value,@"\A[1-9][0-9]{0,18}\z")&&long.TryParse(value,out _);
    static bool Label(string? s)=>s!=null&&Regex.IsMatch(s,@"\A[\p{L}0-9][\p{L}0-9 ._-]{0,39}\z");
    static string Field(JsonElement body,string key)=>body.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.String?v.GetString()!:"";

    async Task Handle(HttpContext ctx)
    {
        var req=ctx.Request;
        var res=ctx.Response;
        bool profile=req.Path.Value=="/v1/profile";
        res.StatusCode=403;
        res.Headers.CacheControl="no-store";
        res.Headers.Connection="close";
        if(!req.IsHttps||ctx.Connection.LocalIpAddress?.ToString()!=state.address||ctx.Connection.LocalPort!=Port||
           req.Method!="POST"||req.QueryString.HasValue||req.Headers.ContainsKey("Origin")||
           req.ContentLength is not >0||req.ContentLength>(profile?24_000_000:1024)||req.ContentType!="application/json"||
           ctx.Connection.RemoteIpAddress is not {} peer||!LocalPeer(state.address,peer))return;
        var auth=req.Headers.Authorization.ToString();
        if(!auth.StartsWith("Bearer ",StringComparison.Ordinal)||!Hex(auth[7..]))return;
        if(profile)
        {
            if(sync==null)return;
            var id=Convert.ToHexStringLower(SHA256.HashData(Convert.FromHexString(auth[7..])));
            Device? owner;
            lock(gate)
            {
                owner=state.devices.SingleOrDefault(d=>d.id==id&&d.profiles);
                if(owner==null||app==null||!state.enabled||!transfers.Add(id))return;
            }
            try
            {
                var feature=ctx.Features.Get<Microsoft.AspNetCore.Http.Features.IHttpMaxRequestBodySizeFeature>();
                if(feature==null||feature.IsReadOnly)return;
                feature.MaxRequestBodySize=24_000_000;
                using var limit=CancellationTokenSource.CreateLinkedTokenSource(ctx.RequestAborted);
                limit.CancelAfter(30000);
                using var packet=await JsonDocument.ParseAsync(req.Body,new JsonDocumentOptions{MaxDepth=10},limit.Token);
                var body=packet.RootElement;
                if(body.ValueKind!=JsonValueKind.Object||Field(body,"player")!=owner.player)return;
                lock(gate)if(app==null||!state.enabled||!state.devices.Contains(owner))return;
                bool multi=Field(body,"op")=="w4.4";
                bool binding=multi&&Field(body,"action")=="bind";
                string target=multi?Field(body,"account"):owner.player;
                lock(gate)
                {
                    Expire();
                    if(binding ? !Available(owner,target) : multi && Active(owner)!=target){res.StatusCode=422;return;}
                }
                var reply=await sync(new {owner.installation,owner.player,body});
                if(!reply.GetProperty("ok").GetBoolean()){res.StatusCode=422;return;}
                if(binding && !(body.TryGetProperty("args",out var transferArgs) &&
                    transferArgs.ValueKind == JsonValueKind.Object && transferArgs.TryGetProperty("transfer",out _)))
                {
                    lock(gate)
                    {
                        if(!state.devices.Contains(owner)||!Available(owner,target)||
                           Field(reply.GetProperty("result"),"account")!=target){res.StatusCode=422;return;}
                        if(Active(owner)!=target)
                        {
                            chosenProfiles[owner.id]=target;
                            online.Remove(owner.id);session=null;offer=null;
                        }
                    }
                }
                res.StatusCode=200;
                await res.WriteAsJsonAsync(reply.GetProperty("result"),limit.Token);
            }
            catch(JsonException){ctx.Abort();}
            catch(Exception e){log("Profile transfer unavailable "+e.GetType().Name);ctx.Abort();}
            finally{lock(gate)transfers.Remove(id);}
            return;
        }
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(ctx.RequestAborted);
        timeout.CancelAfter(5000);
        try
        {
            using var doc=await JsonDocument.ParseAsync(req.Body,new JsonDocumentOptions{MaxDepth=3},timeout.Token);
            if(doc.RootElement.ValueKind!=JsonValueKind.Object)return;
            object? result;
            lock(gate)
            {
                if(app==null||!state.enabled)return;
                Expire();
                result=Dispatch(req.Path.Value,auth[7..],peer.ToString(),doc.RootElement);
            }
            if(result==null)return;
            if(req.Path.Value=="/v1/bots")
            {
                if(roster==null || result is not Device approved)return;
                try
                {
                    var reply=await roster().WaitAsync(timeout.Token);
                    if(!reply.GetProperty("ok").GetBoolean()){res.StatusCode=503;return;}
                    lock(gate)if(!state.enabled||app==null||!state.devices.Contains(approved))return;
                    var snapshot=reply.GetProperty("result");
                    result=new {schema=1,revision=snapshot.GetProperty("revision"),
                        token=snapshot.GetProperty("token"),bots=snapshot.GetProperty("bots")};
                }
                catch(Exception){ctx.Abort();return;}
            }
            if(req.Path.Value=="/v1/result")
            {
                if(save==null||!await save(result)){res.StatusCode=503;return;}
                result=new {status="stored"};
            }
            res.StatusCode=200;
            await res.WriteAsJsonAsync(result,timeout.Token);
        }
        catch(JsonException){}
        catch(OperationCanceledException){ctx.Abort();}
    }

    string PairId()=>PairId(Active(state.devices[0]),Active(state.devices[1]));
    string PairId(string left,string right)=>Convert.ToHexStringLower(SHA256.HashData(
        System.Text.Encoding.ASCII.GetBytes(state.devices[0].id+state.devices[1].id+
        (state.devices[0].player==left && state.devices[1].player==right ? "" : ":"+left+":"+right))));

    object? Report(Device sender, JsonElement body)
    {
        if(state.devices.Length!=2)return null;
        string p1=Field(body,"p1"), p2=Field(body,"p2"), player=Field(body,"player");
        if(!ValidPlayer(p1)||!ValidPlayer(p2)||p1==p2||(player!=p1&&player!=p2))return null;
        var peer=state.devices.Single(d=>d!=sender);
        var first=player==p1?sender:peer;
        var second=first==sender?peer:sender;
        // The session pair binds both installation identities in device order.
        // A delayed report must never be rebound to the current selection.
        var original=first==state.devices[0]?PairId(p1,p2):PairId(p2,p1);
        if(Field(body,"pair")!=original)return null;
        bool historical=Active(first)!=p1||Active(second)!=p2;
        if(historical && (!first.profiles||!second.profiles))return null;
        long? finished_ms=null;
        if(body.TryGetProperty("finished_ms",out var value))
        {
            if(value.ValueKind!=JsonValueKind.Number||!value.TryGetInt64(out long stamp)
                ||stamp<1577836800000L||stamp>DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()+300000)return null;
            finished_ms=stamp;
        }
        var match_id=Field(body,"match_id");
        if(!Guid.TryParseExact(match_id,"D",out var match)||match==Guid.Empty||match.ToString()!=match_id)return null;
        int Number(string key)=>body.TryGetProperty(key,out var v)&&v.ValueKind==JsonValueKind.Number
            &&v.TryGetInt32(out var n)?n:-1;
        int a=Number("a"),b=Number("b"),seconds=Number("seconds"),f1=Number("f1"),f2=Number("f2");
        string winner=Field(body,"winner"),reason=Field(body,"reason");
        if(a is <0 or >2||b is <0 or >2||seconds is <0 or >86400||
           f1 is not (0 or 2 or 4 or 8 or 16 or 32)||f2 is not (0 or 2 or 4 or 8 or 16 or 32)||
           winner is not ("p1" or "p2" or "draw")||reason is not ("completed" or "conceded"))return null;
        return new {match_id,first=new {first.installation,player=p1},
            second=new {second.installation,player=p2},side=sender==first?1:2,finished_ms,historical,
            winner,reason,a,b,seconds,f1,f2};
    }

    object? Dispatch(string? path,string token,string remote,JsonElement body)
    {
        var id=Convert.ToHexStringLower(SHA256.HashData(Convert.FromHexString(token)));
        if(path=="/v1/enroll")
        {
            if(ticket==null)return null;
            var name=Field(body,"name");
            string selected=Field(body,"player"), nickname=Field(body,"nickname").Trim(), installation=Field(body,"installation");
            if(!ValidPlayer(selected)||nickname.Length is <1 or >40||nickname.Any(char.IsControl)||
               !Guid.TryParseExact(installation,"D",out var guid)||guid.ToString()!=installation||
               !Label(name)||state.devices.Any(d=>d.id==id||(d!=replacement&&(d.player==selected||Active(d)==selected||d.installation==installation)))||
               (replacement!=null&&replacement.player!=selected)||!Hex(Field(body,"ticket"))||
               !CryptographicOperations.FixedTimeEquals(Convert.FromHexString(ticket),Convert.FromHexString(Field(body,"ticket"))))
            {
                // Only classify requests while a ticket is live (five attempts maximum).
                log("Device enrollment rejected: invalid ticket, profile or duplicate device");
                if(--attempts==0){Cancel();log("Device enrollment attempts exhausted");}
                return null;
            }
            ticket=null;
            pending=replacement is {} original ? original with {id=id,name=name}
                : new Device(id,name,selected,nickname,installation);
            log("Device pending "+id[..12]);
            return new {status="pending",id};
        }
        if(path=="/v1/check"&&pending?.id==id)return new {status="pending"};
        var device=state.devices.SingleOrDefault(d=>d.id==id);
        if(device==null)return null;
        if(path=="/v1/bots")
        {
            // Read only. No presence, profile selection or transfer side effects.
            var requester=Field(body,"player");
            return body.EnumerateObject().Count()==2 && Field(body,"schema")=="1" &&
                (requester==Active(device)||requester==device.player) ? device : null;
        }
        if(path=="/v1/result")return Report(device,body);
        // A launcher returning to its original non-W4 profile sends presence without a bind.
        if(path=="/v1/presence" && Field(body,"player")==device.player &&
           Active(device)!=device.player && !transfers.Contains(id) && Available(device,device.player))
        {
            chosenProfiles.Remove(id);
            online.Remove(id);session=null;offer=null;
        }
        if(Field(body,"player")!=(path=="/v1/check"?device.player:Active(device)))return null;
        if(path=="/v1/check")return new {status="linked",device.installation};
        if(path=="/v1/leave")
        {
            online.Remove(id);Expire();
            return new {status="offline"};
        }
        if(path!="/v1/presence")return null;
        var player=Field(body,"player");
        if(!Regex.IsMatch(player,@"\A[1-9][0-9]{0,18}\z")||!long.TryParse(player,out _))return null;
        var other=online.FirstOrDefault(x=>x.Key!=id).Value;
        if(other?.player==player)return null;
        bool host=state.devices[0].id==id;
        bool changed=online.TryGetValue(id,out var old)&&(old.player!=player||old.address!=remote);
        // A late offer must not refresh presence or disrupt a more recent pair.
        if(body.TryGetProperty("invitation",out var supplied))
        {
            if(!host||changed||session==null||Field(body,"session")!=session||
               supplied.ValueKind!=JsonValueKind.String)return null;
            string invitation=supplied.GetString()!;
            if(invitation=="")offer=null;
            else if(Regex.IsMatch(invitation,@"\AR1-[0-9a-f]{64}-[0-9a-f]{32}\z"))
                offer=new Offer(invitation,Environment.TickCount64);
            else return null;
        }
        if(changed){session=null;offer=null;}
        var activity=Field(body,"activity");
        online[id]=new Seen(player,remote,Environment.TickCount64,
            activity is "menu" or "playing" or "busy" ? activity : "online");
        if(other==null)return new {status="waiting"};
        session??=Guid.NewGuid().ToString("D");
        return new {status="paired",session,pair=PairId(),role=host?"host":"join",peer=other.player,
            address=host?remote:other.address,invitation=host?null:offer?.invitation};
    }
}

