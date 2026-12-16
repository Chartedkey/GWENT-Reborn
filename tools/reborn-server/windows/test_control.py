"""Simulate local panel churn on a disposable Windows installation only."""
import json
import os
from pathlib import Path
import subprocess
import time

assert os.name == 'nt' and os.environ.get('GITHUB_ACTIONS') == 'true'
volume = Path(os.environ["RUNNER_TEMP"]).anchor
root = Path(volume) / 'Reborn Server'
assert volume.lower() != Path(os.environ['SystemRoot']).anchor.lower() and not root.exists()
cli = root / 'App/RebornServer.exe'


def run(*args):
    data = subprocess.check_output([cli, *args], timeout=30)
    return json.loads(data.decode('utf-8-sig'))


def devices(op, *args):
    return run('devices', op, *args)['result']


def check():
    before = run('overview')['result']
    pid = before['pid']
    address = (devices('status')['addresses'] or ['127.0.0.1'])[0]
    assert devices('enable', address)['active']
    card = devices('invite')['card']
    assert card
    for mode in ('empty', 'closed-before-read', 'closed-on-response'):
        print('Test local client:', mode, flush=True)
        for i in range(10):
            with open(r'\\.\pipe\RebornServerW1.control.v1', 'r+b', buffering=0) as pipe:
                if mode != 'empty':
                    pipe.write(b'{"version":1,"action":"devices","args":{"op":"status","value":""}}\n')
                if mode == 'closed-on-response':
                    assert pipe.read(1) == b'{'
            time.sleep(.15)
            assert devices('status')['card'] == card
        assert run('probe')['result']['pid'] == pid
        assert run('overview')['result']['host_pid'] == before['host_pid']
        assert run('health')['status'] == 'ok'
        print('PASS same enrollment, core and service after', mode, flush=True)


try:
    subprocess.run([str(Path('candidate/RebornServerSetup.exe').resolve()), '--ci'],
                   env=dict(os.environ, REBORN_CI_VOLUME=volume), check=True, timeout=160)
    check()
finally:
    if cli.is_file():
        for line in (root/'Logs/host.log').read_text(encoding='utf-8-sig').splitlines()[-12:]:
            if any(k in line for k in ('Ready host=', 'Unexpected core', 'Unexpected control', 'Local client', 'Control channel', 'Control client')):
                print(line)
        subprocess.run([cli, 'uninstall'], timeout=60, check=False)
