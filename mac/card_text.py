"""Temporary, local RU card text overlay matching the Windows card groups."""
import contextlib
import csv
import hashlib
import io
import shutil
import zipfile

DEFINITIONS = "client/Gwent_Data/StreamingAssets/data_definitions"
ORIGINAL_SHA256 = "52a7a46a7bb076a420008be9b2b95647d59e40239059c56e4549654f13f83e1e"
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


def recover(root):
    backup = root / ".definitions.original"
    if backup.exists():
        if hashlib.sha256(backup.read_bytes()).hexdigest() != ORIGINAL_SHA256:
            raise ValueError("RU recovery copy failed SHA-256 verification")
        backup.replace(root / DEFINITIONS)
    (root / ".definitions.pending").unlink(missing_ok=True)
    (root / ".definitions.stage").unlink(missing_ok=True)


@contextlib.contextmanager
def localized(root):
    original = root / DEFINITIONS
    if hashlib.sha256(original.read_bytes()).hexdigest() != ORIGINAL_SHA256:
        raise ValueError("RU overlay requires the original definitions SHA-256")
    stage = root / ".definitions.stage"
    pending = root / ".definitions.pending"
    try:
        build(original, stage)
        shutil.copyfile(original, pending)
        pending.replace(root / ".definitions.original")
        stage.replace(original)
        yield
    finally:
        recover(root)
