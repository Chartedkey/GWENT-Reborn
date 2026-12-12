"""Require a selected or explicitly requested profile in the pinned Windows session."""
import argparse
from pathlib import Path


def configure(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("Unexpected Windows session while configuring local profiles.")
        source = source.replace(old, new)

    # A fresh build starts from the upstream profile adapter. An incremental
    # build reuses the already configured test.10 runtime byte for byte.
    old_backend = '        start(name, [sys.executable, str(paths.SERVER / "deploy" / f"{name}.py")], env)'
    previous_backend = '''        log = "server-registration" if name == "server" and "REBORN_CREATE_PROFILE" in env else name
        start(log, [sys.executable, "-X", "utf8", str(paths.SERVER / "deploy" / f"{name}.py")], env)'''
    if old_backend in source:
        replace('''        profiles = runpy.run_path(os.environ["REBORN_PROFILE_MODULE"])
        profile = profiles["session_profile"](Path(os.environ.get("REBORN_PROFILES", paths.RUNTIME)), ls.request, ls.default_username,
                                               os.environ.get("REBORN_CREATE_PROFILE"))
        if "REBORN_CREATE_PROFILE" in os.environ:
            return''', '''        profiles = runpy.run_path(os.environ["REBORN_PROFILE_MODULE"])
        profile_root = Path(os.environ.get("REBORN_PROFILES", paths.RUNTIME))
        create_profile = os.environ.get("REBORN_CREATE_PROFILE")
        if create_profile is None and not profiles["users"](profile_root):
            raise ValueError("Create a local profile in the launcher before starting the game.")
        profile = profiles["session_profile"](profile_root, ls.request, ls.default_username, create_profile)
        if create_profile is not None:
            return''')
        replace(old_backend, previous_backend)
        replace('[sys.executable, str(paths.SERVER / "commservice.py"), "--standalone"]',
                '[sys.executable, "-X", "utf8", str(paths.SERVER / "commservice.py"), "--standalone"]')
    replace(previous_backend, '''        command = [sys.executable, "-X", "utf8", str(paths.SERVER / "deploy" / f"{name}.py")]
        if name == "server" and "REBORN_CREATE_PROFILE" in env:
            helper = Path(env["REBORN_PROFILE_MODULE"]).with_name("profile_registration.py")
            definitions = ls.CLIENT / "Gwent_Data/StreamingAssets/data_definitions"
            command = [sys.executable, "-X", "utf8", "-B", str(helper), command[-1], str(definitions)]
            name = "server-registration"
        start(name, command, env)''')
    return source


def configure_lan(source):
    anchor = '            name = "server-registration"\n        start(name, command, env)'
    if source.count(anchor) != 1:
        raise ValueError("Unexpected profile launch point for LAN.")
    return source.replace(anchor, '''            name = "server-registration"
        elif name == "server" and "REBORN_LAN_BOOTSTRAP" in env:
            command = [sys.executable, "-X", "utf8", "-B", env["REBORN_LAN_BOOTSTRAP"], command[-1]]
        start(name, command, env)''')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--lan-only", action="store_true")
    args = parser.parse_args()
    path = args.session
    source = path.read_text(encoding="utf-8")
    patched = configure_lan(source if args.lan_only else configure(source))
    compile(patched, str(path), "exec")
    path.write_text(patched, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
