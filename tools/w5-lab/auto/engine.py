"""Build W5.1 from an authenticated baseline. No runtime patching or network in the app."""
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import urllib.request
from zipfile import ZipFile

platform, original, destination = sys.argv[1:]
expected = {
    'windows': '06f537d507333787d09872bdcd894d435f7af5d3643020feb59e00d45c184988',
    'mac': '1a19ca908a9488eabbd18c91ba42de040e9f7b4c4e86e1e86fa04c91b9bad61f'
}[platform]
with urllib.request.urlopen('https://api.nuget.org/v3-flatcontainer/mono.cecil/0.11.6/mono.cecil.0.11.6.nupkg',
                            timeout=60) as response:
    raw = response.read()
if hashlib.sha256(raw).hexdigest() != 'd2a23832aaa948ba9a01acc42b5726e34c5f995958f1b30d45c0e7c70b3a72d5':
    raise ValueError('Unexpected Mono.Cecil package')
with ZipFile(io.BytesIO(raw)) as archive:
    dll = archive.read('lib/netstandard2.0/Mono.Cecil.dll')
if hashlib.sha256(dll).hexdigest() != '831dca77470d85cb6ffbea3072daa7a3df5b7c9fcfd9c3f43674a9be99d4bfcf':
    raise ValueError('Unexpected Mono.Cecil assembly')
cecil = Path('Mono.Cecil.dll').absolute()
cecil.write_bytes(dll)
subprocess.run(['dotnet', 'run', '--project', 'windows/tools/PatchAI/PatchAI.csproj', '-c', 'Release',
                '-p:CecilPath=' + str(cecil), '--', '--w51-replay', original, destination], check=True)
if hashlib.sha256(Path(destination).read_bytes()).hexdigest() != expected:
    raise ValueError('The patched AI differs from the tested build')
print(platform, 'W5.1 verified', expected)
