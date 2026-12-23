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
    env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', WINEDEBUG='-all,err+all,+timestamp,+process,+wineboot', LANG='en_US.UTF-8', MVK_CONFIG_LOG_LEVEL='0',
               WINEDLLOVERRIDES='mscoree,mshtml,winemenubuilder=d', HOME=str(root/'home'),
               WINEPREFIX=str(root/'prefix'), TMPDIR=os.environ['TMPDIR'])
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
        # Upstream removed 1.0.26. This tests the same Wine binary with newer
        # supporting libraries. It does not validate the retired installer.
        print("::notice::DXMT control: Sikarugir Wine 10.0_8, Template 1.0.31 (not 1.0.26)")
        fetch('https://github.com/Sikarugir-App/Template/releases/download/v1.0/Template-1.0.31.tar.xz',
              '39f8d3ee1bfbb6f106cddef7a6106159b49d4ac5427e7f138f1284e7091a81f5',root/'template.tar.xz')
        sp.run(['tar','-xJf',root/'wine.tar.xz','-C',root],check=True)
        wine=root/'wswine.bundle'
        sp.run(['tar','-xJf',root/'template.tar.xz','-C',wine,'--strip-components=2','Template-1.0.31.app/Contents/Frameworks'],check=True)
        fw=wine/'Frameworks'
        env['DYLD_FALLBACK_LIBRARY_PATH']=os.pathsep.join(map(str,[fw,fw/'GStreamer.framework/Versions/1.0/lib',wine/'lib/wine/x86_64-unix']))
        gst=fw/'GStreamer.framework/Versions/1.0'
        env.update(GST_PLUGIN_SYSTEM_PATH_1_0=str(gst/'lib/gstreamer-1.0'),
                   GST_PLUGIN_PATH_1_0='', GST_PLUGIN_SCANNER_1_0=str(gst/'libexec/gstreamer-1.0/gst-plugin-scanner'))
    marker=root/'Игрок на Mac'/'Game/Client/Plugins/RebornVoice.C5/MODE'
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b'collection-ru\n')
    env['REBORN_VOICE_C11_PACK']='Z:'+str(marker.parent).replace('/','\\')
    probe=Path('silent.exe').resolve()
    log=root/'stdout'
    debug=root/'wine.log'
    (root/'prefix').mkdir()
    env.update(WINELOADER=str(wine/'bin/wine'), WINESERVER=str(wine/'bin/wineserver'))
    try:
        # A Wine child can retain a pipe beyond the lifetime of the probe.
        # Wait only for the actual executable and read its output from disk.
        print("Initializing",engine,flush=True)
        with log.open('wb') as stream, debug.open('wb') as trace:
            options=dict(cwd=root,env=env,stdin=sp.DEVNULL,stderr=trace)
            # Match the Mac launcher's explicit, private prefix bootstrap.
            sp.run([wine/'bin/wineserver','--persistent'],stdout=trace,
                   timeout=15,check=True,**options)
            print("Starting wineboot",flush=True)
            sp.run([wine/'bin/wine','wineboot','-u'],stdout=trace,
                   timeout=105,check=True,**options)
            print("Running WinMM probe",flush=True)
            proc=sp.run([wine/'bin/wine',probe],timeout=30,stdout=stream,**options)
        report=log.read_bytes()
        if b'Playback unverified' in report and b'device_count=0' in report:
            print("::warning::Wine has no output device. Only environment checks completed.")
        elif proc.returncode==0 and not all(s in report for s in (
                b'drive_type=3 ', b'marker path and parents OK',
                b'completed reset=0', b'completed reset=1')):
            raise ValueError("Incomplete audio probe")
        print(engine,'result',proc.returncode,flush=True)
        proc.check_returncode()
    except Exception:
        if debug.exists():
            lines=debug.read_text(errors="replace").splitlines()
            for line in [x for x in lines if ':err:' in x][-8:] + lines[-20:]:
                print("Wine:",line[:300])
        raise
    finally:
        if log.exists():
            print(log.read_text(errors="replace")[:2000],flush=True)
        # This temporary prefix belongs exclusively to this probe.
        sp.run([wine/'bin/wineserver','-k'],env=env,timeout=15)
        sp.run([wine/'bin/wineserver','-w'],env=env,timeout=25)

with tempfile.TemporaryDirectory() as work:
    run(Path(work).resolve(),os.environ['ENGINE'])
