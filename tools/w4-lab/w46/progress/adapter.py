"""Reproducible menu extension for the pinned Windows and macOS session adapter."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = '436b5179c9df48f6f98b1960587e180c1928977fed99419c3275e7de92da7680'
W473 = '205cfcce1841d102ceefe7275ef0e1600c737ccad8213e2b17207cfacb255a24'
OLD = '850e36b5eeaa05c7604d886fab105cc7d77971ee46f2295251b4d731683232a4'


def verify(path, digest):
    content = path.read_bytes()
    if path.suffix == '.cs':
        content = content.replace(b'\r\n', b'\n')
    if sha256(content).hexdigest() != digest:
        raise ValueError(f'Unexpected revision of {path.name}')


def source(client, mac=False):
    path = client/'RebornLan.cs'
    verify(path, 'f31b79e5798d9f691f18fbe49dd52c7a1c7ef391a3ca6768851939d34c23440c')
    verify(client/'InviteGate.cs', '6fef1f1d9b2754dd381e983d42300576a390abfcb6c95e94a46610d3415a8ffd')
    text = path.read_text(encoding='utf8')
    for old, new in [
        ('public sealed class Client', 'public sealed partial class Client'),
        ('if (installed) MatchTrace.Install();', 'if (installed) { MatchTrace.Install(); InstallResults(); InstallDaily(); }'),
        ('bool menu = AtMenu();', 'UpdateResults();\n            bool menu = AtMenu();\n            ProgressUpdate(menu);'),
        ('var response = Request(new JObject', 'ReadPlan();\n                var response = Request(new JObject'),
        ('string id = matchId;', 'TrackReturn();\n            string id = matchId;')]:
        if text.count(old) != 1:
            raise ValueError(old)
        text = text.replace(old, new)
    if mac:
        # Keep retries idempotent and avoid clearing a newer result on a late reply.
        text = text.replace('["reason"] = reason == EEndGameReason.PlayerForfeit ? "conceded" : "completed",\n            }};',
            '["reason"] = reason == EEndGameReason.PlayerForfeit ? "conceded" : "completed",\n            }};\n            Trace("friend_receipt_created");')
        text = text.replace('var result = Request(pending);', '''var result = Request(pending);
                    MatchTrace.Casual(result["status"] != null ? "friend_receipt_queued" :
                        (string)result["error"] == "unknown_result" ? "friend_receipt_unknown" :
                        (string)result["error"] == "bad_result" ? "friend_receipt_invalid" : "friend_receipt_wait");''')
        text = text.replace('                        receipt = null;', '                        if (receipt == pending) receipt = null;')
        if text.count('friend_receipt_created') != 1 or text.count('friend_receipt_queued') != 1:
            raise ValueError('Missing receipt diagnostics')
    path.write_text(text, encoding='utf8')
    for name in ('Outcome.cs', 'Progress.cs'):
        code = (HERE/name).read_text('utf8')
        if mac:
            code = '#define MAC_WINE\n' + code
            if name == 'Progress.cs':
                code += (HERE/'mac/Panel.cs').read_text('utf8') + (HERE/'mac/Atlas.cs').read_text('utf8')
        (client/name).write_text(code, encoding='utf8')


def compile_adapter(client, managed, loader, csc, output):
    verify(managed/'Assembly-CSharp.dll', '0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f')
    refs = sorted(managed.glob('*.dll')) + [loader/'MelonLoader.dll', loader/'0Harmony.dll']
    subprocess.run(['dotnet', str(csc), '-nologo','-noconfig','-nostdlib+', '-langversion:7.3',
                    '-target:library','-optimize+','-deterministic+', '-out:'+str(output),
                    *['-r:'+str(p) for p in refs],
                    *[str(client/n) for n in ('InviteGate.cs','RebornLan.cs','Progress.cs','Outcome.cs')]], check=True)
    output.with_suffix('.sha256').write_text(sha256(output.read_bytes()).hexdigest()+'\n', encoding='ascii')


def install(platform, root, change):
    lan = root/'tools/lan-core'
    client = lan/'client'
    verify(client/'RebornLan.dll', OLD)
    source(client, platform == "mac")
    change(client/'BuildWithClient.ps1', [
        ("(Join-Path $PSScriptRoot 'RebornLan.cs')",
         "(Join-Path $PSScriptRoot 'RebornLan.cs') (Join-Path $PSScriptRoot 'Progress.cs') (Join-Path $PSScriptRoot 'Outcome.cs')")])
    binaries = HERE/'mac' if platform == 'mac' else HERE
    verify(binaries/'RebornLan.dll', (binaries/'RebornLan.sha256').read_text('ascii').strip())
    for name in ('RebornLan.dll', 'RebornLan.sha256'):
        shutil.copyfile(binaries/name, client/name)
    # A local read is available even when presence reports 'peer_offline'.
    # It never reaches the LAN nor the account transaction handler.
    change(lan/'bridge.py', [
        ('                    task = bridge.request(data)', '''                    if isinstance(data, dict) and data.get("op") == "w472.result":
                        read = getattr(getattr(bridge, "w4", None), "read", None)
                        self.reply(200, read(data) if read else {})
                        return
                    if data == {"op": "w471.plan"}:
                        self.reply(200, getattr(bridge, "progress_plan", {}))
                        return
                    task = bridge.request(data)''')])
    change(lan/'linked.py', [
        ('            link.w4 = lambda body: w4_request(config, body)', '''            from w471_view import plan, Results
            link.progress_plan = plan(config['player'])
            link.w4 = Results(config, lambda body: w4_request(config, body))''')])
    if platform == 'windows':
        change(root/'windows/Core/LanConnection.cs', [
            ('actual != test29)', 'actual != test29 && actual != "' + OLD + '" && actual != "' + PREVIOUS + '" && actual != "' + W473 + '")')])
    else:
        prior = (HERE/'RebornLan.sha256').read_text('ascii').strip()
        change(root/'mac/launch_options.py', [
            ('        if allow_previous:', '        if allow_previous:\n            accepted.update(("' + OLD + '", "' + PREVIOUS + '", "' + W473 + '", "' + prior + '"))')])


if __name__ == '__main__':
    compile_adapter(*map(Path, sys.argv[1:]))
