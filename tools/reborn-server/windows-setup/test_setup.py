"""Fresh disposable Windows runners only. No game or user directories."""
import json
import zipfile
import secrets
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

assert os.name == 'nt' and os.environ.get('GITHUB_ACTIONS') == 'true'
temp = Path(os.environ['RUNNER_TEMP'])
setup = Path('candidate/RebornServerSetup.exe').resolve()
volume = temp.anchor
assert volume.lower() != Path(os.environ['SystemRoot']).anchor.lower()
os.environ['REBORN_CI_VOLUME'] = volume
root = Path(volume) / 'Reborn Server'
home = root / 'App'
state = root / 'Data'
link = root / 'Reborn Server.lnk'
legacy = [Path(os.environ['ProgramFiles']) / 'Reborn Server W1',
          Path(os.environ['ProgramFiles']) / 'Reborn Server Updates',
          Path(os.environ['ProgramData']) / 'RebornServerW1',
          Path(os.environ['ProgramData']) / 'Microsoft/Windows/Start Menu/Programs/Reborn Server.lnk']
assert not root.exists() and not any(p.exists() for p in legacy)
proof = temp / 'panel-proof'
proof.mkdir(exist_ok=True)
(proof / 'synthetic-only').touch()
cli = home / 'RebornServer.exe'
assert not state.exists() and not home.exists()


def run(*args, fail=False):
    p = subprocess.run([str(arg) for arg in args], timeout=170, capture_output=True)
    if (p.returncode != 0) != fail:
        failure = proof / 'failure.txt'
        if failure.exists():
            print(failure.read_text(encoding='utf-8'))
        raise RuntimeError((args, p.returncode, p.stdout, p.stderr))
    return p.stdout.decode('utf-8-sig').strip()


def result(*args):
    return json.loads(run(cli, *args))['result']


try:
    os.environ['REBORN_CI_CANCEL'] = '1'
    run(setup, '--ci')
    assert not root.exists()
    del os.environ['REBORN_CI_CANCEL']
    root.mkdir()
    sentinel = root / 'unrelated.txt'
    sentinel.write_text('protected')
    run(setup, '--ci', fail=True)
    assert sentinel.read_text() == 'protected' and list(root.iterdir()) == [sentinel]
    sentinel.unlink()
    root.rmdir()
    print('PASS cancelled picker and refusal to overwrite foreign folder', flush=True)
    run(setup, '--ci')
    assert result('overview')['profiles'] == 0
    assert link.is_file()
    assert (state/'reborn-server.sqlite3').is_file()
    assert (root/'Logs/host.log').exists() and (root/'Logs/core.log').exists()
    assert not any(p.exists() for p in legacy)
    print('PASS single root',root,flush=True)
    print('PASS clean install, first start, empty database and shortcut', flush=True)
    a,b = [result('profile-create',uuid4(),2**63-1,name) for name in ('Тест Windows','Test Mac')]
    match = temp / 'test-result.json'
    mid,origin = str(uuid4()),str(uuid4())
    for p in (a,b):
        match.write_text(json.dumps(dict(origin_id=origin,match_id=mid,p1=a['id'],p2=b['id'],reporter=p['id'],
            outcome=dict(winner='p1',rounds=[2,1],reason='completed'))))
        result('receipt',match)
    # Populate the isolated WPF screenshot fixture through the same storage operation.
    sys.path.insert(0,str((home/'tools/reborn-server/windows').resolve()))
    from core import connection, friend_result
    first,second = [dict(installation=p['installation_id'],player=str(p['local_id'])) for p in (a,b)]
    mid = str(uuid4())
    with connection(state/'reborn-server.sqlite3') as db:
        for side in (1,2):
            friend_result(db,match_id=mid,first=first,second=second,side=side,winner='p1',
                          reason='completed',a=2,b=1,f1=4,f2=32,seconds=364)
    from profile_data import exchange, encode
    data = dict(cards=[], decks=[], next_card_id=1, inventory={}, experience=100,
                currencies=[dict(currency=dict(id=i, name=v), amount=1, expiration=[])
                            for i,v in enumerate(("Gold","Scraps","Powder"),1)])
    with connection(state/'reborn-server.sqlite3') as db:
        head=[0,""]
        for xp in (100,200):
            data["experience"]=xp
            head=exchange(db,str(a['installation_id']),str(a['local_id']),
                          dict(op="publish",player=str(a['local_id']),profile=a['id'],
                               base=head,data=data,digest=encode(data,a['local_id'])[1]))["head"]
    sys.path.append(str(Path(__file__).resolve().parents[1]/'windows'))
    from test_progress import seed_casual
    game = seed_casual(state,b)
    assert result('history',b['id'],'casual','1')['items'][0]['match_id']==game
    before = result('profile-list')
    assert len(before)==2
    saved = result('backup')
    restored = Path(result('restore',saved['name'])['database'])
    assert restored.is_relative_to(root / 'Restored') and restored.is_file()
    fake_password, fake_token = secrets.token_hex(18), secrets.token_hex(32)
    with (root / 'Logs' / 'core.log').open('a', encoding='utf-8') as log:
        log.write(f"Synthetic password={fake_password} token={fake_token}\n")
    run('pwsh', '-NoProfile', '-NonInteractive', '-File', Path(__file__).with_name('test_share.ps1'))
    with zipfile.ZipFile(proof / 'synthetic.zip') as archive:
        assert archive.namelist()==["diagnostics.txt"] and archive.testzip() is None
        report = archive.read('diagnostics.txt').decode("utf-8-sig")
        assert "18765" in report and "0.2.21" in report
        forbidden = [fake_token, fake_password, str(root), "RS1 ", "RS2 ", "Bearer "]
        for player in before:
            forbidden.extend(str(player[field]) for field in ("nickname","id","local_id","installation_id"))
        assert not any(marker in report for marker in forbidden)
    print("PASS diagnostic ZIP single file, credential canaries, profile identifiers, names and path excluded")
    print('PASS WPF mapped drive to UNC, local SMB delivery after SCM restart, DPAPI, digest', flush=True)
    assert json.loads(run(cli,'health'))['status']=='ok'
    assert all((proof/(name+'.png')).stat().st_size>10000 for name in ('compact','overview','bots','profiles','history','recovery','backups','journal','settings'))
    print('PASS WPF, tray hide/reopen, backup/restore, log search, startup modes, screenshots, service after panel exit', flush=True)
    import time
    mirror = temp / "mirror-w210"
    mirror.mkdir()
    run("icacls", mirror, "/grant", r"NT SERVICE\RebornServerW1:(OI)(CI)M")

    def policy(folder, **extra):
        data = dict(path=str(folder), time="00:00", daily=7, manual=5, **extra)
        p = subprocess.run([cli, 'backup-config'], input=json.dumps(data).encode(), capture_output=True, timeout=30)
        assert not p.returncode, (p.returncode, p.stderr)
        assert 'password' not in p.stdout.decode()
    def wait_for(status):
        for _ in range(40):
            value = result('backup-status')['state']
            if value == status:
                return
            time.sleep(.5)
        raise AssertionError((value, status))

    policy(mirror)
    wait_for("ready")
    assert (mirror/saved['name']/'manifest.json').exists()
    offline = temp / "unplugged-w210"
    mirror.rename(offline)
    later = result('backup')
    wait_for("offline")
    run(cli,'restart')
    wait_for("offline")
    assert result('profile-list') == before
    offline.rename(mirror)
    policy(mirror)
    wait_for("ready")
    assert (mirror/later['name']/'manifest.json').is_file()
    policy("")
    result('backup-pin',saved['name'],saved['sha256'],'true')
    result('profile-create',uuid4(),478,'After')
    run(cli,'restore-all',saved['name'],'0'*64,'--confirm',fail=True)
    assert result('overview')['profiles']==3
    undo = result('restore-all',saved['name'],saved['sha256'],'--confirm')
    assert result('profile-list')==before
    assert result('history',a['id'])[0]['status']=='agreed'
    assert any(i['name']==undo['name'] and i['pinned'] for i in result('backup-list')['items'])
    result('restore-all',undo['name'],undo['sha256'],'--confirm')
    assert result('overview')['profiles']==3
    result('restore-all',saved['name'],saved['sha256'],'--confirm')
    assert result('profile-list')==before
    print("PASS whole database, safety copy, rollback, service restart and unchanged history",flush=True)
    os.environ['REBORN_CI_VOLUME'] = 'ignored-after-registration'
    link.unlink()
    link.mkdir()
    run(setup,'--ci',fail=True)
    assert json.loads(run(cli,'health'))['status']=='ok'
    assert result('profile-list')==before
    assert list((root/'Updates').glob('App.failed-*'))
    link.rmdir()
    print('PASS forced rollback in selected folder',flush=True)
    run(setup,'--ci')
    assert link.is_file() and (root/'Updates/App.previous/RebornServer.exe').is_file()
    assert result('profile-list')==before
    assert result('history',a['id'])[0]['status']=='agreed'
    assert (root/'Backups'/saved['name']/'manifest.json').is_file()
    print('PASS replacement, history, IDs, backup preserved', flush=True)
    run(cli,'stop')
    run(setup,'--ci')
    assert json.loads(run(cli,'status'))['status']=='Stopped'
    run(cli,'start')
    assert result('profile-list')==before
    assert not any(p.exists() for p in legacy)
    assert restored.is_file()
    assert not (root/'Updates/App.pending').exists()
    print('PASS stopped service stays stopped', flush=True)
finally:
    if cli.exists():
        # Do not echo raw service logs or canaries, even on failure.
        if json.loads(run(cli,'status'))['installed']:
            run(cli,'uninstall')
