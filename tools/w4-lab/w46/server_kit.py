"""Build the portable Windows test host. The verification runs on a separate extraction."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'w45'))
from host import stage
from capacity_link import TOOLS, check


def build(root, candidate, dest):
    kit = root / 'Reborn-W4'
    kit.mkdir()
    stage(kit, candidate / 'tools', TOOLS / 'reborn-server')
    project = kit / 'tools/reborn-server/proof-link'
    subprocess.run(['dotnet', 'publish', str(project / 'Test.csproj'), '-c', 'Release',
                    '-r', 'win-x64', '--self-contained', 'true', '-p:DebugType=None',
                    '-o', str(kit / 'host')], check=True, cwd=root)
    shutil.rmtree(project)
    shutil.rmtree(kit / 'out')
    for name in ('linked.py', 'profile_contract.py'):
        (kit / name).unlink()
    (kit / 'tools/reborn-server/windows/DeviceLink.cs').unlink()
    entry = next(v for v in json.loads(Path('dependencies/registry.json').read_bytes())['components']
                 if v['id'] == 'cpython-embed-win')
    with urllib.request.urlopen(entry['target_url'], timeout=90) as response:
        payload = response.read()
    check(hashlib.sha256(payload).hexdigest() == entry['sha256'], 'Python archive mismatch')
    archive = root / 'embedded.zip'
    archive.write_bytes(payload)
    with zipfile.ZipFile(archive) as src:
        src.extractall(kit / 'python')
    for name in ('cold.py', 'console.py'):
        shutil.copyfile(HERE / name, kit / name)
    (kit / 'Reborn-W4.cmd').write_text(
        '@echo off\ncd /d "%~dp0"\npython\\python.exe -I -B -X utf8 console.py %*\npause\n',
        encoding='ascii', newline='\r\n')
    dest.mkdir(exist_ok=True)
    package = shutil.make_archive(str(dest / 'W46-server-win-x64'), 'zip', root, kit.name)
    with zipfile.ZipFile(package) as src:
        src.extractall(root / 'verify')
    probe = root / 'verify' / kit.name
    subprocess.run([str(probe / 'python/python.exe'), '-I', '-B', '-X', 'utf8',
                    str(probe / 'console.py'), 'probe'], cwd=probe, check=True, timeout=90)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        build(Path(temp).resolve(), Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
