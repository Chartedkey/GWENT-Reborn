"""Run on a fresh disposable runner with the original W1 and the candidate installer."""
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4

assert os.name == 'nt' and os.environ.get('GITHUB_ACTIONS') == 'true'
setup = Path('candidate/RebornServerSetup.exe').resolve()
first = Path(os.environ['RUNNER_TEMP']) / 'Сервер W1' / 'RebornServer.exe'
home = Path(os.environ['ProgramFiles']) / 'Reborn Server W1'
data = Path(os.environ['ProgramData']) / 'RebornServerW1'
link = data.parent / 'Microsoft/Windows/Start Menu/Programs/Reborn Server.lnk'
assert not home.exists() and not data.exists() and not link.exists()
cli = home / 'RebornServer.exe'


def run(*args):
    return subprocess.check_output([str(arg) for arg in args],timeout=120).decode('utf-8-sig').strip()


def query(*args):
    return json.loads(run(cli,*args))['result']


try:
    run(first,'install')
    run(cli,'start')
    a=query('profile-create',uuid4(),42,'Проверка')
    snap=query('backup')
    # Force a real failure after starting the replacement service, in shortcut creation.
    link.mkdir()
    try:
        assert subprocess.run([setup,'--ci'],timeout=150).returncode==1
        assert not (home/'ControlCenter').exists()
        assert query('profile-show',a['id'])==a
        assert json.loads(run(cli,'health'))['status']=='ok'
        print('PASS failed setup restored W1 and restarted the original service')
    finally:
        link.rmdir()
    run(setup,'--ci')
    assert query('profile-list')==[a]
    assert (data/'snapshots'/snap['name']/'manifest.json').is_file()
    assert link.is_file()
    assert json.loads(run(cli,'health'))['status']=='ok'
    print('PASS original W1 -> W2.1.1, ID, health, backup and shortcut')
finally:
    if cli.exists():
        run(cli,'uninstall')
