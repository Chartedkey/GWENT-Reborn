"""Temporary, local RU card text overlay matching the Windows card groups."""
import contextlib
import csv
import hashlib
import io
import json
import shutil
import zipfile

DEFINITIONS = "client/Gwent_Data/StreamingAssets/data_definitions"
ORIGINAL_SHA256 = "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e"
MANIFEST = "client/UserData/GwentAI/cards/manifest.json"
MECHANICS = {
    "Templates.xml": "33c487dc6069c531adef05c8e43144186cd447884dffb6aec1ec667e84be6e68",
    "Abilities.xml": "963f3954f5e12d0785ed69fd5d8cb755aef7d9cc2c4c761d3d83a3dc3136788e",
    "Categories.xml": "f6e9240b592f203a094c69eaf558877ebff856c54f7b1f70caa81a8a82839794",
    "Personalities.xml": "b48f650184f60f364dec99aa25186e6beb7f698c5915f5a919d8b94610b10991",
    "Summations.xml": "a39e54f4fb092698cefc43e9df2ba1524c307d3471e09f30a990997423aaf036",
}
EN = "Localization/en_us.csv"
RU = "Localization/ru_ru.csv"


def read_rows(archive, name, locale):
    with archive.open(name) as stream:
        reader = csv.reader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""),
                            delimiter=";", strict=True)
        if next(reader) != ["source file", "Key", locale]:
            raise ValueError(f"Unexpected locale header: {name}")
        rows = {}
        for fields in reader:
            if not fields:
                continue
            group, key, value = fields
            if (group, key) in rows:
                raise ValueError(f"Duplicate locale key: {group}/{key}")
            rows[group, key] = value
        return rows


def build(original, target):
    with zipfile.ZipFile(original) as source, zipfile.ZipFile(target, "x") as output:
        english, russian = read_rows(source, EN, "en_us"), read_rows(source, RU, "ru_ru")
        if english.keys() != russian.keys():
            raise ValueError("English and Russian localization key sets differ")
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerow(("source file", "Key", "en_us"))
        for (group, key), text in english.items():
            translation = russian[group, key]
            if translation.strip() and (group in ("tooltips", "categories", "keyword")
                                        or group == "cards" and key.endswith("_name")):
                text = translation
            writer.writerow((group, key, text))
        for entry in source.infolist():
            output.writestr(entry, buffer.getvalue().encode() if entry.filename == EN else source.read(entry))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_mechanics(path):
    with zipfile.ZipFile(path) as archive:
        for name, expected in MECHANICS.items():
            entries = [item for item in archive.infolist() if item.filename == name]
            if len(entries) != 1 or entries[0].file_size > 10 * 1024**2:
                raise ValueError(f"Недоступно игровое определение. {name}")
            with archive.open(entries[0]) as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Игровое определение несовместимо с Gwent AI. {name}")


def original_digest(transactions):
    # Existing 0.1.0 backups predate the sidecar and used the locked ZIP.
    sidecar = transactions / ".definitions.original.sha256"
    return sidecar.read_text(encoding="ascii").strip() if sidecar.exists() else ORIGINAL_SHA256


def recover(root, transactions=None):
    transactions = transactions or root
    backup = transactions / ".definitions.original"
    ai_backup = transactions / ".definitions.ai-original"
    if backup.exists():
        if backup.is_symlink() or digest(backup) != original_digest(transactions):
            raise ValueError("Резервная карточная база не прошла проверку SHA-256.")
        verify_mechanics(backup)
    if ai_backup.exists():
        manifest = json.loads(ai_backup.read_text(encoding="utf-8"))
        if ai_backup.is_symlink() or manifest.get("definitions_sha256") != original_digest(transactions):
            raise ValueError("Резервный манифест Gwent AI несовместим с исходной карточной базой.")
        ai_backup.replace(root / MANIFEST)
    if backup.exists():
        backup.replace(root / DEFINITIONS)
    for name in (".definitions.pending", ".definitions.stage", ".definitions.original.sha256",
                 ".definitions.original.sha256.tmp", ".definitions.ai-stage", ".definitions.ai-pending"):
        (transactions / name).unlink(missing_ok=True)


@contextlib.contextmanager
def localized(root, transactions=None):
    transactions = transactions or root
    original = root / DEFINITIONS
    ai_manifest = root / MANIFEST
    verify_mechanics(original)
    original_hash = digest(original)
    manifest = json.loads(ai_manifest.read_text(encoding="utf-8"))
    if manifest.get("definitions_sha256") != original_hash:
        raise ValueError("Исходная карточная база не совпадает с манифестом Gwent AI.")
    stage = transactions / ".definitions.stage"
    pending = transactions / ".definitions.pending"
    ai_stage = transactions / ".definitions.ai-stage"
    ai_pending = transactions / ".definitions.ai-pending"
    try:
        build(original, stage)
        verify_mechanics(stage)
        shutil.copyfile(original, pending)
        shutil.copyfile(ai_manifest, ai_pending)
        if digest(pending) != original_hash:
            raise ValueError("Карточная база изменилась во время подготовки русского текста.")
        ai_stage.write_text(json.dumps({**manifest, "definitions_sha256": digest(stage)}) + "\n",
                            encoding="utf-8")
        sidecar = transactions / ".definitions.original.sha256.tmp"
        sidecar.write_text(original_hash + "\n", encoding="ascii")
        sidecar.replace(transactions / ".definitions.original.sha256")
        pending.replace(transactions / ".definitions.original")
        ai_pending.replace(transactions / ".definitions.ai-original")
        stage.replace(original)
        # Both Unity and the worker resolve the same default card-data path.
        # Only the session's full-archive hash changes; the AI checks it as usual.
        ai_stage.replace(ai_manifest)
        yield
    finally:
        recover(root, transactions)
