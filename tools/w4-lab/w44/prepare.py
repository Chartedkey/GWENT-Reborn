"""Install W4.4 sources into a fresh pinned checkout for a candidate build."""
import ast
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
VERSION = 'bab0bfb53769a5178fca56af4776c0e08937fb373ea6dd76d64ca0e754a24442'


def read(path):
    return path.read_text(encoding='utf-8')


def change(path, edits):
    text = read(path)
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f'Unexpected revision of {path.name}: {old[:55]}')
        text = text.replace(old, new)
    path.write_text(text, encoding='utf-8')


def shared(tools):
    # Reuse the exact W4 seed without shipping any test hosts, grants or listeners.
    raw = read(LAB / 'candidates.json')
    if sha256(raw.encode()).hexdigest() != VERSION:
        raise ValueError('Different starter deck data')
    source = read(LAB / 'progression.py')
    initial, = [node for node in ast.parse(source).body
                if isinstance(node, ast.FunctionDef) and node.name == '_initial']
    seed = f'VERSION = {VERSION!r}\n_catalog = {json.loads(raw)!r}\n\n' + ast.get_source_segment(source, initial)
    module = read(HERE / 'accounts.py').replace('from w44_seed import _catalog, _initial, VERSION', seed)
    compile(module, 'w44_profiles.py', 'exec')
    with (tools / 'w44_profiles.py').open('x', encoding='utf8') as f:
        f.write(module)
    change(tools / 'unified_profiles.py', [
        ('    commands.add_parser("inventory")',
         '    commands.add_parser("w44").add_argument("params", nargs=argparse.REMAINDER)\n'
         '    commands.add_parser("inventory")'),
        ('        if args.action == "migrate":',
         '        if args.action == "w44" and args.params:\n'
         '            import w44_profiles\n'
         '            result = w44_profiles.command(root, *args.params)\n'
         '        elif args.action == "migrate":')])


def windows(root):
    launcher = root / 'windows/Launcher'
    (launcher / 'W44Profiles.cs').write_text(read(HERE / 'W44Profiles.cs'), encoding='utf8')
    change(launcher / 'LauncherForm.cs', [
        ('ClientSize = new(420, 250)', 'ClientSize = new(420, 334)'),
        ('        panel.Controls.Add(unify);\n        var response = ShowTavernDialog(dialog);',
         '''        panel.Controls.Add(new Button { Text = T("С нуля, удаление и архив…", "Fresh start, removal and archive…"),
            AutoSize = true, DialogResult = DialogResult.Ignore });
        panel.Controls.Add(unify);
        panel.WrapContents = false;
        panel.AutoScroll = true;
        var response = ShowTavernDialog(dialog);
        if (response == DialogResult.Ignore)
        {
            ManageW44();
            return;
        }'''),
        ('T("Имя нового профиля", "New profile name")',
         'T("Новый профиль с полной коллекцией", "New full-collection profile")')])
    change(root / 'windows/tools/Publish.ps1', [
        ('../tools/unified_profiles.py,', '../tools/unified_profiles.py, ../tools/w44_profiles.py,')])
    change(root / 'windows/tools/BuildUnifiedCandidate.py', [
        ('    "tools/unified_profiles.py":', '    "tools/w44_profiles.py": (tools / "w44_profiles.py").read_bytes(),\n    "tools/unified_profiles.py":')])


def mac(root):
    main = root / 'mac/app/main.swift'
    change(main, [
        ('alert.addButton(withTitle: "Новый профиль…")',
         'alert.addButton(withTitle: "Новый с полной коллекцией…")'),
        ('if !startGame { alert.addButton(withTitle: "Перенос Offline / LAN…") }',
         '''if !startGame {
            alert.addButton(withTitle: "Перенос Offline / LAN…")
            alert.addButton(withTitle: "С нуля, удаление и архив…")
        }'''),
        ('            } else if !startGame && response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 1 {',
         '''            } else if !startGame && response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 2 {
                self.manageW44()
            } else if !startGame && response.rawValue == NSApplication.ModalResponse.alertThirdButtonReturn.rawValue + 1 {'''),
        ('let limit = script == "tavern.py" ?', 'let limit = (script == "tavern.py" || args.contains("w44")) ?')])
    main.write_text(read(main) + '\n' + read(HERE / 'W44Profiles.swift'), encoding='utf8')
    change(root / 'mac/app/build.sh', [
        ('"$root/tools/unified_profiles.py"', '"$root/tools/unified_profiles.py" "$root/tools/w44_profiles.py"')])


if __name__ == '__main__':
    platform, folder = sys.argv[1:]
    root = Path(folder).resolve(strict=True)
    {'windows': windows, 'mac': mac}[platform](root)
    shared(root / 'tools')
