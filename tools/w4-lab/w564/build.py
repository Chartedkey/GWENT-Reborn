"""Compile against an owner's local managed assemblies using Roslyn. No game assets are bundled."""
import hashlib
from pathlib import Path
import subprocess
import sys
here=Path(__file__).resolve().parent

def build(managed,loader,csc,output):
    if hashlib.sha256((managed/'Assembly-CSharp.dll').read_bytes()).hexdigest()!='0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f':
        raise ValueError('This visual probe targets only 0.9.24.3.432')
    refs=sorted(managed.glob('*.dll'))+[loader/'MelonLoader.dll',loader/'0Harmony.dll']
    subprocess.run(['dotnet',str(csc),'-nologo','-noconfig','-nostdlib+','-langversion:7.3','-target:library',
                    '-optimize+','-deterministic+','-out:'+str(output),
                    *['-r:'+str(p) for p in refs],str(here/'Gold.cs')],check=True)
if __name__=='__main__':build(*map(Path,sys.argv[1:]))
