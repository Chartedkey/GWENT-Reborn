"""Privately validate and import exact-name MP3s for a small Unity PCM/MP3 probe."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HISTORICAL_SAMPLES = ("112101", "131101", "142103", "162101", "200159", "200162", "200165", "200169")


def import_samples(registry, incoming, destination, ffmpeg):
    with registry.open(encoding="utf-8-sig", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["game_definition_id"] in HISTORICAL_SAMPLES]
    if {r["game_definition_id"] for r in rows} != set(HISTORICAL_SAMPLES):
        raise ValueError("Missing pilot cards from the client registry")
    if destination.exists():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as stage:
        staging = Path(stage)/"verified"
        staging.mkdir()
        results = []
        for card in rows:
            keys = card.get("voice_keys") or card.get("expected_voice_keys", "")
            for key in filter(None,keys.split("|")):
                if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.]{0,119}",key):
                    raise ValueError("Invalid voice key in registry")
                source = incoming/(key+".mp3")
                row = [card["game_definition_id"],key,"missing",""]
                if source.is_file() and not source.is_symlink() and 0 < source.stat().st_size <= 1024*1024:
                    local = staging/source.name
                    shutil.copyfile(source,local)
                    result = subprocess.run(
                        [ffmpeg,"-nostdin","-v","error","-xerror","-f","mp3","-i",str(local),
                         "-map","0:a:0","-f","null","-"], capture_output=True, timeout=15, check=False)
                    if result.returncode == 0:
                        row[2:] = ["decoded",sha256(local.read_bytes()).hexdigest()]
                    else:
                        row[2] = "invalid"
                        local.unlink()
                results.append(row)
        with (staging/"FILES.csv").open("w",encoding="utf-8",newline="") as stream:
            out = csv.writer(stream)
            out.writerow(["template_id","voice_key","status","sha256"])
            out.writerows(results)
        staging.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry",type=Path)
    parser.add_argument("incoming",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--ffmpeg",default="ffmpeg")
    options = parser.parse_args()
    import_samples(options.registry,options.incoming,options.destination,options.ffmpeg)
