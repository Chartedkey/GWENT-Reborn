"""Recover the local server's derived data and register profiles atomically."""
from pathlib import Path
import runpy
import sys
import tempfile

import hashlib
import os
import stat
from zipfile import ZipFile

MECHANICS = {
    "Templates.xml": "33c487dc6069c531adef05c8e43144186cd447884dffb6aec1ec667e84be6e68",
    "Abilities.xml": "963f3954f5e12d0785ed69fd5d8cb755aef7d9cc2c4c761d3d83a3dc3136788e",
    "Categories.xml": "f6e9240b592f203a094c69eaf558877ebff856c54f7b1f70caa81a8a82839794",
    "Personalities.xml": "b48f650184f60f364dec99aa25186e6beb7f698c5915f5a919d8b94610b10991",
    "Summations.xml": "a39e54f4fb092698cefc43e9df2ba1524c307d3471e09f30a990997423aaf036",
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def physical(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Redirected profile definition path: {path.name}")


def recover_definitions(source, deploy, data):
    # The Windows launcher already verified the prepared receipt under its session lock.
    # Check the mechanical entries too, including for localized archives.
    with ZipFile(source) as archive:
        for name, expected in MECHANICS.items():
            entries = [item for item in archive.infolist() if item.filename == name]
            if len(entries) != 1 or entries[0].file_size > 10 * 1024**2:
                raise ValueError(f"Missing or invalid gameplay definition: {name}")
            with archive.open(entries[0]) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Gameplay definition failed SHA-256 verification: {name}")

    directory = data / "Data_definitions"
    templates = directory / "Templates.xml"
    for path in (data.parent, data, directory, templates):
        physical(path)
    if templates.is_file() and digest(templates) == MECHANICS[templates.name]:
        return

    extract = runpy.run_path(str(deploy / "extract_data_definitions.py"))["extract"]
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".definitions-", dir=data) as temp:
        stage = Path(temp)
        extract(source, stage)
        if digest(stage / templates.name) != MECHANICS[templates.name]:
            raise ValueError("Recovered Templates.xml failed SHA-256 verification.")
        # Publish Templates.xml last so an interrupted copy can be retried.
        files = sorted((item for item in stage.rglob("*") if item.is_file()),
                       key=lambda item: item.name == templates.name)
        for item in files:
            target = directory / item.relative_to(stage)
            physical(target.parent)
            physical(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            item.replace(target)
    print("Restored server card definitions from the verified prepared client.", flush=True)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected registration server source around {old!r}")
    return text.replace(old, new, 1)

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


def run_backend(server, client_definitions):
    recover_definitions(client_definitions, server.parent, Path(os.environ["GWENT_DATA_DIR"]))
    sys.path.insert(0, str(server.parent))
    code = compile(registration_source(server.read_text(encoding="utf-8")), str(server), "exec")
    exec(code, {"__name__": "__main__", "__file__": str(server)})


if __name__ == "__main__":
    run_backend(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]))
