"""Run against disposable copies of both pinned trees before packaging."""
from pathlib import Path
import runpy
import shutil
import sys
HERE = Path(__file__).resolve().parent
LAB = HERE.parent
DRAW = LAB / 'w553'


def edit(path, old, new, count=1):
    s=path.read_text(encoding="utf-8")
    if s.count(old)!=count:
        raise ValueError(f"{path}: expected {count}, found {s.count(old)} of {old[:90]}")
    path.write_text(s.replace(old,new), encoding="utf-8")


def rules(folder):
    shutil.copyfile(DRAW/'solo_draws.py',folder/'solo_draws.py')
    shutil.copyfile(HERE/'solo.py',folder/'solo.py')
    runpy.run_path(str(DRAW/'prepare_solo.py'))['stage'](folder)


def server(root):
    win=root/'tools/reborn-server/windows'
    w=win/'w4'
    rules(w)
    shutil.copyfile(HERE/'first_import.py',w/'first_import.py')
    edit(w/'service_progress.py',"            return self.bind(installation, local, body['profile'], body['args'])",
         """            if 'transfer' in body['args']:
                from first_import import handle
                return handle(self,installation,player,local,body['profile'],body['args'])
            return self.bind(installation, local, body['profile'], body['args'])""")
    # Transfer probes must obey the same device/account permission checks,
    # without changing the active player until an actual bind.
    edit(win/'DeviceLink.cs','                if(binding)\n                {',
         '''                if(binding && !(body.TryGetProperty("args",out var transferArgs) &&
                    transferArgs.ValueKind == JsonValueKind.Object && transferArgs.TryGetProperty("transfer",out _)))
                {''')


def client(root,base):
    tools=root/'tools'
    w=tools/'w45'
    original=base/'tools/reborn-server/windows/w4'
    for name in ('progression.py','matches.py','rewards.py','quests.py','delivery.py','economy.py','kegs.py','pool.json','candidates.json'):
        shutil.copyfile(original/name,w/name)
    rules(w)
    shutil.copyfile(HERE/'first_local.py',w/'first_local.py')
    profile=tools/'w44_profiles.py'
    edit(profile,"    if operation in ('sync', 'resume'):", """    if operation in ('sync', 'resume', 'cancel-transfer'):""")
    edit(profile,'        from multi_client import command as synchronize',"""        if operation=='cancel-transfer':
            from multi_client import active, vault, request
            from first_local import handoff
            uid=int(args[0])
            require(uid==active(root))
            config=parse(vault(path_at(root,'Settings/LAN/Device.v1')))
            remote=handoff(root,uid,config,request,cancel=True)
            return dict(saved=remote is None,refresh=False,name=None)
        from multi_client import command as synchronize""")
    edit(profile,"    require(operation in ('list', 'create', 'remove', 'restore'),",
         """    progression = operation == 'begin'
    if progression:
        operation = 'create'
    require(operation in ('list', 'create', 'remove', 'restore'),""")
    edit(profile,'            active = create(db, rows, *args)',"""            active = create(db, rows, *args)
            if progression:
                import sys
                from pathlib import Path
                tools=Path(__file__).resolve().parent
                sys.path[:0]=[str(tools/'w45'),str(tools/('lan' if (tools/'lan').is_dir() else 'lan-core'))]
                from first_local import create as begin
                begin(root,db,active,args[2].strip(),args[1])""")
    edit(profile,'    payload = read_account(db, uid)\n    require(digest(payload) == token)',"""    payload = read_account(db, uid)
    if not payload['sync'] and exists(db,'reborn_solo_v1') and db.execute(
            "SELECT 1 FROM reborn_solo_v1 WHERE uid=?",(uid,)).fetchone():
        raise ValueError('Сначала синхронизируйте автономный профиль. Его журнал нужен для восстановления.')
    require(digest(payload) == token)""")
    runtime=w/'w46_runtime.py'
    edit(runtime,"    if not registered(root, uid):", """    from first_local import pending, LocalGame
    if pending(root,uid):
        require(scope['BIND_HOST']=='127.0.0.1' and not os.environ.get('REBORN_LAN_HTTP'))
        client=LocalGame(root,uid)
        client.sync()
        bridge=Pilot(client)
        bridge.install(scope)
        return bridge
    if not registered(root, uid):""")
    edit(w/'reports.py','    if not registered(root, uid):',"""    from first_local import pending, LocalGame
    if pending(root,uid):
        require(folder==path_at(root,f'Profiles/History/ByProfile/{uid}'))
        LocalGame(root,uid).sync()
        return
    if not registered(root, uid):""")
    multi=w/'multi_client.py'
    edit(multi,"        name, marker, digest = local(self.game, uid)", """        from first_local import pending, handoff
        imported=None
        if pending(self.game,uid):
            imported=handoff(self.game,uid,config,transport)
            require(imported is not None)
        name, marker, digest = local(self.game, uid)""")
    edit(multi,"            profile = None\n            choice = starter(uid, digest)", """            if imported:
                profile=imported
                args=dict(nickname=name)
            else:
                profile = None
                choice = starter(uid, digest)""")
    for line in ["# Original starters can still bind against a pre-W4.11 server.",
                 "catalog = progression.LEGACY_VERSION if choice in progression.LEGACY else progression.VERSION",
                 "args = dict(nickname=name, catalog=catalog, choice=choice, digest=digest)"]:
        edit(multi,'            '+line,'                '+line)
    edit(multi,'    if not registered(root, uid):',"""    from first_local import pending
    if pending(root,uid):
        session=Session(root,config,uid)
        session.sync()
        return dict(session.config, w4=session.owner[2], w4_anchor=config['player'])
    if not registered(root, uid):""")
    edit(multi,"    elif not marker:\n        try:", """    elif not marker:
        from first_local import pending
        if pending(root,uid):
            return dict(id=uid,name=name,mode='starter')
        try:""")
    edit(tools/'profile_sync.py',"            if multi_client.registered(root, uid):", """            from first_local import pending
            if pending(root,uid) and intent!='sync':
                return {'code':'consent-required'}
            if multi_client.registered(root, uid) or pending(root,uid):""")
    edit(tools/'lan-core/linked.py',"    await asyncio.to_thread(vault, path, json.dumps(config).encode())\n    return config",
         """    await asyncio.to_thread(vault, path, json.dumps(config).encode())
    root=state.parent.parent
    if (root/'Profiles/W4').is_dir():
        tools = Path(__file__).resolve().parents[1]
        sys.path[:0]=[str(tools),str(tools/'w45')]
        from first_local import pending
        if pending(root,int(data['player'])):
            from multi_client import for_play
            return await asyncio.to_thread(for_play,root,config,int(data['player']))
    return config""")


if __name__=='__main__':
    mode,root,*extra=sys.argv[1:]
    if mode=='server':
        server(Path(root))
    elif mode=='client':
        client(Path(root),Path(extra[0]))
        runpy.run_path(str(HERE/'ui.py'))['install'](Path(root),edit,extra[1])
    else:
        raise ValueError(mode)
