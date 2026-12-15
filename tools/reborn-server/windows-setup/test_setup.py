"""Fresh disposable Windows runners only. No game or user directories."""
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

assert os.name == 'nt' and os.environ.get('GITHUB_ACTIONS') == 'true'
temp = Path(os.environ['RUNNER_TEMP'])
setup = Path('candidate/RebornServerSetup.exe').resolve()
home = Path(os.environ['ProgramFiles']) / 'Reborn Server W1'
state = Path(os.environ['ProgramData']) / 'RebornServerW1'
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
    run(setup, '--ci')
    assert result('overview')['profiles'] == 0
    assert (Path(os.environ['ProgramData']) / 'Microsoft/Windows/Start Menu/Programs/Reborn Server.lnk').exists()
    print('PASS clean install, first start, empty database and shortcut', flush=True)
    a,b = [result('profile-create',uuid4(),2**63-1,name) for name in ('Тест Windows','Test Mac')]
    match = temp / 'test-result.json'
    mid,origin = str(uuid4()),str(uuid4())
    for p in (a,b):
        match.write_text(json.dumps(dict(origin_id=origin,match_id=mid,p1=a['id'],p2=b['id'],reporter=p['id'],
            outcome=dict(winner='p1',rounds=[2,1],reason='completed'))))
        result('receipt',match)
    before = result('profile-list')
    assert len(before)==2
    saved = result('backup')
    run(home/'ControlCenter/ControlCenter.exe','--smoke')
    assert json.loads(run(cli,'health'))['status']=='ok'
    assert all((proof/(name+'.png')).stat().st_size>10000 for name in ('compact','overview','profiles','history'))
    print('PASS WPF smoke, screenshots, service after panel exit', flush=True)
    run(setup,'--ci')
    assert result('profile-list')==before
    assert result('history',a['id'])[0]['status']=='agreed'
    assert (state/'snapshots'/saved['name']/'manifest.json').is_file()
    print('PASS replacement, history, IDs, backup preserved', flush=True)
    run(cli,'stop')
    run(setup,'--ci')
    assert json.loads(run(cli,'status'))['status']=='Stopped'
    run(cli,'start')
    assert result('profile-list')==before
    print('PASS stopped service stays stopped', flush=True)
finally:
    if cli.exists():
        print(run(cli,'logs'))
        if json.loads(run(cli,'status'))['installed']:
            run(cli,'uninstall')
