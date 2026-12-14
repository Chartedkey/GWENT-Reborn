"""Install and control a user-owned macOS LaunchAgent for Reborn Server."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler
from uuid import uuid4

PACKAGE = Path(__file__).resolve().parent
sys.path.insert(0, str(PACKAGE / "tools"))
from dependency_archive import ordinary
from storage_maintenance import atomic_json, sync_directory

LABEL = "org.chartedkey.reborn-server"
HTTP = build_opener(ProxyHandler({}))


def private_directory(path):
    ordinary(path).mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"Требуется закрытый каталог пользователя с режимом 700: {path}")


def launchctl(*args, check=True):
    return subprocess.run(["/bin/launchctl", *map(str, args)], check=check, timeout=20,
                          capture_output=True, text=True)


class Installation:
    def __init__(self, root, home, *, label=LABEL, domain=None):
        self.root = ordinary(root)
        self.program = root / "Program"
        self.state = root / "State"
        self.config = root / "config.json"
        self.logs = root / "Logs"
        self.runtime_job = root / f"{label}.plist"
        self.login_job = home / "Library/LaunchAgents" / f"{label}.plist"
        self.domain = domain or f"gui/{os.getuid()}"
        self.label = label
        self.service = f"{self.domain}/{self.label}"

    @contextmanager
    def operations(self):
        fd = os.open(ordinary(self.root / ".management.lock"),
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        with os.fdopen(fd, "r+") as lock:
            if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
                raise ValueError("Файл блокировки должен быть обычным файлом")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("Уже выполняется другая операция управления") from error
            yield

    def engine(self, *args, config=None, program=None):
        program = program or self.program
        result = subprocess.run(
            [str(program / "python/bin/python3"), "-E", "-s", "-B", str(program / "tools/reborn-server/server.py"),
             "--config", str(config or self.config), *map(str, args)],
            check=True, timeout=120, text=True, capture_output=True,
        )
        return result.stdout.strip()

    def install(self):
        private_directory(self.root)
        with self.operations():
            if ordinary(self.program).exists():
                raise ValueError("Сервер уже установлен. Откройте «Управление.command».")
            private_directory(self.state)
            private_directory(self.logs)
            if not ordinary(self.config).exists():
                atomic_json(self.config, {"state_dir": str(self.state), "port": 18765,
                                          "backup_dir": None, "backup_mount": None, "backup_retry_seconds": 60})
            self.read_config()
            with tempfile.TemporaryDirectory(prefix=".install-", dir=self.root) as tmp:
                stage = Path(tmp) / "Program"
                stage.mkdir(mode=0o700)
                for name in ("python", "tools"):
                    shutil.copytree(PACKAGE / name, stage / name, symlinks=True)
                for name in ("manage.py", "Управление.command", "README.md", "RUNTIME-SOURCE.txt"):
                    shutil.copy2(PACKAGE / name, stage / name)
                self.engine("init", program=stage)
                stage.rename(self.program)
                sync_directory(self.root)

    def read_config(self):
        value = json.loads(ordinary(self.config).read_bytes())
        if not isinstance(value, dict) or value.get("state_dir") != str(self.state):
            raise ValueError("Конфигурация должна использовать локальный каталог State")
        if type(value.get("port")) is not int or not 1 <= value["port"] <= 65535:
            raise ValueError("Некорректный порт")
        return value

    def write_job(self, path, *, at_login):
        path = ordinary(path)
        private_directory(self.logs)
        ordinary(self.logs / "server.log")
        ordinary(self.logs / "stdout.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        config = {
            "Label": self.label, "RunAtLoad": at_login,
            "ProgramArguments": [str(self.program / "python/bin/python3"), "-E", "-s", "-B",
                                 str(self.program / "tools/reborn-server/server.py"),
                                 "--config", str(self.config), "serve"],
            "WorkingDirectory": str(self.root), "StandardErrorPath": str(self.logs / "server.log"),
            "StandardOutPath": str(self.logs / "stdout.log"), "Umask": 0o077,
        }
        with tempfile.TemporaryDirectory(prefix=".job-", dir=path.parent) as tmp:
            candidate = Path(tmp) / "job.plist"
            with candidate.open("xb") as file:
                plistlib.dump(config, file)
                file.flush()
                os.fsync(file.fileno())
            candidate.replace(path)
        sync_directory(path.parent)

    def registered(self):
        return launchctl("print", self.service, check=False)

    def healthy(self):
        port = self.read_config()["port"]
        try:
            with HTTP.open(f"http://127.0.0.1:{port}/healthz", timeout=1) as response:
                return json.load(response) == {"status": "ok", "schema": 1}
        except (OSError, ValueError, URLError):
            return False

    def start(self):
        with self.operations():
            self._start()

    def _start(self):
        registered = self.registered()
        if registered.returncode:
            self.write_job(self.runtime_job, at_login=False)
            launchctl("bootstrap", self.domain, self.runtime_job)
            registered = self.registered()
        if not re.search(r"^\s*pid = [1-9]\d*\s*$", registered.stdout, re.M):
            launchctl("kickstart", self.service)
        for _ in range(30):
            # The health response alone might belong to another listener.
            if re.search(r"^\s*pid = [1-9]\d*\s*$", self.registered().stdout, re.M) and self.healthy():
                return
            time.sleep(0.25)
        raise ValueError("Сервер не подтвердил готовность. Откройте журнал.")

    def stop(self):
        with self.operations():
            self._stop()

    def _stop(self):
        if self.registered().returncode == 0:
            launchctl("bootout", self.service)
        # Wait until the old process has returned its exclusive service lock.
        lock_path = ordinary(self.state / "service.lock")
        if lock_path.exists():
            with lock_path.open("r") as lock:
                for _ in range(40):
                    try:
                        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        return
                    except BlockingIOError:
                        time.sleep(0.25)
            raise ValueError("Сервер ещё останавливается")

    def restart(self):
        with self.operations():
            self._stop()
            self._start()

    def status(self):
        job = self.registered()
        running = bool(re.search(r"^\s*pid = [1-9]\d*\s*$", job.stdout, re.M))
        return {"running": running, "healthy": running and self.healthy(),
                "autostart": ordinary(self.login_job).is_file(),
                "backup": self.read_config()["backup_dir"]}

    def autostart(self, enabled):
        with self.operations():
            if enabled:
                if not self.status()["healthy"]:
                    raise ValueError("Сначала запустите сервер и проверьте его состояние")
                self.write_job(self.login_job, at_login=True)
            else:
                ordinary(self.login_job).unlink(missing_ok=True)

    def set_nas(self, mount, directory):
        if mount or directory:
            mount, directory = Path(mount), Path(directory)
            if mount.parent != Path("/Volumes") or not directory.is_relative_to(mount) or directory == mount:
                raise ValueError("Укажите том /Volumes/Имя и отдельный каталог внутри тома")
            if ".." in directory.parts or ".." in mount.parts:
                raise ValueError("Пути '..' не допускаются")
        else:
            mount = directory = None
        with self.operations():
            value = self.read_config()
            value.update(backup_mount=str(mount) if mount else None, backup_dir=str(directory) if directory else None)
            atomic_json(self.config, value)

    def restore_test(self, source):
        source = Path(source)
        if not source.is_absolute():
            raise ValueError("Укажите абсолютный путь к каталогу снимка")
        with self.operations():
            root = ordinary(self.root / "Restored" / uuid4().hex)
            private_directory(root)
            config = root / "config.json"
            atomic_json(config, {"state_dir": str(root / "State")})
            self.engine("restore", source, config=config)
            return root / "State"

    def journal(self):
        with ordinary(self.logs / "server.log").open("rb") as file:
            file.seek(max(0, os.fstat(file.fileno()).st_size - 32768))
            print(file.read().decode("utf-8", errors="replace"))


def menu(installation):
    operations = {
        "1": ("Запустить", installation.start),
        "2": ("Остановить", installation.stop),
        "3": ("Перезапустить", installation.restart),
        "4": ("Состояние", lambda: print(json.dumps(installation.status(), ensure_ascii=False, indent=2))),
        "5": ("Настроить NAS", lambda: configure_nas(installation)),
        "6": ("Снимок сейчас", lambda: print(installation.engine("backup-now"))),
        "7": ("Журнал", installation.journal),
        "8": ("Включить автозапуск после проверки", lambda: enable_login(installation)),
        "9": ("Отключить автозапуск", lambda: installation.autostart(False)),
        "10": ("Восстановить в тестовый каталог", lambda: print(installation.restore_test(
                 input("Абсолютный путь к каталогу снимка: ").strip()))),
    }
    installation.read_config()
    while True:
        print("\nReborn Server")
        for key, (title, _) in operations.items():
            print(f"{key}. {title}")
        print("0. Выйти")
        try:
            choice = input("> ").strip()
        except EOFError:
            return
        if choice == "0":
            return
        if choice in operations:
            try:
                operations[choice][1]()
                print("Готово.")
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                report(error)


def configure_nas(installation):
    mount = input("Точка монтирования /Volumes/… или Enter для отключения NAS: ").strip()
    directory = input("Абсолютный путь к каталогу копий: ").strip() if mount else ""
    if mount and not directory:
        raise ValueError("Укажите каталог копий внутри тома")
    installation.set_nas(mount, directory)
    print("Настройки применятся при следующем запуске или перезапуске.")


def enable_login(installation):
    if input("После успешной проверки на Mac введите ДА: ").strip() == "ДА":
        installation.autostart(True)
        print("Сервер будет запускаться при входе пользователя.")


def report(error):
    detail = getattr(error, "stderr", None)
    print((detail or str(error)).strip(), file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "menu"))
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.exit(1, "Требуется macOS ARM64.\n")
    os.umask(0o077)
    home = Path.home().resolve()
    installation = Installation(home / "Library/Application Support/Reborn Server", home)
    try:
        if args.action == "install":
            installation.install()
            print(f"Установлено в {installation.program}")
        menu(installation)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
