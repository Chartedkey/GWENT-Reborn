"""Add the pre-authentication Unity session to the pinned Windows runtime."""
import argparse
from pathlib import Path
import re
import sys
import textwrap
import traceback
from types import ModuleType


def validate_first_login_name(value):
    name = value.strip(" ")
    if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9 _-]{1,40}", name) or not any(c.isalnum() for c in name):
        raise ValueError("Invalid first-login nickname.")
    return name


def finish_first_login(request_file, root, profiles, request, default_username):
    if request_file.with_suffix(".failed").exists():
        raise RuntimeError("The native first-login dialog failed. See first-login-diagnostics.log.")
    if not request_file.exists():
        return None
    with request_file.open("rb") as submitted:
        data = submitted.read(121)
    if len(data) > 120:
        raise ValueError("Invalid first-login request size.")
    name = validate_first_login_name(data.decode("utf-8"))
    # Re-check the authoritative catalog immediately before registration.
    if profiles["users"](root):
        raise ValueError("A local profile appeared during first login. Restart to select it.")
    return profiles["session_profile"](root, request, default_username, name)


def record_bootstrap_error(diagnostics, stage, error, *private_paths):
    details = "".join(traceback.format_exception(error))
    for path in private_paths:
        details = re.sub(re.escape(str(path)), "[private]", details, flags=re.IGNORECASE)
    with diagnostics.open("a", encoding="utf-8") as log:
        log.write(f"stage={stage} component=Windows session\n{details}")


def transform(source):
    def section(start, end):
        if source.count(start) != 1 or source.count(end) != 1:
            raise ValueError("Pinned Windows session no longer matches the first-login patch.")
        i = source.index(start)
        j = source.index(end, i)
        return source[i:j]

    body = section('        import runpy\n', '    finally:\n        stop_all()\n')
    gamestart = '        game_env = dict(env)\n'
    history = '        games = profiles["match_dir"]'
    checks = '        import ssl\n'
    display = '        display = (\n'
    start = '        log = (ls.LOG_DIR / "game.log")'
    bind = '        users_file = paths.RUNTIME / "users.json"'
    game_env = section(gamestart, history)
    verify = section(checks, display)
    display_args = section(display, start)
    old_runner = body[body.index(start):]
    old_banner = section('        print(\n            f"Launching Gwent as', '        restarting = {}\n')
    runner = old_runner.replace('"game.log"', 'log_name', 1).replace(old_banner, '')
    runner = textwrap.indent(runner, "    ")
    profile_setup = '''        import runpy
        profile_module = Path(os.environ["REBORN_PROFILE_MODULE"])
        profiles = runpy.run_path(str(profile_module))
        root = Path(os.environ.get("REBORN_PROFILES", paths.RUNTIME))
        create = os.environ.get("REBORN_CREATE_PROFILE")
        profile = None
        if create is not None or profiles["users"](root):
            profile = profiles["session_profile"](root, ls.request, ls.default_username, create)
        elif any((root / name).exists() for name in ("profile.json", "profiles.json")):
            raise ValueError("The recorded local profiles are missing from the database. Restore the saved database.")
        if create is not None:
            return

'''
    onboarding = '''        if profile is None:
            first_login = runpy.run_path(str(profile_module.with_name("FirstLoginSetup.py")))
            verify_services()
            with tempfile.TemporaryDirectory(prefix="first-login-", dir=os.environ.get("REBORN_SESSION_CACHE", paths.RUNTIME)) as scratch:
                request_file = Path(scratch) / "nickname"
                diagnostics = ls.LOG_DIR / "first-login-diagnostics.log"
                diagnostics.write_text("stage=launch-native-client\\n", encoding="utf-8")
                onboarding_env = game_env | {
                    "REBORN_FIRST_LOGIN_FILE": str(request_file),
                    "REBORN_FIRST_LOGIN_DIAGNOSTICS": str(diagnostics),
                    "REBORN_FIRST_LOGIN_ROOT": str(client.parent.parent),
                }
                print("Opening the local first-login dialog.", flush=True)
                stage = "run-native-client"
                try:
                    run_client(onboarding_env, "first-login.log")
                    stage = "read-popup-result-and-register"
                    profile = first_login["finish_first_login"](request_file, root, profiles, ls.request, ls.default_username)
                except Exception as error:
                    first_login["record_bootstrap_error"](diagnostics, stage, error, request_file.parent, client.parent.parent, Path.home())
                    raise RuntimeError("The first-login session failed. See first-login-diagnostics.log.") from None
                with diagnostics.open("a", encoding="utf-8") as diagnostic:
                    diagnostic.write("stage=registration-complete\\n" if profile else "stage=client-closed-without-registration\\n")
            if profile is None:
                print("First login cancelled; no profile created.", flush=True)
                return

'''
    # Clear the bootstrap flag from the normal game's environment, even if set
    # externally. It is present only in the first, unauthenticated process.
    binding = section(bind, gamestart).replace(
        '[sys.executable, str(paths.SERVER / "commservice.py"), "--standalone"]',
        '[sys.executable, "-X", "utf8", str(paths.SERVER / "commservice.py"), "--standalone"]')
    binding += '        game_env["GWENT_USERS_FILE"] = env["GWENT_USERS_FILE"]\n'
    script = source.replace(body, profile_setup + game_env +
        '        game_env.pop("REBORN_FIRST_LOGIN_FILE", None)\n\n' +
        '        def verify_services():\n' + textwrap.indent(verify, "    ") + "\n" +
        display_args + "\n" +
        '        def run_client(game_env, log_name):\n' + runner + "\n" +
        onboarding + binding + section(history, checks) +
        '        verify_services()\n' + old_banner + '        run_client(game_env, "game.log")\n', 1)

    original_start = '        start(name, [sys.executable, str(paths.SERVER / "deploy" / f"{name}.py")], env)'
    if script.count(original_start) != 1:
        raise ValueError("Pinned backend launch no longer matches the Windows patch.")
    return script.replace(original_start, '''        server = paths.SERVER / "deploy" / f"{name}.py"
        profile_module = os.environ.get("REBORN_PROFILE_MODULE")
        if name == "server" and profile_module:
            wrapper = Path(profile_module).with_name("FirstLoginSetup.py")
            start(name, [sys.executable, "-X", "utf8", str(wrapper), "--serve", str(server)], env)
        else:
            start(name, [sys.executable, str(server)], env)''')


def make_registration_atomic(server, database):
    """Use one SQLite INSERT for the existing /register account and collection."""
    start = '        if path == "/register":\n'
    end = '        if path == "/login":\n'
    i = server.index(start)
    j = server.index(end, i)
    original = server[i:j]
    route = original
    for old, new in (
        ('                if USE_SQLITE:\n                    _db.save_user(new_user)\n                else:',
         '                if not USE_SQLITE:'),
        ('                data = load_data(str(new_id))',
         '                data = _db.load_data() if USE_SQLITE else load_data(str(new_id))'),
        ('                    save_data(data, str(new_id))',
         '                    if not USE_SQLITE:\n                        save_data(data, str(new_id))'),
        ('                print(f"[REGISTER] New user:',
         '                if USE_SQLITE:\n                    _db.insert_new_user(new_user, data)\n'
         '                print(f"[REGISTER] New user:'),
    ):
        if route.count(old) != 1:
            raise ValueError("Pinned registration handler no longer matches the Windows patch.")
        route = route.replace(old, new)
    anchor = "# Per-user game data (replaces data_{user_id}.json)"
    i = database.index(anchor)
    i = database.rindex("# ---------------------------------------------------------------------------", 0, i)
    insert = """def insert_new_user(user, data):
    # A collision or interruption cannot overwrite another account or leave a
    # newly registered profile without its original full-collection payload.
    with _get_conn() as connection:
        connection.execute(
            "INSERT INTO users (id, username, avatar_image_id, created_date, data) VALUES (?, ?, ?, ?, ?)",
            (int(user["id"]), user["username"], user["avatar_image_id"], user["created_date"], json.dumps(data)),
        )


"""
    return server.replace(original, route, 1), database[:i] + insert + database[i:]


def serve(server):
    # Load the checked bundled modules in memory. Keeping their on-disk bytes
    # untouched also lets test.7 roll back its prepared runtime.
    database = server.with_name("db.py")
    source, db_code = make_registration_atomic(server.read_text(encoding="utf-8"),
                                              database.read_text(encoding="utf-8"))
    sys.path.insert(0, str(server.parent))
    db = ModuleType("db")
    db.__file__ = str(database)
    sys.modules[db.__name__] = db
    exec(compile(db_code, str(database), "exec"), vars(db))
    exec(compile(source, str(server), "exec"), {"__file__": str(server), "__name__": "__main__"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.serve:
        serve(args.path)
        return
    session = args.path / "scripts/windows_session.py"
    patched = transform(session.read_text(encoding="utf-8"))
    compile(patched, str(session), "exec")
    session.write_text(patched, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
