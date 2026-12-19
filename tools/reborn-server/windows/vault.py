"""Local policy and a single best-effort Windows mirror worker. No network I/O on the command channel."""
from contextlib import contextmanager
from datetime import datetime
import base64
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4
import threading

from backups import DATABASE, MANIFEST, copy_file, manifest_for
from dependency_archive import ordinary
from storage_maintenance import atomic_json, sha

DEFAULT = dict(time="00:00", daily=7, manual=5, path="", credential="", pins=[], sent={}, volume=None)
ERRORS = (OSError, ValueError, sqlite3.Error)


def protect(data, decrypt=False):
    """DPAPI scoped to the service identity. Never put credentials on a command line."""
    import ctypes as c

    class Blob(c.Structure):
        _fields_ = [("length", c.c_uint32), ("data", c.c_void_p)]

    buf = c.create_string_buffer(data)
    source, dest = Blob(len(data), c.addressof(buf)), Blob()
    api = c.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(dest)):
        raise OSError("DPAPI unavailable")
    try:
        return c.string_at(dest.data, dest.length)
    finally:
        c.memset(dest.data, 0, dest.length)
        c.windll.kernel32.LocalFree(c.c_void_p(dest.data))


@contextmanager
def share(root, credential):
    if not credential:
        yield
        return
    import ctypes as c

    class Resource(c.Structure):
        _fields_ = [("scope", c.c_uint32), ("kind", c.c_uint32), ("display", c.c_uint32),
                    ("usage", c.c_uint32), ("local", c.c_wchar_p), ("remote", c.c_wchar_p),
                    ("comment", c.c_wchar_p), ("provider", c.c_wchar_p)]

    account, password = json.loads(protect(base64.b64decode(credential), True))
    resource = Resource(kind=1, remote=root.drive)
    mpr = c.windll.mpr
    code = mpr.WNetAddConnection2W(c.byref(resource), password, account, 4)
    if code:
        raise c.WinError(code)
    try:
        yield
    finally:
        mpr.WNetCancelConnection2W(root.drive, 0, False)


def volume(root):
    if os.name != "nt" or root.drive.startswith("\\\\"):
        return None
    import ctypes as c
    serial = c.c_uint32()
    if c.windll.kernel32.GetDriveTypeW(root.anchor) not in (2, 3):
        raise ValueError("Select a local drive or UNC")
    if not c.windll.kernel32.GetVolumeInformationW(root.anchor, None, 0, c.byref(serial), None, None, None, 0):
        raise c.WinError()
    return serial.value


def validate(p, core):
    if any(type(p[k]) is not int or not 1 <= p[k] <= 90 for k in ("daily", "manual")):
        raise ValueError("Retention out of range")
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", p["time"]):
        raise ValueError("Invalid local time")
    if not p["path"]:
        return
    root = Path(p["path"])
    if (not root.is_absolute() or ".." in root.parts or str(root).startswith(("\\\\?", "\\\\."))
            or any(str(b) in ("", ".") or b.endswith((" ", ".")) or ":" in b for b in root.parts[1:])
            or any(root.is_relative_to(x) or x.is_relative_to(root)
                   for x in (core.config.state, core.cycle.local, core.restored))):
        raise ValueError("Choose a separate backup folder")
    if os.name == "nt" and not (re.fullmatch("[A-Za-z]:", root.drive) or
            re.fullmatch(r"\\\\[^\\/:@]+\\[^\\/:@]+", root.drive)):
        raise ValueError("Invalid destination")


def deliver(item, remote, digest, still_current):
    # SQLite on UNC is unreliable. Verify the local bundle, then compare both files byte for byte by hash.
    if manifest_for(item)["sha256"] != digest:
        raise ValueError("Changed source")
    dest = ordinary(remote / item.name)
    def verify(path):
        if sha(ordinary(path / DATABASE)) != digest or sha(ordinary(path / MANIFEST)) != sha(item / MANIFEST):
            raise ValueError("Snapshot conflict")
    if dest.exists():
        verify(dest)
        return
    # Inherit the destination ACL. A 0700 temp directory on SMB would be
    # restricted to the Windows service SID instead of the remote principal.
    stage = remote / (".reborn-" + uuid4().hex)
    stage.mkdir()
    try:
        for filename in (DATABASE, MANIFEST):
            copy_file(item / filename, stage / filename)
        verify(stage)
        if not still_current():
            return
        stage.rename(dest)
        verify(dest)
    finally:
        if ordinary(stage).is_dir():
            for filename in (DATABASE, MANIFEST):
                ordinary(stage / filename).unlink(missing_ok=True)
            stage.rmdir()


class Vault:
    def __init__(self, core):
        self.core = core
        self.file = ordinary(core.config.state / "backup-policy.json")
        self.signal = threading.Event()
        self.status = dict(state="off", free=None, checkedAt=None)
        self.policy = DEFAULT.copy()
        self.broken = False
        if self.file.exists():
            try:
                p = json.loads(self.file.read_bytes())
                validate(p, core)
                if (set(p) != set(DEFAULT) or not isinstance(p["pins"], list)
                        or not isinstance(p["sent"], dict) or not isinstance(p["credential"], str)):
                    raise ValueError("Invalid policy")
                self.policy = p
            except (*ERRORS, KeyError, TypeError):
                self.broken = True
                self.status["state"] = "invalid"
                logging.error("Backup policy unreadable. Rotation suspended")
        if self.policy["path"]:
            self.status["state"] = "waiting"

    def update(self, **fields):
        if self.broken:
            raise ValueError("Repair policy first")
        updated = {**self.policy, **fields}
        atomic_json(self.file, updated)
        self.policy = updated

    def configure(self, args):
        p = {k: args[k] for k in ("daily", "manual", "time", "path")}
        validate(p, self.core)
        if p["path"]:
            root = Path(p["path"])
            p["path"] = str(root)
            if p["path"] != self.policy["path"]:
                p["volume"] = volume(root)
        user, password = args.get("user", ""), args.get("password", "")
        if user or password:
            if not (user and password and p["path"].startswith("\\\\") and os.name == "nt"):
                raise ValueError("Credentials require a network folder")
            secret = json.dumps([user, password]).encode()
            p["credential"] = base64.b64encode(protect(secret)).decode()
        elif p["path"] != self.policy["path"] or args.get("clear"):
            p["credential"] = ""
        if p["path"] != self.policy["path"]:
            p["sent"] = {}
        self.update(**p)
        self.status = dict(state="waiting" if p["path"] else "off", free=None, checkedAt=None)
        self.signal.set()

    def info(self):
        return {**self.status, **{k: self.policy[k] for k in ("daily", "manual", "time", "path")},
                "credentials": bool(self.policy["credential"])}

    def retain(self, item, digest):
        return (self.broken or item.name in self.policy["pins"] or
                (self.policy["path"] and self.policy["sent"].get(item.name) != digest))

    def pin(self, name, on):
        pins = set(self.policy["pins"])
        if on:
            pins.add(name)
        else:
            pins.discard(name)
        self.update(pins=sorted(pins))

    def tick(self):
        current = self.policy
        if not current["path"]:
            return
        root = Path(current["path"])
        state, free = "ready", None
        try:
            with share(root, current["credential"]):
                if volume(root) != current["volume"] or not ordinary(root).is_dir():
                    raise FileNotFoundError()
                # Probe actual write permission under the service account, even with no new snapshots.
                with NamedTemporaryFile(prefix=".reborn-check-", dir=root) as probe:
                    probe.write(b"ok")
                    probe.flush()
                free = shutil.disk_usage(root).free
                items = {}
                for item in sorted(self.core.cycle.local.glob("reborn-*"), reverse=True):
                    if self.policy is not current:
                        return
                    if not self.core.bundle.fullmatch(item.name):
                        continue
                    try:
                        manifest = ordinary(item / MANIFEST)
                        digest = json.loads(manifest.read_bytes())["sha256"]
                        if (current["sent"].get(item.name) != digest or
                                not ordinary(root / item.name / DATABASE).is_file() or
                                not ordinary(root / item.name / MANIFEST).is_file()):
                            deliver(item, root, digest, lambda: self.policy is current)
                        items[item.name] = digest
                    except (ValueError, KeyError, TypeError, sqlite3.Error):
                        state = "conflict"
                with self.core.backup_lock:
                    if current is self.policy and current["sent"] != items:
                        self.update(sent=items)
                        current = self.policy
        except OSError as exc:
            state = "denied" if isinstance(exc, PermissionError) or getattr(exc, "winerror", 0) in (86, 1219, 1326) else "offline"
        except (ValueError, TypeError):
            state = "invalid"
        with self.core.backup_lock:
            if self.policy is current:
                if state != self.status["state"]:
                    logging.log(logging.INFO if state == "ready" else logging.WARNING, "External backup %s", state)
                self.status = dict(state=state, free=free, checkedAt=datetime.now().astimezone().isoformat())

    def work(self, stop):
        while not stop.is_set():
            self.signal.clear()
            try:
                self.tick()
            except Exception as error:
                logging.warning("Mirror deferred (%s)", type(error).__name__)
            self.signal.wait(60)
