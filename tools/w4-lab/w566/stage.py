"""Apply W5.6.6 to disposable Windows test.64, macOS test.51 and server 0.2.21 trees."""
import sys, hashlib
from pathlib import Path
here = Path(__file__).resolve().parent

def edit(p,old,new):
    s=p.read_text(encoding='utf8')
    if s.count(old)!=1: raise ValueError((p,old,s.count(old)))
    p.write_text(s.replace(old,new),encoding='utf8')

def piece(name):
    return (here/name).read_text(encoding='utf8')

def server(root):
    base=root/'tools/reborn-server'
    service=base/'windows/w4/service_progress.py'
    edit(service,"ACTIONS = frozenset(('open',", "ACTIONS = frozenset(('open_premium', 'open',")
    edit(service,'    def operation(self, installation, player, body):',
         piece('season_keg.inc')+'    def operation(self, installation, player, body):')
    edit(service,'return dict(opening=economy.pending(self.lab, *session))','return dict(opening=economy.pending(self.lab, *session), premium_v1=True)')
    edit(base/'profile_data.py','decks=decks, kegs=data["inventory"].get("1",0),',
        'decks=decks, kegs=data["inventory"].get("1",0), premium_kegs=data["inventory"].get("900001",0),')
    panel=base/'windows-panel/Server.cs'
    edit(panel,'int crowns=0,string[]? tasks=null)','int crowns=0,string[]? tasks=null,long premium_kegs=0)')
    edit(panel,'Бочки   {kegs:N0}',r'Обычные бочки   {kegs:N0}\nЗолотые бочки   {premium_kegs:N0}')

def client(root,platform):
    tools=root/'tools'
    w=tools/'w45'
    r=w/'w46_runtime.py'
    edit(tools/'lan-core/linked.py',"'pending', 'buy', 'open', 'choose',","'pending', 'buy', 'open', 'open_premium', 'choose',")
    edit(w/'w4_client.py',"require(action in ('open', 'choose',","require(action in ('open', 'open_premium', 'choose',")
    edit(r,'        self.keg_slots = []','''        self.premium_slots = []
        self.next_premium = self.FIRST_PREMIUM
        self.keg_slots = []''')
    edit(r,'    def open_keg(self, item):\n',piece('slots.inc'))
    edit(r,"                            handler.opening = self.client.call('pending')['opening']", """                            status = self.client.call('pending')
                            handler.opening = status['opening']
                            handler.premium_ready = status.get('premium_v1') is True""")
    edit(r,"                        row['id'] = slot","""                        row['id'] = slot
                    items = self.reward_rows(uid, getattr(handler, 'premium_ready', False)) + items""")
    bridge=w/'game_bridge.py'
    edit(bridge,"            offers = self.pack(key)['offers']", "            pack = self.pack(key)\n            offers = pack['offers']")
    # Keep test-only code isolated. Trace server operations on both clients without identifiers.
    if platform=='mac':
        edit(bridge,'class Bridge:',piece('events.inc')+'class Bridge:')
        edit(bridge,"            cards = [dict(id=i, is_hidden=False) for i in offers]", """            if pack.get('action')=='open_premium':
                _keg_trace('offer',offers)
            cards = [dict(id=i, is_hidden=False) for i in offers]""")
        edit(bridge,"                pack = self.open_keg(int(consume[1]))","""                pack = self.open_keg(int(consume[1]))
                if pack.get('action')=='open_premium': _keg_trace('open_premium')""")
        edit(bridge,"            return handler.collection_response([cards[i] for i in receipt['instances']])","""            if pack.get('action')=='open_premium': _keg_trace('saved',receipt.get('cards',[]))
            return handler.collection_response([cards[i] for i in receipt['instances']])""")
        diag=tools/'diagnostic_export.py'
        edit(diag,'def structured(line, source):',piece('filter.inc')+'def structured(line, source):')
        edit(diag,'value = casual_event(content, source)','value = keg_event(content, source) or casual_event(content, source)')
    else:
        for verb in ('offer','saved'):
            guard="if getattr(self.client,'reward_item',None) is not None:\n                _keg_trace('"+verb+"'"
            edit(bridge,guard,guard.replace('is not None:',"is not None or pack.get('action')=='open_premium':"))
        edit(bridge,"                if reward is not None:", "                if reward is not None or pack.get('action')=='open_premium':")
        edit(bridge,"if reward==int(consume[1]) else", "if pack.get('action')=='open_premium' else")
    caption(root,platform)

def caption(root,platform):
    data=(here/'RebornKegGold.dll').read_bytes()
    pin=hashlib.sha256(data).hexdigest()
    if pin != '3f1478690db22fda3d08ac52f9170c8c7b10d8bbdb7d62bb4feccca9e254d2c2': raise ValueError('Caption module mismatch')
    (root/'tools/RebornKegGold.dll').write_bytes(data)
    if platform=='mac':
        edit(root/'mac/app/build.sh','"$root/tools/RebornOffline.dll"',
             '"$root/tools/RebornOffline.dll" "$root/tools/RebornKegGold.dll"')
        path=root/'mac/prototype.py'
        marker='@contextlib.contextmanager\ndef offline_panel('
        edit(path,marker,piece('mac.inc').replace('__HASH__',pin)+marker)
        edit(path,'offline_panel(storage,lan) as panel_uid:', 'offline_panel(storage,lan) as panel_uid, gold_caption(storage,lan) as gold_uid:')
        edit(path,'panel_uid=""):', 'panel_uid="", gold_uid=""):')
        edit(path,'panel_uid=panel_uid)', 'panel_uid=panel_uid, gold_uid=gold_uid)')
        edit(path,'    env["REBORN_OFFLINE_PANEL"] = panel_uid if not lan else ""','''    env["REBORN_OFFLINE_PANEL"] = panel_uid if not lan else ""
    env["REBORN_KEG_VISUAL"] = gold_uid if lan else ""''')
        edit(root/'mac/launch_options.py','        print("[Casual] wine_env_ok", flush=True)','''        env["REBORN_KEG_VISUAL"] = os.environ.get("REBORN_KEG_VISUAL","") if {lan!r} else ""
        print("[Casual] wine_env_ok", flush=True)''')
        return
    win=root/'windows'
    form=win/'Launcher/LauncherForm.cs'
    s=form.read_text(encoding='utf8')
    for start,end in [('        if (catalog.Profiles.Length > 0)\n            panel.Controls.Add(new Button { Text = T("Проверить оформление бочки',
                       '        panel.Controls.Add(new Button { Text = T("Новый профиль, синхронизация'),
                      ('        if (response == DialogResult.TryAgain)\n','        if (response == DialogResult.Ignore)')]:
        a=s.index(start)
        edit(form,s[a:s.index(end,a)],'')
        s=form.read_text(encoding='utf8')
    gs=win/'Core/GoldSession.cs'
    edit(gs,'a296d9f5cc3c6d97a470a359c330208bf144912d07b01a649916df6a4000383a',pin)
    edit(gs,'    internal static GoldSession? TryAttach(string package, PortableStorage storage, string status)','''    internal static GoldSession? TryAttach(string package, PortableStorage storage, string status)
        => Attach(package,storage,status);
    internal static GoldSession? Server(string package, PortableStorage storage)
        => Attach(package,storage,null);
    private static GoldSession? Attach(string package, PortableStorage storage, string? status)''')
    edit(gs,'            using var doc = JsonDocument.Parse(status);','''            string? owner = "server";
            if (status != null) {
            using var doc = JsonDocument.Parse(status);''')
    edit(gs,'            var owner = field.GetString();','            owner = field.GetString();')
    edit(gs,'            const string name = "RebornKegGold.dll";','''            }
            const string name = "RebornKegGold.dll";''')
    r=win/'Core/OfflineRuntime.cs'
    edit(r,'            using var gold = storage != null', '''            using var gold = storage != null && lanProfile && lan?.Player != null
                ? GoldSession.Server(package,storage)
                : storage != null''')
    edit(r,'if (goldOwner != null && lan == null && !lanProfile)', 'if (goldOwner != null && ((lan != null && lanProfile && goldOwner == "server") || (lan == null && !lanProfile && goldOwner != "server")))')

if __name__=='__main__':
    root,platform=Path(sys.argv[1]),sys.argv[2]
    if platform=='server':server(root)
    elif platform in ('windows','mac'):client(root,platform)
    else: raise ValueError(platform)
