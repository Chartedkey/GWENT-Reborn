"""Session-scoped Windows AI settings and display flags."""
import ast
import contextlib
import hashlib
import json
from pathlib import Path
import tempfile

import overlay

CLOCKS = {"stock": 0, "lightning": 666, "fast": 2000, "balanced": 3333,
          "deliberate": 6666, "maximum": 20000}
AI_PATHS = ("client/Mods/GwentAI.dll", "gwent-ai/dist/GwentAI.dll",
            "gwent-ai/dist/host/GwentAI.dll", "gwent-ai/dist/host-core/GwentAI.dll")
ORIGINAL = "054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26"
RESOURCES = Path(__file__).with_name("session-assets")
DESKTOP_WIDTHS = (0, 1920, 2560, 3840)


def manual_width(value):
    width = int(value)
    if width and not 320 <= width <= 7680:
        raise ValueError("Ширина игрового окна должна быть от 320 до 7680 px.")
    return width


def overrides(speed, pace, display, width, height, work_areas="", desktop_width=0, client_width=0):
    clock = CLOCKS[speed]
    env = {}
    if clock:
        env["GWENT_REBORN_CLOCK_MS"] = str(clock)
    if pace == "fast":
        env["GWENT_REBORN_PRACTICE_PACE"] = "fast"
    if display == "game":
        return env
    env.update(REBORN_WINDOW_WIDTH=str(width), REBORN_WINDOW_HEIGHT=str(height))
    if display == "maximized" or (display == "windowed" and client_width):
        helper = RESOURCES / "RebornWindow.exe"
        bundle = json.loads((RESOURCES / "manifest.json").read_text(encoding="ascii"))
        if sha(helper.read_bytes()) != bundle["window_sha256"]:
            raise ValueError("Помощник окна не прошёл проверку.")
        env["REBORN_MAC_WINDOW_HELPER"] = str(helper.resolve(strict=True))
        env["REBORN_MAC_WORK_AREAS"] = work_areas
        env["REBORN_MAC_DESKTOP_WIDTH"] = str(desktop_width)
        env["REBORN_MAC_WINDOW_CLIENT_WIDTH"] = str(client_width)
    return env


def configure_game(source, display, *, lan=False):
    if display == "game":
        # Unity reads Screenmanager preferences from the active Wine prefix.
        # Bypass both the upstream flags and the optional geometry helper.
        text = overlay.replace_once(source,
                                    '[wine, str(CLIENT / "Gwent.exe"), *session.display_args(args)]',
                                    '[wine, str(CLIENT / "Gwent.exe")]')
    else:
        text = overlay.replace_once(source, '                "1280",', '                os.environ.get("REBORN_WINDOW_WIDTH", "1280"),')
        text = overlay.replace_once(text, '                "720",', '                os.environ.get("REBORN_WINDOW_HEIGHT", "720"),')
        stock = '''        game = start(
            "game",
            [wine, str(CLIENT / "Gwent.exe"), *session.display_args(args)],
            env,
            CLIENT,
        )'''
        text = overlay.replace_once(text, stock, '''        game_exe = CLIENT / "Gwent.exe"
        display = session.display_args(args)
        helper = os.environ.get("REBORN_MAC_WINDOW_HELPER")
        command = [wine, helper, wine_path(game_exe), *display] if helper else [wine, str(game_exe), *display]
        game = start("game", command, env, CLIENT)''')
    # The game runs in a child Wine process. Forward only the validated local
    # bridge credentials and never interpolate their values into the script.
    anchor = '        game = start('
    text = overlay.replace_once(text, anchor, f'''        env["GWENT_AI_CASUAL"] = "1"
        for key in ("REBORN_LAN_HTTP", "REBORN_LAN_LOCAL_TOKEN"):
            if {lan!r}:
                if not os.environ.get(key):
                    print("[Casual] wine_env_missing", flush=True)
                    raise RuntimeError("Missing LAN game environment")
                env[key] = os.environ[key]
            else:
                env.pop(key, None)
        print("[Casual] wine_env_ok", flush=True)
''' + anchor)
    ast.parse(text)
    return text


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_bytes(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".reborn-ai-", delete=False) as pending:
        temporary = Path(pending.name)
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def path_in(root, name, boundary=None):
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to((boundary or root).resolve()):
        raise ValueError(f"Недопустимый путь модуля ИИ: {name}")
    return path


def recover(root, transactions=None, boundary=None):
    # A single atomic journal carries the verified original and the alternate
    # hash. Older launchers always get the original DLLs back on rollback.
    journal = path_in(transactions or root, ".reborn-ai-session")
    if not journal.exists():
        return
    record = json.loads(journal.read_text(encoding="ascii"))
    original = bytes.fromhex(record["original"])
    if sha(original) != ORIGINAL:
        raise ValueError("Исходный мод ИИ в журнале не прошёл проверку.")
    paths = [path_in(root, name, boundary) for name in AI_PATHS]
    states = [sha(path.read_bytes()) for path in paths]
    if any(state not in (ORIGINAL, record["patched_sha256"]) for state in states):
        raise ValueError("Файл ИИ изменился во время сеанса.")
    for path, state in zip(paths, states):
        if state != ORIGINAL:
            replace_bytes(path, original)
    journal.unlink()


@contextlib.contextmanager
def patched_ai(root, transactions=None, boundary=None):
    paths = [path_in(root, name, boundary) for name in AI_PATHS]
    originals = [path.read_bytes() for path in paths]
    if any(sha(original) != ORIGINAL for original in originals):
        raise ValueError("Установлен неизвестный исходный мод ИИ.")
    bundle = json.loads((RESOURCES / "manifest.json").read_text(encoding="ascii"))
    patched = (RESOURCES / "GwentAI.dll").read_bytes()
    if sha(patched) != bundle["ai_sha256"]:
        raise ValueError("Компонент ИИ не прошёл проверку.")
    journal = path_in(transactions or root, ".reborn-ai-session")
    if journal.exists():
        raise ValueError("Требуется восстановление предыдущего сеанса ИИ.")
    replace_bytes(journal, json.dumps({"original": originals[0].hex(), "patched_sha256": sha(patched)}).encode("ascii"))
    try:
        for path in paths:
            replace_bytes(path, patched)
        yield
    finally:
        recover(root, transactions, boundary)


@contextlib.contextmanager
def lan_adapter(root, boundary, enabled):
    source = RESOURCES / "RebornLan.dll"
    target = path_in(root, "client/Mods/RebornLan.dll", boundary)
    if not source.exists() and not enabled:
        yield
        return
    bundle = json.loads((RESOURCES / "manifest.json").read_text(encoding="ascii"))
    digest = bundle["lan_sha256"]
    data = source.read_bytes()
    if sha(data) != digest:
        raise ValueError("LAN adapter failed SHA-256 verification.")

    def remove_verified_copy(allow_previous=False):
        accepted = {digest}
        if allow_previous:
            accepted.add("2e49e1c793bcd766ed4dd2852e02fef6fe486c91bdf90592e98cb0b3df465090")
            accepted.add("aa13b5fe72d6302a6d9c5734c09783b1c30ce782b372161b42e0fdfe633cd04e")
        if target.is_symlink() or (target.exists() and sha(target.read_bytes()) not in accepted):
            raise ValueError("A different RebornLan.dll is present. It was left untouched.")
        target.unlink(missing_ok=True)

    remove_verified_copy(allow_previous=True)
    try:
        if enabled:
            replace_bytes(target, data)
        yield
    finally:
        if enabled:
            remove_verified_copy()
