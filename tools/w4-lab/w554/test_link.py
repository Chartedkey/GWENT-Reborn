"""Exercise the actual TLS DeviceLink adapter with a temporary local installation."""
from pathlib import Path
import subprocess
import sys
import tempfile

tools=Path(sys.argv[1]).resolve()/'tools'
server=Path(sys.argv[2]).resolve()/'tools/reborn-server'
sys.path[:0]=[str(tools),str(tools/'w45'),str(tools/'lan-core'),str(Path(__file__).resolve().parents[1])]
import linked
import w44_profiles as menu
import multi_client as m
import first_local as local
from capacity_link import listener, check

with tempfile.TemporaryDirectory() as home:
    root=Path(home).resolve()
    (root/'Profiles/ServerData').mkdir(parents=True)
    catalog=menu.command(root,'list')
    choice=catalog['decks'][-1]['key']
    check(menu.command(root,'begin',catalog['catalog'],choice,'Первый')['saved'],'create')
    uid=m.active(root)
    game=local.LocalGame(root,uid)
    game.sync()
    pack=game.execute('open')
    game.execute('choose',opening=pack['opening'],index=1)
    game.device.manage(dict(kind="equip",value=40001),at=m.now())
    game.sync()
    expected=game.device.view(m.now())['data']
    subprocess.run(['dotnet','build',str(server/'proof-link/Test.csproj'),'-c','Release',
                    '-o',str(root/'out'),'--disable-build-servers','-p:NuGetAudit=false'],
                   check=True,timeout=180)
    host=['dotnet',str(root/'out/Test.dll'),sys.executable,str(server/'windows/core.py')]
    with listener(host,root) as cfg:
        cfg['installation']=linked.request(cfg,'check',{})['installation']
        play=m.for_play(root,cfg,uid)
        check(play['w4_anchor']==cfg['player'] and play['player']==str(uid),'identity')
        check(not local.pending(root,uid),'local marker')
        again=m.Session(root,cfg,uid)
        check(again.owner[2]==play['w4'],'stable account')
        check(not again.sync()['conflicts'],'conflict')
        check(again.device.view(m.now())['data']==expected,'changed data')
        check(again.device.view(m.now())['collection48']['appearance']=={'Avatar':40001}, 'lost avatar')
        again.device.manage(dict(kind='equip',value=30000), at=m.now())
        check(not again.sync()['conflicts'], 'border rejected')
        final=m.Session(root,cfg,uid)
        final.sync()
        check(final.device.view(m.now())['collection48']['appearance']=={'Avatar':40001,'Border':30000}, 'lost border')
        print('PASS first collection over authenticated DeviceLink and second login')
        # The real HTTPS response must reach both UI/game readers without credentials.
        from unittest.mock import patch
        from hashlib import sha256
        import json
        state=root/'Settings/LAN'
        state.mkdir(parents=True,exist_ok=True)
        device=state/'Device.v1'
        device.write_bytes(b'protected-test-marker')
        check(linked._sync_roster(state,play),'real DeviceLink roster')
        cache=state/'Casual.v1'
        previous=cache.read_bytes()
        assert cfg['token'].encode() not in previous and cfg['pin'].encode() not in previous
        assert 'Стратег'.encode() in previous
        for failure in (linked.Rejected(),OSError("offline")):
            with patch.object(linked,'request',side_effect=failure):
                assert not linked._sync_roster(state,play)
                assert cache.read_bytes()==previous
        from copy import deepcopy
        snapshot=linked.request(play,'bots',{'schema':'1'})
        assert len(snapshot['bots'])==26
        def send(rows):
            data=json.dumps([74,rows],sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
            reply=dict(schema=1,token=sha256(data).hexdigest(),revision=74,bots=rows)
            with patch.object(linked,'request',return_value=reply):
                return linked._sync_roster(state,play)
        for key,value in [('style',8),('tier','?'),('decks',[]),('name','!'),('id','unknown'),
                          ('decks',snapshot['bots'][1]['decks'])]:
            rows=deepcopy(snapshot['bots'])
            rows[0][key]=value
            assert not send(rows) and cache.read_bytes()==previous
        rows=deepcopy(snapshot['bots'])
        for b in rows:
            b['enabled']=False
        assert not send(rows)
        rows[5].update(enabled=True,tier='Normal',name='Ёжик-7',style=6,decks=rows[5]['decks'][:1])
        assert send(rows)
        tests=Path(__file__).resolve().parents[2]/'w5-lab/opponents/tests/Tests.csproj'
        subprocess.run(['dotnet','run','--project',str(tests),'-c','Release','--no-build','-p:UseAppHost=false','--','--roster',str(root)],check=True)
        linked._forget_roster(state)
        assert not cache.exists()
