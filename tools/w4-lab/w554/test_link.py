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
