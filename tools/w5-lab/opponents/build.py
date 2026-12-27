"""Generate the shared catalog and compile against the same loader as the voice module."""
from pathlib import Path
import hashlib
import io
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1] / "w4-lab"
ROOT = LAB.parents[1]
ROLES = json.loads((HERE / "roles.json").read_bytes())


def catalog():
    decks = json.loads((LAB / "candidates.json").read_bytes())["decks"]
    strong, odd = (set(ROLES[k]) for k in ("strategist", "experimenter"))
    assert len(decks) == 78 and len(strong) == 14 and len(odd) == 19
    assert (strong | odd) <= decks.keys()
    factions = {d["faction"] for d in decks.values()}
    assert len(factions) == 5
    for group in (strong, odd):
        assert {decks[k]["faction"] for k in group} == factions
    q = lambda x: json.dumps(x, ensure_ascii=False)
    yield "namespace Reborn.Casual { internal static class Catalog {"
    yield "internal static Bot[] Bots() { return new Bot[] {"
    bots = ROLES["bots"]
    assert len(bots) == len({b[0] for b in bots}) == len({b[1].casefold() for b in bots}) == 26
    assert {b[0]:b[3] for b in bots if b[2]=="*"} == {"strategist":"Impossible","experimenter":"Hard"}
    assert [sum(b[2]!="*" and b[3]==t for b in bots) for t in ("Easy","Normal","Hard","Impossible")] == [4,8,8,4]
    for bot, name, faction, tier in bots:
        assert faction == "*" or faction in factions
        yield f"new Bot({q(bot)}, {q(name)}, {q(faction)}, {q(tier)}, 0),"
    yield "}; } internal static readonly Build[] All = new Build[] {"
    seen = set()
    for key, d in sorted(decks.items()):
        cards = sorted(i for i, n in d["cards"] for _ in range(n))
        signature = d["leader"], tuple(cards)
        assert 25 <= len(cards) <= 40 and signature not in seen
        seen.add(signature)
        yield ('new Build(%s, %s, %s, %d, new int[] {%s}, %s, %s),' %
               (q(key), q(d["name"]), q(d["faction"]), d["leader"], ",".join(map(str,cards)),
                q(key in strong), q(key in odd)))
    yield "}; } }"


def build(root):
    refs = HERE / "obj/refs"
    refs.mkdir(exist_ok=True, parents=True)
    (refs.parent / "Catalog.cs").write_text("\n".join(catalog()), encoding="utf8")
    components = json.loads((ROOT / "dependencies/registry.json").read_bytes())["components"]
    entry = next(e for e in components if e["id"] == "melonloader")
    data = urllib.request.urlopen(entry["target_url"], timeout=90).read()
    assert hashlib.sha256(data).hexdigest() == entry["sha256"]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for lib, digest in [
            ("MelonLoader.dll","33d1ed82da16eee25ed543002d4241bd4701d427dff082134df2bc62098a9511"),
            ("0Harmony.dll","1a21cc03424fc82c3dd1346905d16494536b9595ae4162228d99fb7c285c1031")]:
            raw = archive.read("MelonLoader/" + lib)
            assert hashlib.sha256(raw).hexdigest() == digest
            (refs / lib).write_bytes(raw)
    subprocess.run(["dotnet", "build", str(HERE / "Plugin.csproj"), "-c", "Release"], check=True)
    plugin = HERE / "bin/Release/net35/RebornOpponents.dll"
    shutil.copyfile(plugin, root / "tools" / plugin.name)
    win = root / "windows/Core/OpponentSession.cs"
    if win.exists():
        text = win.read_text("utf8")
        assert text.count("__OPPONENT_HASH__") == 1
        win.write_text(text.replace("__OPPONENT_HASH__",hashlib.sha256(plugin.read_bytes()).hexdigest()),encoding="utf8")
    print("Compiled Casual module", hashlib.sha256(plugin.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]))
