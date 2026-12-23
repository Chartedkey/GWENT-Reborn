"""Audit the two macOS Wine engines with a silent, synthetic Windows application."""
import hashlib
import os
from pathlib import Path
import subprocess as sp
import tempfile

def fetch(url, digest, output):
    sp.run(['curl', '-fsSL', '--retry', '3', '--proto', '=https','--proto-redir','=https',url,'-o',output],check=True)
    with output.open('rb') as f:
        sha=hashlib.sha256()
        for block in iter(lambda: f.read(1024**2), b''):
            sha.update(block)
        if sha.hexdigest() != digest:
            raise ValueError("Unexpected dependency digest")

def run(root, engine):
    env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', WINEDEBUG='-all',
               WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=d', HOME=str(root/'home'),
               WINEPREFIX=str(root/'prefix'), TMPDIR=str(root))
    (root/'home').mkdir()
    wine=root/'wine'
    if engine=='dxvk':
        fetch('https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.0_1/wine-stable-11.0_1-macos-x64.tar.xz',
              'b50dc50ec7f41d58b115a6b685d4d1315ba3c797bd3aa0f49213f2703cb82388',root/'wine.tar.xz')
        wine.mkdir()
        sp.run(['tar','-xJf',root/'wine.tar.xz','-C',wine,'--strip-components=4','Wine Stable.app/Contents/Resources/wine'],check=True)
    else:
        fetch('https://github.com/Sikarugir-App/Engines/releases/download/v1.0/WS12WineSikarugir10.0_8.tar.xz',
              '2a6bcf2a3bf13cddf825599b6bc1e3659cbf71e1282c6d77141a92f6ac8d4c68',root/'wine.tar.xz')
        fetch('https://github.com/Sikarugir-App/Template/releases/download/v1.0/Template-1.0.26.tar.xz',
              '547ae98121ca80ce1c259eff44c4365d62c915ac47d5453e9480ef1f3f51eb9f',root/'template.tar.xz')
        sp.run(['tar','-xJf',root/'wine.tar.xz','-C',root],check=True)
        wine=root/'wswine.bundle'
        sp.run(['tar','-xJf',root/'template.tar.xz','-C',wine,'--strip-components=2','Template-1.0.26.app/Contents/Frameworks'],check=True)
        fw=wine/'Frameworks'
        env['DYLD_FALLBACK_LIBRARY_PATH']=os.pathsep.join(map(str,[fw,fw/'GStreamer.framework/Versions/1.0/lib',wine/'lib/wine/x86_64-unix']))
    marker=root/'Игрок на Mac'/'Game/Client/Plugins/RebornVoice.C5/MODE'
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b'collection-ru\n')
    env['REBORN_VOICE_C11_PACK']='Z:'+str(marker.parent).replace('/','\\')
    probe=Path('silent.exe').resolve()
    try:
        proc=sp.run([wine/'bin/wine',probe],cwd=root,env=env,timeout=140,stdout=sp.PIPE)
        print(proc.stdout.decode(errors="replace"),flush=True)
        if b'Playback unverified' in proc.stdout:
            print("::warning::Wine has no output device. Only environment checks completed.")
        elif proc.returncode==0 and b'completed reset=1' not in proc.stdout:
            raise ValueError("Incomplete audio probe")
        print(engine,'result',proc.returncode,flush=True)
        proc.check_returncode()
    finally:
        sp.run([wine/'bin/wineserver','-w'],env=env,timeout=90)

with tempfile.TemporaryDirectory() as work:
    run(Path(work).resolve(),os.environ['ENGINE'])
