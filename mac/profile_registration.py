"""Recover the local server's derived data and register profiles atomically."""
from pathlib import Path
import runpy
import sys
import tempfile

import card_text
from overlay import replace_once


def recover_definitions(source, deploy, directory):
    # The caller already checked the prepared client's receipt under the storage lock.
    # Never accept a cache in place of the pinned mechanical data.
    card_text.verify_mechanics(source)
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("Invalid local server definitions directory.")
    templates = directory / "Templates.xml"
    if (not templates.is_symlink() and templates.is_file()
            and card_text.digest(templates) == card_text.MECHANICS[templates.name]):
        return

    extract = runpy.run_path(str(deploy / "extract_data_definitions.py"))["extract"]
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".definitions-", dir=directory.parent) as temp:
        stage = Path(temp)
        extract(source, stage)
        if card_text.digest(stage / templates.name) != card_text.MECHANICS[templates.name]:
            raise ValueError("Recovered Templates.xml failed SHA-256 verification.")
        # Publish Templates.xml last as the ready marker. Keep compatibility
        # with previous launchers and never touch profiles or the SQLite files.
        for item in sorted(stage.rglob("*"), key=lambda path: path.name == templates.name):
            if item.is_dir():
                continue
            target = directory / item.relative_to(stage)
            if target.parent.resolve() != target.parent:
                raise ValueError("Invalid link in the local server definitions cache.")
            target.parent.mkdir(parents=True, exist_ok=True)
            item.replace(target)


def registration_source(source):
    start = source.index('        if path == "/register":')
    end = source.index('        # ---- Username change ----', start)
    registration = source[start:end]
    save_index = registration.index("                if USE_SQLITE:\n                    _db.save_user(new_user)")
    collection_index = registration.index("                # Full collection option:", save_index)
    registration = (registration[:save_index] + "                data = _db.load_data()\n"
                    + registration[collection_index:])
    registration = replace_once(registration, "                    save_data(data, str(new_id))\n", "")
    registration = replace_once(registration, '                print(f"[REGISTER] New user:',
        '''                with _db._get_conn() as connection:
                    connection.execute(
                        "INSERT INTO users (id, username, avatar_image_id, created_date, data) VALUES (?, ?, ?, ?, ?)",
                        (new_id, username, new_user["avatar_image_id"], new_user["created_date"], json.dumps(data)),
                    )
                print(f"[REGISTER] New user:''')
    source = source[:start] + registration + source[end:]
    source = replace_once(source, "def generate_keg_cards():", '''def get_fallback_card_pool():
    raise ValueError("Unable to load the verified local card templates.")

def generate_keg_cards():''')
    return replace_once(source, "server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)", '''
if not USE_SQLITE:
    raise RuntimeError("Local profile registration requires SQLite.")
pool = load_card_pool()
if not all(pool.values()):
    raise ValueError("The verified local card pool is incomplete.")
server = ThreadedHTTPServer((BIND_HOST, 8443), GwentHandler)'''.lstrip("\n"))


def run_backend(server):
    sys.path.insert(0, str(server.parent))
    code = compile(registration_source(server.read_text(encoding="utf-8")), str(server), "exec")
    exec(code, {"__name__": "__main__", "__file__": str(server)})


if __name__ == "__main__":
    run_backend(Path(sys.argv[1]).resolve(strict=True))
