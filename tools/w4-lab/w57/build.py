"""Compile the offline menu from the audited W4 view and existing Wine font atlas."""
from pathlib import Path
import json,sys,subprocess,tempfile
here=Path(__file__).resolve().parent
def source(src):
    code=(src/'Progress.cs').read_text(encoding='utf8')
    code=code[:code.index('        // Executed on the existing HTTP worker')] + code[code.index('        private static void InstallDaily'): ]
    code=code[:code.index('            if (dailyLine != null)')] + code[code.index('            if (!visible || disabled)'):]
    code=code.replace('        private static int nextPlan;','').replace('com.chartedkey.gwent-reborn.daily','com.chartedkey.reborn.offline.daily')
    return ('#define MAC_WINE\n'+code+(src/'mac/Panel.cs').read_text()+(src/'mac/Atlas.cs').read_text()).replace('namespace RebornLan','namespace RebornOffline')
def generate(src,tools):
    sys.path[:0]=[str(tools/'w45'),str(tools)]
    import w471_view
    plan=json.dumps(w471_view.plan('0'),separators=(',',':'),sort_keys=True)
    return source(src)+'\nnamespace RebornOffline { internal static class Plan { internal const string Json = '+json.dumps(plan)+'; }}\n'
if __name__=='__main__':
    src,tools,managed,loader,csc=map(Path,sys.argv[1:])
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/'View.cs'
        path.write_text(generate(src,tools),encoding='utf8')
        refs=sorted(managed.glob('*.dll'))+[loader/'MelonLoader.dll',loader/'0Harmony.dll']
        subprocess.run(['dotnet',str(csc),'-nologo','-noconfig','-nostdlib+','-langversion:7.3','-target:library','-resource:'+str(src/'mac/FontLicense.txt')+',FontLicense.txt','-optimize+','-deterministic+','-out:'+str(here/'RebornOffline.dll'),*['-r:'+str(p) for p in refs],str(here/'Offline.cs'),str(path)],check=True)
