"""Write a bounded, privacy-filtered local diagnostic archive."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

MAX_FILES = 150
MAX_TAIL = 256 * 1024
MAX_SESSIONS = 8
TTL = 7 * 86400
VERSION = r"(?:mac-v|v)?[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}(?:-test\.[0-9]{1,6})?"
EXPORT_NAME = re.compile(rf"GWENT-Reborn-Diagnostics-(?:Windows|macOS)-{VERSION}-[0-9]{{8}}T[0-9]{{6}}Z-[0-9a-f]{{8}}\.zip")
LOG_NAME = re.compile(r".*\.log(?:\.[0-9]{1,3}|\.old)?$", re.IGNORECASE)
STAMP = re.compile(r"^\[?((?:[0-9]{4}-[0-9]{2}-[0-9]{2}[T ])?[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})?)\]?\s+")
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
NUMBER = re.compile(r"-?[0-9]{1,10}")
ACTIVITY = re.compile(r"^(?:match=(?P<id>\S+) )(?:role=(?P<role>host|guest) player=(?P<player>P1|P2|local) stage=)?(?P<event>[a-z_]+)(?: (?P<fields>.*))?$")
LAN_SERVICE = re.compile(r"^(host|guest|unknown) ([a-z_]+) ([a-z_]+) initiator=([a-z_]+)$")
EVENTS = frozenset("""
lobby_enter lobby_exit joined setup_players player_initialized player_ready lobby_initialized frame
action_in action_forward action_drop action_ack outcome_report game_finished room_end unexpected_frame
gateway_socket_closed bridge_open bridge_closed bridge_failed
send_begin bundle_in bundle_dispatch execute_begin execute_end applied state play_request force_before
force_after outcome start listener ready presence_retry recovered end setup_failed
""".split())
ENUMS = {
    "stage": {"setup", "initializing", "playing", "join", "finalizing", "finished"},
    "side": {"client", "gateway"}, "to": {"P1", "P2"},
    "reason": set("""duplicate terminal self_target result_sent initialization_timeout finalization_timeout peer_closed
        peer_closed_or_join_timeout gateway_stopped bad_frame bad_clock_frame invalid_response
        missing_native_deck_or_player_info bad_player_metadata bad_network_statistics unexpected_frame
        server_only_frame match_not_ready not_authority bad_crown_report
        ConnectionClosed ConnectionClosedOK ConnectionClosedError TimeoutError OSError ValueError""".split()),
    "category": set("""ok private_and_loopback socket_error timeout transport_closed invalid_response
        tls_rejected http_rejected handshake_failed access_rejected launcher_closed
        certificate_mismatch pairing_refused""".split()),
    "initiator": {"local_service", "local_launcher", "peer_gateway", "transport", "recovery_deadline"},
    "result": {"accepted", "InvalidOperationException", "InvalidDataException", "ArgumentException",
               "FormatException", "NullReferenceException", "Exception"},
}
NUMERIC_FIELDS = set("""action seq target targetPlayer stamp out cumulative code sender local
    player currentPlayer pauses state request winner status reason finished""".split())
BOOLEAN_FIELDS = {"accepted", "authority", "paused", "fulfilled", "expired", "passed"}
MARKERS = {
    "tls": ("certificate", " tls ", "handshake"),
    "worker": ("worker", "search process"),
    "initialization": ("initialized", "initialization", "loaded", "loading", "bootstrap", " ready"),
    "timeout": ("timeout", "timed out", "deadline"),
    "crash": ("crash", "sigabrt", "segmentation", "unhandled exception", "fatal"),
    "connection": ("connection", "connect", "socket", "listener"),
    "match": ("match", "lobby", "gamefinished", "forfeit", "disrupted"),
    "launch": ("start", "launch", "exit", "shutdown"),
    "access": ("access denied", "permission denied", "unauthorized"),
    "integrity": ("sha-256", "integrity", "checksum"),
}
NATIVE_PREFIX = re.compile(r"^(lan-(?:client|game|service|launcher)|worker-[0-9]{1,3}|server|backend|relay|"
                           r"gateway|prepare|launcher|session|runtime|game|unity-graphics|nginx|latest)(?:[-_.].*)?$")


CASUAL_LINE = re.compile(r"(?:\[[A-Za-z0-9 ._-]{1,60}\] *)*\[Casual\] ([a-z_]+)")
CASUAL_EVENTS = frozenset("""
ai_loaded casual_env_missing ui_hooks_ok ui_hooks_failed popup_open ui_refresh_failed
lan_loaded lan_env_ok lan_hooks_ok adapter_not_installed local_presence_missing
peer_offline peer_busy room_active ready invite_dispatched wine_env_ok wine_env_missing
presence_ack presence_failed menu_enter menu_leave lan_env_missing poll_busy poll_menu
poll_queue_failed poll_timeout poll_invalid poll_error poll_transport poll_rejected
wine_lan wine_offline wine_short_path wine_mods_verified wine_version_native wine_bootstrap_native
wine_mono_native wine_no_bootstrap wine_no_loader_log
""".split())


def casual_event(line, source):
    if source not in {"melonloader", "latest", "game", "runtime", "session", "lan-client", "unity-graphics"}:
        return None
    match = CASUAL_LINE.fullmatch(re.sub(r"\x1b\[[0-9;]{0,20}m", "", line))
    if match and match[1] in CASUAL_EVENTS:
        return "source=casual event=" + match[1]


VOICE_LINE = re.compile(r"(?:\[[A-Za-z0-9 ._-]{1,60}\] *)*\[Voice C\.1\] ([a-z_]+)(?: (.*))?")
VOICE_KEYS = {"CIRI_CIRILLA_01040512", "CIRI_CIRILLA_01040548", "CIRI_Q111_00536478", "CIRI_Q310_00579530"}
VOICE_EVENTS = {"installed", "unavailable", "cache_ready", "cache_unavailable", "decision", "post", "finished"}
VOICE_VALUES = {
    "key": VOICE_KEYS, "source": {"native_en", "en_cache", "ru_pcm", "en_cache_fallback"},
    "result": {"accepted", "rejected", "exception", "not_available"},
    "codec": {"1", "4"}, "mode": {"en-wem", "ru-pcm"}, "en_wem": {"0", "1"}, "ru_pcm": {"0", "1"},
}


def voice_event(line, source):
    if source not in {"melonloader", "latest", "game", "runtime"}:
        return None
    match = VOICE_LINE.fullmatch(re.sub(r"\x1b\[[0-9;]{0,20}m", "", line))
    if not match or match[1] not in VOICE_EVENTS:
        return None
    output = [f"source=voice_c1 event={match[1]}"]
    for field in (match[2] or "").split():
        key, _, value = field.partition("=")
        if value in VOICE_VALUES.get(key, ()) or (
            key in {"request", "playing_id", "event"}
            and re.fullmatch(r"[0-9]{1,10}", value) and int(value) <= 4294967295
        ):
            output.append(f"{'wwise_event' if key == 'event' else 'voice_source' if key == 'source' else key}={value}")
    return " ".join(output)


def safe_stat(path):
    item = path.lstat()
    if stat.S_ISLNK(item.st_mode) or getattr(item, "st_file_attributes", 0) & 0x400:
        raise OSError("Linked diagnostic path")
    return item


def children(path):
    try:
        if stat.S_ISDIR(safe_stat(path).st_mode):
            yield from path.iterdir()
    except OSError:
        return


def entries(root, platform):
    scope = root / "Logs"
    try:
        if not stat.S_ISDIR(safe_stat(scope).st_mode):
            return
    except OSError:
        return

    def scan(folder, depth):
        for path in children(folder):
            try:
                entry = safe_stat(path)
                if stat.S_ISREG(entry.st_mode) and LOG_NAME.fullmatch(path.name):
                    yield path, entry
                elif depth and stat.S_ISDIR(entry.st_mode) and path.name != "Sessions":
                    yield from scan(path, depth - 1)
            except OSError:
                continue

    yield from scan(scope, 3)
    branch = scope / platform
    try:
        if not stat.S_ISDIR(safe_stat(branch).st_mode):
            return
    except OSError:
        return
    sessions = []
    for path in children(branch / "Sessions"):
        try:
            item = safe_stat(path)
            if stat.S_ISDIR(item.st_mode):
                sessions.append((item.st_mtime_ns, path))
        except OSError:
            pass
    for _, folder in sorted(sessions, reverse=True)[:MAX_SESSIONS]:
        yield from scan(folder, 1)


def depot(root, relative):
    current = root
    for piece in relative.split("/"):
        current = current / piece
        try:
            if not stat.S_ISDIR(safe_stat(current).st_mode):
                return
        except OSError:
            return
    for path in children(current):
        try:
            item = safe_stat(path)
            if stat.S_ISREG(item.st_mode) and LOG_NAME.fullmatch(path.name):
                yield path, item
        except OSError:
            continue


def structured(line, source):
    if source == "lan-service":
        match = LAN_SERVICE.fullmatch(line)
        if match:
            role, event, category, initiator = match.groups()
            if event in EVENTS and category in ENUMS["category"] and initiator in ENUMS["initiator"]:
                return f"role={role} stage={event} category={category} initiator={initiator}"
    if source not in ("lan-game", "lan-client"):
        return None
    match = ACTIVITY.fullmatch(line)
    if not match or not UUID.fullmatch(match["id"]) or match["event"] not in EVENTS:
        return None
    fields = [f"match={match['id']}"]
    if match["role"]:
        fields.extend((f"role={match['role']}", f"player={match['player']}"))
    fields.append(f"event={match['event']}")
    for item in (match["fields"] or "").split():
        key, _, value = item.partition("=")
        if (value in ENUMS.get(key, ()) or (key in NUMERIC_FIELDS and NUMBER.fullmatch(value))
                or (key in BOOLEAN_FIELDS and value in ("True", "False"))
                or (key in ("type", "command") and re.fullmatch(r"[a-f0-9]{2}", value))):
            fields.append(f"{key}={value}")
    return " ".join(fields)


def safe_snapshot(path, inspected, source):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        actual = os.fstat(stream.fileno())
        if not stat.S_ISREG(actual.st_mode) or (actual.st_dev, actual.st_ino) != (inspected.st_dev, inspected.st_ino):
            raise OSError("Diagnostic file changed during collection")
        start = max(actual.st_size - MAX_TAIL, 0)
        stream.seek(start)
        data = stream.read(actual.st_size - start)
    # Skip a partial first line after seeking into the tail.
    if start:
        data = data.partition(b"\n")[2]
    lines = data.decode("utf-8", errors="replace").splitlines()
    result = []
    omitted = 0
    for line in lines:
        if len(line) > 4096:
            omitted += 1
            continue
        header = STAMP.match(line)
        prefix = header[1] + " " if header else ""
        content = line[header.end():] if header else line
        value = casual_event(content, source) or voice_event(content, source) or structured(content, source)
        if value is not None:
            result.append(prefix + value)
            continue
        text = line.casefold()
        for category, markers in MARKERS.items():
            if any(marker in text for marker in markers):
                level = next((name for name in ("fatal", "error", "warning", "debug", "info")
                              if re.search(rf"\b{name}\b", text)), "event")
                result.append(f"{prefix}source={source} level={level} category={category}")
                break
        else:
            omitted += 1
    return "\n".join(result) + ("\n" if result else ""), {"omitted_lines": omitted, "tail_only": bool(start)}


def export_directory(root, *, create=False):
    safe_stat(root)
    root = root.resolve(strict=True)
    directory = root / "Cache" / "DiagnosticExports"
    for folder in (directory.parent, directory):
        if create:
            folder.mkdir(exist_ok=True)
        try:
            if not stat.S_ISDIR(safe_stat(folder).st_mode):
                raise ValueError("Invalid diagnostic export directory")
        except FileNotFoundError:
            return None
    return directory


def prune(directory, now):
    if directory is None:
        return
    for path in children(directory):
        if not EXPORT_NAME.fullmatch(path.name):
            continue
        try:
            item = safe_stat(path)
            if stat.S_ISREG(item.st_mode) and item.st_mtime < now.timestamp() - TTL:
                path.unlink()
        except OSError:
            pass


def export(root, platform, version, destination=None, *, now=None):
    if platform not in ("Windows", "macOS") or not re.fullmatch(VERSION, version):
        raise ValueError("Invalid diagnostics identity")
    now = now or datetime.now(timezone.utc)
    directory = export_directory(root, create=True)
    prune(directory, now)
    root = root.resolve(strict=True)
    output = destination or directory / (
        f"GWENT-Reborn-Diagnostics-{platform}-{version}-{now:%Y%m%dT%H%M%SZ}-{uuid4().hex[:8]}.zip")
    files = list(entries(root, platform))
    for folder in ("Game/Client/MelonLoader", "Game/Client/MelonLoader/Logs", "Cache/Sessions",
                   "Runtime/macOS/gwent-ai/.runtime/logs"):
        files.extend(depot(root, folder))
    files.sort(key=lambda pair: pair[1].st_mtime_ns, reverse=True)
    manifest = {"schema": 1, "platform": platform, "version": version,
                "collected_at": now.isoformat(), "policy": "diagnostic metadata only", "files": [], "unavailable": 0}
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".part", delete=False) as pending:
        temporary = Path(pending.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            for index, (path, item) in enumerate(files[:MAX_FILES], 1):
                match = NATIVE_PREFIX.match(path.name.lower().removesuffix(".log"))
                name = "melonloader" if "MelonLoader" in path.parts else match[1] if match else "runtime"
                try:
                    snapshot, metadata = safe_snapshot(path, item, name)
                except OSError:
                    manifest["unavailable"] += 1
                    continue
                member = f"logs/{index:03d}-{name}.log"
                archive.writestr(member, snapshot)
                manifest["files"].append({"name": member, **metadata})
            archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        if output.exists() or output.is_symlink():
            raise FileExistsError("Diagnostic archive already exists")
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--platform", required=True, choices=("Windows", "macOS"))
    parser.add_argument("--version", required=True)
    parser.add_argument("--prune", action="store_true")
    args = parser.parse_args()
    if args.prune:
        prune(export_directory(args.root), datetime.now(timezone.utc))
    else:
        export(args.root, args.platform, args.version)
