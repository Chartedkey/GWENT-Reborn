"""Build the W4 multi-profile candidate over the same pinned W4.4 sources."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.path.insert(0, str(LAB / 'w44'))
import prepare as previous
from prepare import change


def shared(tools):
    previous.shared(tools)
    target = tools / 'w45'
    target.mkdir()
    for module in ('progression', 'delivery', 'economy', 'kegs', 'matches', 'quests',
                   'rewards', 'offline', 'w4_client', 'game_bridge'):
        shutil.copyfile(LAB / (module + '.py'), target / (module + '.py'))
    for data in ('candidates.json', 'pool.json'):
        shutil.copyfile(LAB / data, target / data)
    for module in ('store.py', 'profile_recovery.py', 'profile_data.py'):
        shutil.copyfile(LAB.parent / 'reborn-server' / module, target / module)
    shutil.copyfile(HERE / 'multi_client.py', target / 'multi_client.py')
    change(tools / 'profile_sync.py', [
        ('        if config["player"] != str(player):', """        if path_at(root, 'Profiles/W4').is_dir():
            sys.path.insert(0, str(tools / 'w45'))
            import multi_client
            uid = int(player)
            if multi_client.registered(root, uid):
                if intent not in ('sync', 'preview'):
                    return {'code': 'conflict'}
                try:
                    client = multi_client.Session(root, config, uid)
                    if intent == 'preview':
                        return {'code': client.compare()}
                    result = client.sync()
                    return {'code': 'conflict' if result['conflicts'] else 'current'}
                except (Rejected, CertificateMismatch, OSError, HTTPException, ValueError):
                    return {'code': 'conflict'}
        if config["player"] != str(player):""")])
    change(tools / 'lan-core/linked.py', [
        ("        if not saved or saved['player'] != data['player']:", """        root = state.parent.parent
        if saved and (root / 'Profiles/W4').is_dir():
            tools = Path(__file__).resolve().parents[1]
            sys.path[:0] = [str(tools), str(tools / 'w45')]
            from multi_client import for_play
            return await asyncio.to_thread(for_play, root, saved, int(data['player']))
        if not saved or saved['player'] != data['player']:"""),
        ("        self.prefix = sha256(bytes.fromhex(config['token'])).hexdigest()[:16]+'-'",
         """        self.prefix = sha256(bytes.fromhex(config['token'])).hexdigest()[:16]+'-'
        self.pending_root = self.folder
        if 'w4' in config:
            self.folder = self.folder / str(UUID(config['w4']))"""),
        ('    def save(self, payload):', '''    def save(self, payload):
        if self.folder != self.pending_root:
            physical(self.pending_root)
            self.pending_root.mkdir(mode=0o700, exist_ok=True)
            physical(self.pending_root)'''),
        ('    def flush(self):', """    def flush(self):
        physical(self.pending_root)""")])
    change(tools / 'w44_profiles.py', [
        ('def command(root, operation, *args):', '''def command(root, operation, *args):
    if operation == 'sync':
        import sys
        from pathlib import Path
        tools = Path(__file__).resolve().parent
        require(len(args) == 1)
        sys.path[:0] = [str(tools / 'w45'), str(tools / ('lan' if (tools/'lan').is_dir() else 'lan-core'))]
        from multi_client import command as synchronize
        return synchronize(root, args[0])''')])


def windows(root):
    previous.windows(root)
    change(root / 'windows/Launcher/W44Profiles.cs', [
        ('new(535, 500)', 'new(535, 610)'),
        ('    private async void ManageW44()', '''    private sealed record W45Summary(string Name, int Level, long Xp, int Crowns, int Pending, int Conflicts);

    private async void ManageW44()'''),
        ('Серверная прогрессия W4 пока отключена.', 'Для первого подключения выберите новый профиль до начала игры.'),
        ('W4 server progression is still offline.', 'Connect a fresh profile before playing.'),
        ('            var close = ActionButton', '''            var current = state.Profiles.FirstOrDefault(p => p.Id == state.Active);
            if (current != null) {
                Hint(T($"Активный профиль · {current}", $"Active profile · {current}"));
                ActionButton(T("Подключить или синхронизировать W4", "Connect or sync W4"), DialogResult.OK);
            }
            var close = ActionButton'''),
        ('                case DialogResult.Yes when', '''                case DialogResult.OK when current != null:
                    var sync = await Command<W45Summary>("sync", current.Id.ToString(System.Globalization.CultureInfo.InvariantCulture));
                    if (sync.Conflicts == 0) {
                        preferences = preferences with { LinkedPlayer = current.Id };
                        WritePreferences();
                    }
                    status.Text = T($"{sync.Name} · Ур. {sync.Level} · Опыт {sync.Xp} · Корон {sync.Crowns} · В очереди {sync.Pending} · Конфликтов {sync.Conflicts}",
                                    $"{sync.Name} · Level {sync.Level} · XP {sync.Xp} · Crowns {sync.Crowns} · Pending {sync.Pending} · Conflicts {sync.Conflicts}");
                    return;
                case DialogResult.Yes when''')])
    change(root / 'windows/tools/Publish.ps1', [
        ("    $module = Join-Path $tools 'local_profiles.py'",
         "    Copy-Item -Recurse ../tools/w45 $tools\n    $module = Join-Path $tools 'local_profiles.py'")])
    change(root / 'windows/tools/BuildUnifiedCandidate.py', [
        ('if sys.argv[4:] ==', '''(package / "tools/w45").mkdir(exist_ok=True)\nfor source in (tools / "w45").iterdir():
    if source.suffix in (".py", ".json"):
        changes["tools/w45/" + source.name] = source.read_bytes()
if sys.argv[4:] ==''')])


def mac(root):
    previous.mac(root)
    change(root / 'mac/app/main.swift', [
        ('    private func manageW44()', '''    private struct W45Summary: Decodable {
        let name: String
        let level, xp, crowns, pending, conflicts: Int
    }

    private func manageW44()'''),
        ('Серверная прогрессия W4 пока отключена.', 'Для первого подключения выберите новый профиль до начала игры.'),
        ('            sheet.beginSheetModal(for: self.window) { response in\n                if response == .alertFirstButtonReturn && deck.',
         r'''            let current = list.profiles.first { $0.id == list.active }
            if let current = current {
                sheet.informativeText += "\nАктивный профиль · \(current.title)"
                sheet.addButton(withTitle: "Подключить или синхронизировать W4")
            }
            sheet.beginSheetModal(for: self.window) { response in
                if let current = current, response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 2 {
                    self.w44Command(["sync", String(current.id)]) { (s: W45Summary) in
                        if s.conflicts == 0 { self.saveLinkedPlayer(String(current.id)) }
                        self.finish("\(s.name) · Ур. \(s.level) · Опыт \(s.xp) · Корон \(s.crowns) · В очереди \(s.pending) · Конфликтов \(s.conflicts)")
                    }
                } else if response == .alertFirstButtonReturn && deck.''')])
    change(root / 'mac/app/build.sh', [
        ('mkdir -p "$resources/mac/session-assets"', '''/usr/bin/ditto "$root/tools/w45" "$resources/mac/w45"
mkdir -p "$resources/mac/session-assets"''')])


if __name__ == '__main__':
    platform, folder = sys.argv[1:]
    root = Path(folder).resolve(strict=True)
    {'windows': windows, 'mac': mac}[platform](root)
    shared(root / 'tools')
