"""Optional Mono interoperability test. Use only a local copy of the supported client's SDK."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.path[:0] = [str(HERE), str(LAB), str(LAB.parent), str(LAB.parent/'reborn-server')]
import w471_view
import w473_daily
from uuid import uuid4
from adapter import verify


def run(managed, loader, csc, mono, runtime):
    verify(managed/'Assembly-CSharp.dll', '0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f')
    at = datetime(2026, 12, 22, 1, 26, tzinfo=timezone.utc)
    data = dict(id=11, experience=0, progress_bar={})
    start = at.replace(minute=0)
    w471_view.profile(data, dict(preview_xp=250, preview_crowns=4,
                                  period=(start, start+timedelta(days=1))), at)
    refs = [runtime/'mscorlib.dll'] + [managed/name for name in (
        'System.dll', 'RedLogger.dll', 'RedTools.dll', 'Assembly-CSharp.dll', 'Newtonsoft.Json.dll', 'UnityEngine.dll', 'UnityEngine.CoreModule.dll')]
    with tempfile.TemporaryDirectory() as tmp:
        probe = Path(tmp)/'MenuProbe.exe'
        subprocess.run(['dotnet', str(csc), '-nologo', '-noconfig', '-nostdlib+', '-target:exe',
                        '-out:'+str(probe), *['-r:'+str(p) for p in refs], str(HERE/'MenuProbe.cs')], check=True)
        paths = os.pathsep.join(map(str, (runtime, managed, HERE, loader)))
        win = w471_view.rewards.preview(125, 2, mode='casual', seat='p1', score=[2, 1],
                                          winner='p1', reason='completed')
        view = w471_view.outcome(dict(win, result={}, grants=[
            dict(crowns=4, goods=dict(Gold=15)), dict(quest='a', goods=dict(Gold=40)),
            dict(quest='b', goods=dict(Gold=40))]))
        goals = [dict(kind=kind, difficulty=slot, target=target, progress=min(target, 2),
                      id=str(uuid4()), ore=ore)
                 for (slot, kind), (_, target, ore) in w473_daily.SPECS.items()]
        daily = list(w473_daily.assignments(11, dict(period=(start,), goals=goals)).values())
        args = [json.dumps(obj, separators=(',', ':')) for obj in
                (w471_view.definitions(), w471_view.plan(11), data, view, daily)]
        subprocess.run([str(mono), str(probe), *args], env=dict(os.environ, MONO_PATH=paths), check=True)


if __name__ == '__main__':
    run(*(Path(path).resolve(strict=True) for path in sys.argv[1:]))
