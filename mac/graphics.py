"""Install the optional DXMT renderer without changing the existing DXVK Wine tree."""
import ast
import contextlib
import hashlib
import os
from pathlib import Path
import shutil
import stat
import struct
import tarfile
import tempfile

import overlay
import support

DXMT = ("https://github.com/3Shain/dxmt/releases/download/v0.81/dxmt-v0.81.tar.gz",
        "476e59eccd974c3dc74510ea8a9d8d923684414ff1a67c3c76d919cc05eccbe3")
# Wine 11.0_1 cannot bootstrap child processes outside the upstream wrapper.
WINE = ("https://github.com/Sikarugir-App/Engines/releases/download/v1.0/WS12WineSikarugir10.0_8.tar.xz",
        "2a6bcf2a3bf13cddf825599b6bc1e3659cbf71e1282c6d77141a92f6ac8d4c68")
TEMPLATE = ("https://github.com/Sikarugir-App/Template/releases/download/v1.0/Template-1.0.26.tar.xz",
            "547ae98121ca80ce1c259eff44c4365d62c915ac47d5453e9480ef1f3f51eb9f")
FRAMEWORK_ROOT = "Template-1.0.26.app/Contents/Frameworks"
GSTREAMER = "GStreamer.framework/Versions/1.0"
# This digest covers the selected regular files and relative symlinks.
FRAMEWORK_DIGEST = "f6a288b66dff87aef16661edae33a541a06cd5e1841088bff097920fadea41c3"
# Pin the matching x86-64 PE/Unix pieces. DXMT v0.81 ships Wine builtin
# DLLs. Override them as builtin and leave the DXVK prefix untouched.
MODULES = {
    "x86_64-windows/d3d10core.dll": "b1ae6d474e8dacae443d3d1ce66e8750238dcb2ff941f19876e9904f2ca63664",
    "x86_64-windows/d3d11.dll": "f7a88e0c970063bc5919966e6831ae24a000242c0e4591a2770a07c69ae72dbe",
    "x86_64-windows/dxgi.dll": "92ed6ac27f7c8de575aae0f947df63c7b006b8530ea6cec325f31711af5c21a2",
    "x86_64-windows/winemetal.dll": "41b5e68aaed2b8625e096faefa6e10aa8a9461b31747232be9cfe968442dbb77",
    "x86_64-unix/winemetal.so": "e45f6c936ac61e241c40b86a49f1ac59706de68bb392b32d5be5b8e1ed585ca0",
}
WINE_FILES = {
    "bin/wine": "44f32defb3bde419e08a8d4d2a64633c8522e218e02fd5ad7ca0241fc1c45a5e",
    "bin/wineserver": "9ff32b0c77da11635ae2eb602b4c8cb8e1307c0ed9bc850fcb706932dcd6d920",
    "lib/wine/x86_64-unix/winemac.so": "40ac732abaa0a44716d944cc9982c04bcc56c0a206b66c313fe7cc3837404f94",
    "lib/wine/x86_64-unix/ntdll.so": "76c86e42859579d4176bf32879bd90b5f0f82eb6b4f74d1b4ce1a06e63af806c",
}
DXMT_PREFIX = "wine-dxmt"
OVERRIDES = "version=n,b;mscoree=n,b;d3d11,dxgi,d3d10core,winemetal=b"


def verify_file(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Файл DXMT недоступен. {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Контрольная сумма компонента DXMT не совпала. {path.name}")


def pe_machine(path):
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError(f"DXMT ожидал PE DLL. {path.name}")
        stream.seek(struct.unpack_from("<I", header, 60)[0])
        machine = stream.read(6)
    if len(machine) != 6 or machine[:4] != b"PE\0\0":
        raise ValueError(f"Повреждён заголовок PE. {path.name}")
    return struct.unpack_from("<H", machine, 4)[0]


def verify_tree(wine):
    if not wine.is_dir() or wine.is_symlink():
        raise ValueError("Каталог Wine для DXMT недоступен.")
    for name, digest in WINE_FILES.items():
        path = wine / name
        verify_file(path, digest)
        cpu, target = support.macho_target(path)
        if cpu != 0x01000007 or target > (15, 0, 0):
            raise ValueError(f"Компонент Wine несовместим с macOS 15.0. {name}")
    for name, digest in MODULES.items():
        path = wine / "lib/wine" / name
        verify_file(path, digest)
        if path.suffix == ".dll":
            if pe_machine(path) != 0x8664:
                raise ValueError(f"Ожидался DXMT для x86-64. {name}")
        elif support.macho_target(path) != (0x01000007, (15, 0, 0)):
            raise ValueError(f"Компонент DXMT несовместим с macOS 15.0. {name}")


def extract_wine(archive_path, destination):
    with tarfile.open(archive_path, "r:xz") as archive:
        members = archive.getmembers()
        if len(members) > 16000 or sum(item.size for item in members) > 2 * 1024**3:
            raise ValueError("Размер пакета Wine превышает предел.")
        if any(Path(item.name).parts[:1] != ("wswine.bundle",) or
               ".." in Path(item.name).parts or item.islnk() for item in members):
            raise ValueError("Пакет Wine содержит недопустимый путь.")
        archive.extractall(destination, members=members, filter="data")


def install_modules(archive_path, wine):
    with tarfile.open(archive_path, "r:gz") as archive:
        for name, expected in MODULES.items():
            member = archive.getmember(f"v0.81/{name}")
            if not member.isfile() or not 0 < member.size <= 64 * 1024**2:
                raise ValueError(f"Недопустимый файл в пакете DXMT. {name}")
            target = wine / "lib/wine" / name
            if not target.parent.resolve().is_relative_to(wine):
                raise ValueError(f"Недопустимый путь установки DXMT. {name}")
            pending = target.with_suffix(".reborn-part")
            with archive.extractfile(member) as source, pending.open("xb") as output:
                shutil.copyfileobj(source, output)
            verify_file(pending, expected)
            mode = target.stat().st_mode if target.exists() else 0o644
            pending.chmod(stat.S_IMODE(mode))
            pending.replace(target)


def framework_digest(frameworks):
    check = hashlib.sha256()
    for path in sorted(frameworks.rglob("*"), key=lambda item: item.relative_to(frameworks).as_posix()):
        name = path.relative_to(frameworks).as_posix().encode()
        if path.is_symlink():
            if not path.resolve(strict=True).is_relative_to(frameworks.resolve()):
                raise ValueError(f"Недопустимая ссылка в библиотеках DXMT. {path.name}")
            content = b"L" + os.readlink(path).encode()
        elif path.is_file():
            with path.open("rb") as stream:
                content = b"F" + hashlib.file_digest(stream, "sha256").digest()
        elif path.is_dir():
            continue
        else:
            raise ValueError(f"Недопустимый файл в библиотеках DXMT. {path.name}")
        check.update(name + b"\0" + content + b"\0")
    return check.hexdigest()


def extract_frameworks(archive_path, destination):
    with tarfile.open(archive_path, "r:xz") as archive:
        members = []
        prefix = FRAMEWORK_ROOT + "/"
        for member in archive:
            if not member.name.startswith(prefix):
                continue
            relative = member.name[len(prefix):]
            path = Path(relative)
            if (not path.parts or path.is_absolute() or ".." in path.parts or member.islnk()):
                raise ValueError("Пакет библиотек DXMT содержит недопустимый путь.")
            if (len(path.parts) == 1 and path.suffix == ".dylib") or path.parts[0] == "GStreamer.framework":
                members.append(member.replace(name=relative))
        if not members or len(members) > 16000 or sum(item.size for item in members) > 1024**3:
            raise ValueError("Недопустимый размер пакета библиотек DXMT.")
        archive.extractall(destination, members=members, filter="data")


def prepare_frameworks(wine, cache, fetch, env):
    destination = wine / "Frameworks"
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or framework_digest(destination) != FRAMEWORK_DIGEST:
            raise ValueError("Нарушена целостность локальных библиотек DXMT.")
        return
    print("DXMT. Подготовка локальных динамических библиотек Wine…", flush=True)
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    archive = cache / "Template-1.0.26.tar.xz"
    fetch(*TEMPLATE, archive, env)
    with tempfile.TemporaryDirectory(prefix=".reborn-frameworks-", dir=wine) as staging:
        frameworks = Path(staging) / "Frameworks"
        extract_frameworks(archive, frameworks)
        if framework_digest(frameworks) != FRAMEWORK_DIGEST:
            raise ValueError("Контрольная сумма библиотек DXMT не совпала.")
        frameworks.rename(destination)


def wine_library_environment(wine):
    frameworks = wine / "Frameworks"
    gstreamer = frameworks / GSTREAMER
    # Resolve Wine’s missing @rpath dependencies after system install names.
    # An override path would shadow macOS libiconv in system frameworks.
    return {
        "DYLD_FALLBACK_LIBRARY_PATH": os.pathsep.join(map(str, (
            frameworks, gstreamer / "lib", wine / "lib/wine/x86_64-unix",
        ))),
        "GST_PLUGIN_SYSTEM_PATH_1_0": str(gstreamer / "lib/gstreamer-1.0"),
        "GST_PLUGIN_PATH_1_0": "",
        "GST_PLUGIN_SCANNER_1_0": str(gstreamer / "libexec/gstreamer-1.0/gst-plugin-scanner"),
    }


def prepare_dxmt(ai, fetch, env, storage=None):
    local = ai / ".local"
    destination = (storage.path("Runtime/macOS/Renderers/DXMT/wine-dxmt-0.81-10.0_8") if storage
                   else local / "wine-dxmt-0.81-10.0_8")
    cache = storage.path("Cache/Downloads") if storage else local / "downloads"
    if destination.exists():
        verify_tree(destination)
        prepare_frameworks(destination, cache, fetch, env)
        return destination
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    wine_archive = cache / "WS12WineSikarugir10.0_8.tar.xz"
    dxmt_archive = cache / "dxmt-v0.81.tar.gz"
    print("DXMT. Загрузка Wine и графических компонентов…", flush=True)
    fetch(*WINE, wine_archive, env)
    fetch(*DXMT, dxmt_archive, env)
    print("DXMT. Проверка и подготовка отдельного окружения Wine…", flush=True)
    with tempfile.TemporaryDirectory(prefix=".dxmt-stage-", dir=destination.parent) as work:
        staging = Path(work).resolve()
        extract_wine(wine_archive, staging)
        wine = staging / "wswine.bundle"
        install_modules(dxmt_archive, wine)
        verify_tree(wine)
        prepare_frameworks(wine, cache, fetch, env)
        wine.rename(destination)
    return destination


def dxmt_session(source):
    text = overlay.replace_once(source, 'else RUNTIME / "wine"', f'else RUNTIME / "{DXMT_PREFIX}"')
    text = overlay.replace_once(
        text, 'WINEDLLOVERRIDES="version=n,b;mscoree=n,b;" + ",".join(DXVK_DLLS) + "=n",',
        f'WINEDLLOVERRIDES={OVERRIDES!r},')
    text = overlay.replace_once(
        text, '        env["WINEDLLOVERRIDES"] = game_overrides\n',
        '''        env["WINEDLLOVERRIDES"] = game_overrides
        env["DXMT_LOG_PATH"] = wine_path(LOG_DIR).replace("\\\\", "/")
        env["DXMT_LOG_LEVEL"] = "info"
        if not args.smoke:
            system32 = prefix / "drive_c/windows/system32"
            if not system32.resolve().is_relative_to(prefix.resolve()):
                raise ValueError("Каталог DLL выходит за пределы префикса DXMT.")
            pending = system32 / ".reborn-winemetal.dll"
            pending.unlink(missing_ok=True)
            shutil.copyfile(WINE_ROOT / "lib/wine/x86_64-windows/winemetal.dll", pending)
            pending.replace(system32 / "winemetal.dll")
''')
    # Apply the loader environment inside the Python session. Protected system
    # executables in run-local.sh can strip DYLD_* while starting the session.
    text = overlay.replace_once(text, '        wine_log = (LOG_DIR / "wine-setup.log").open("w")',
                                '        env.update(REBORN_DXMT_LIBRARIES)\n'
                                '        wine_log = (LOG_DIR / "wine-setup.log").open("w")')
    text = overlay.replace_once(
        text, 'service_dir = RUNTIME / "wine/drive_c/ProgramData/GOG.com/Galaxy/redists"',
        """service_dir = prefix / "drive_c/ProgramData/GOG.com/Galaxy/redists"
        if not service_dir.resolve().is_relative_to(prefix.resolve()):
            raise ValueError("Каталог службы Galaxy выходит за пределы активного префикса Wine.")""")
    text = overlay.replace_once(
        text,
        '        shutil.copy2(\n            ROOT / "dist/GalaxyCommunication.exe",\n'
        '            service_dir / "GalaxyCommunication.exe",\n        )',
        """        # Repair a previously created service whose executable was copied to the DXVK prefix.
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=service_dir, prefix=".reborn-galaxy-") as staging:
            pending = Path(staging) / "GalaxyCommunication.exe"
            shutil.copyfile(ROOT / "dist/GalaxyCommunication.exe", pending)
            # Replacing the destination never follows a stale executable symlink.
            pending.replace(service_dir / "GalaxyCommunication.exe")""")
    text = overlay.replace_once(
        text, '            allowed=(0, 32),\n        )',
        r"""            allowed=(0, 32),
        )
        galaxy_status = subprocess.run(
            [wine, r"C:\windows\system32\sc.exe", "query", "GalaxyCommunication"],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=15, text=True, errors="replace",
        )
        wine_log.write(galaxy_status.stdout)
        wine_log.flush()
        if galaxy_status.returncode or not re.search(r"^\s*STATE\s*:\s*4\s+RUNNING\s*$",
                                                    galaxy_status.stdout, re.MULTILINE):
            raise RuntimeError("GalaxyCommunication не перешла в SERVICE_RUNNING в активном префиксе Wine.")""")
    start = text.index("        # Proton installs these native DXVK DLLs")
    end = text.index("        if MACOS:", start)
    # wineboot populates builtin DXMT DLLs from the dedicated Wine tree.
    # Do not let the upstream copy step install DXVK over those DLLs.
    text = text[:start] + text[end:]
    ast.parse(text)
    return text


def capture_unity_log(ai, renderer, logs, started):
    prefix = ai / ".runtime" / (DXMT_PREFIX if renderer == "dxmt" else "wine")
    for candidate in prefix.glob("drive_c/users/*/AppData/LocalLow/CDProjektRED/Gwent/output_log.txt"):
        if (not candidate.is_file() or not candidate.resolve().is_relative_to(prefix.resolve()) or
                candidate.stat().st_mtime < started):
            continue
        with candidate.open("rb") as stream:
            stream.seek(max(0, candidate.stat().st_size - 2 * 1024**2))
            (logs / "unity-graphics.log").write_bytes(stream.read(2 * 1024**2))
        break

@contextlib.contextmanager
def session_environment(ai, renderer, fetch, env, transform=None, storage=None):
    if renderer not in ("dxvk", "dxmt"):
        raise ValueError("Неизвестный графический слой.")
    if renderer == "dxvk" and transform is None:
        yield env
        return
    scripts = ai / "scripts"
    source = (scripts / "local_session.py").read_text(encoding="utf-8")
    if renderer == "dxmt":
        wine = prepare_dxmt(ai, fetch, env, storage)
        source = "REBORN_DXMT_LIBRARIES = " + repr(wine_library_environment(wine)) + "\n" + dxmt_session(source)
        env = env | {"GWENT_WINE_ROOT": str(wine), "GWENT_WINE_DEBUG": "+loaddll"}
    if transform is not None:
        source = transform(source)
    # The canonical script stays hash-verified and compatible with rollback.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix=".reborn-dxmt-" if renderer == "dxmt" else ".reborn-session-",
                                     suffix=".py", dir=scripts) as replacement:
        replacement.write(source)
        replacement.flush()
        yield env | {"GWENT_SESSION_PROGRAM": replacement.name}
