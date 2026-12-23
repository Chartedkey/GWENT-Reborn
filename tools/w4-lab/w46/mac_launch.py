"""Apply the Mac-only W4 launch handoff to the pinned sources."""
from pathlib import Path
import shutil


def install(root, change):
    tools = root / 'tools'
    shutil.copyfile(Path(__file__).with_name('mac_identity.py'), tools / 'w45/mac_identity.py')
    change(tools / 'lan-core/backend.py', [
        ('            attach(scope, root)', '''            import mac_identity
            attach(scope, root, mac_identity.consume(root))''')])
    change(root / 'mac/prototype.py', [
        ('def session(root, check,', '''def w4_identity(storage, uid):
    if not storage or not storage.path("Profiles/W4").is_dir():
        return ""
    tools = Path(local_profiles.__file__).resolve().parent
    sys.path[:0] = [str(tools / 'w45'), str(tools / ('lan' if (tools / 'lan').is_dir() else 'lan-core'))]
    import mac_identity
    return mac_identity.prepare(storage.root, uid)


def session(root, check,'''),
        ('voice_mode="disabled"):', 'voice_mode="disabled", identity=""):'),
        ('    if voice_mode != "disabled":\n        before_voice = transform', '''    if identity:
        env["REBORN_MAC_W4_IDENTITY"] = identity
        before_identity = transform
        def transform(source):
            source = overlay.replace_once(before_identity(source), "    env = os.environ.copy()",
                "    w4_identity = os.environ.pop('REBORN_MAC_W4_IDENTITY')\\n    env = os.environ.copy()")
            return overlay.replace_once(source, "            start(name, command, env)",
                "            start(name, command, (env | {'REBORN_MAC_W4_IDENTITY': w4_identity}) if name == 'server' else env)")

    if voice_mode != "disabled":
        before_voice = transform'''),
        ('                    before = reports(root, storage)', '''                    identity = w4_identity(storage, catalog["active_id"])
                    before = reports(root, storage)'''),
        ('voice_mode=args.voice_pilot)', 'voice_mode=args.voice_pilot, identity=identity)'),
        ('("does not match", "exception:",', '("reborn_w4_identity", "does not match", "exception:",')])
    change(root / 'mac/app/main.swift', [
        ('            } else if code != 0 && renderer == "dxmt"', '''            } else if code != 0 && (output.contains("REBORN_W4_KEYCHAIN") || output.contains("Keychain read failed")) {
                self.finish("Нет доступа к Связке ключей macOS. Разблокируйте её и повторите подключение к Reborn Server.")
            } else if code != 0 && output.contains("REBORN_W4_IDENTITY") {
                self.finish("Проверьте выбранный профиль W4 и повторите подключение к Reborn Server.")
            } else if code != 0 && renderer == "dxmt"''')])
