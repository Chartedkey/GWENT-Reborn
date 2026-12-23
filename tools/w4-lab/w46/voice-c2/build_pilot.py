"""Compile the pilot against local original client and pinned MelonLoader assemblies."""
import argparse
from hashlib import file_digest
from pathlib import Path
import subprocess
import runpy
import tempfile
import re

HERE = Path(__file__).resolve().parent
CLIENT = {
    "Assembly-CSharp.dll": "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f",
    "mscorlib.dll": "113a1b22308b3ccf51e036dcde43a6bc652f2163fcf23d67cfadf6bcce9e238b",
}

LOADER = {
    "0Harmony.dll": "1a21cc03424fc82c3dd1346905d16494536b9595ae4162228d99fb7c285c1031",
    "MelonLoader.dll": "33d1ed82da16eee25ed543002d4241bd4701d427dff082134df2bc62098a9511",
}


def generate_table(path):
    # Compile the exact allowlist used by the private ZIP importer into the plugin.
    pilot = runpy.run_path(str(HERE.parents[2] / 'voice_pilot.py'))
    rows = pilot['C3_LINES']
    if (len(rows) != 60 or len(pilot['C3_AUDIO']) != len(rows)
            or sum(size for size, _ in rows.values()) > 40 * 1024**2
            or {k+'.ru.wav': p for (i,k), p in rows.items() if i == 200168} != pilot['C2_AUDIO']):
        raise ValueError('Unexpected leader catalog')
    combined = pilot['C4_LINES']
    if (len(combined) != 324 or len(pilot['C4_AUDIO']) != 320 or
            any(combined.get(k) != pin for k, pin in rows.items())):
        raise ValueError('Unexpected starter deck catalog')
    full = pilot['C5_LINES']
    if (len(full) != 998 or len(pilot['C5_AUDIO']) != 882 or
            len({card for card, _ in full}) != 303 or not combined.items() <= full.items() or
            list(full.items())[:len(combined)] != list(combined.items())):
        raise ValueError('Unexpected collection catalog or changed legacy prefix')
    base, full = full, pilot['C6_LINES']
    ambush = sorted({card for card, _ in pilot['AMBUSH_LINES']})
    if (len(full) != 1013 or len(pilot['C6_AUDIO']) != 894 or
            len({card for card, _ in full}) != 308 or len(ambush) != 5 or
            set(pilot['C5_AUDIO']) & set(pilot['AMBUSH_AUDIO']) or
            list(full.items())[:len(base)] != list(base.items())):
        raise ValueError('Unexpected ambush catalog')
    entries = []
    for (card, key), (size, pin) in full.items():
        if (type(card) is not int or not re.fullmatch('[a-zA-Z0-9_.]+', key)
                or not re.fullmatch('[a-f0-9]{64}', pin) or not 44 < size <= 1408 * 1024
                or pilot['C6_AUDIO'][key + '.ru.wav'] != (size, pin)):
            raise ValueError('Invalid pilot record')
        entries.append(f'new Line({card}, "{key}", "{pin}", {size})')
    leader_ids = sorted({card for card, _ in rows})
    if {k: v for k, v in combined.items() if k[0] in leader_ids} != rows:
        raise ValueError('Leader mapping mismatch')
    path.write_text('namespace RebornVoice { internal static partial class PilotPolicy {'
                    ' internal static bool IsAmbush(int card) { return '
                    + ' || '.join(f'card == {card}' for card in ambush) + '; }'
                    ' internal static readonly Line[] Collection = {' + ','.join(entries) + '};'
                    ' internal static readonly Line[] Starters = StarterLines();'
                    f' private static Line[] StarterLines() {{ var lines = new Line[{len(combined)}];'
                    ' System.Array.Copy(Collection, lines, lines.Length); return lines; }'
                    ' internal static readonly Line[] Leaders = System.Array.FindAll(Starters, line => '
                    + ' || '.join(f'line.Card == {card}' for card in leader_ids) + '); }}', encoding='ascii')


def build(dotnet, csc, managed, loader, output):
    for folder, pins in ((managed, CLIENT), (loader, LOADER)):
        for filename, expected in pins.items():
            with (folder / filename).open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Unexpected original client or MelonLoader file: {filename}")
    if output.name != "RebornVoice.C2.dll" or output.exists():
        raise ValueError("Choose a new private output path named RebornVoice.C2.dll")
    cli = [str(dotnet), str(csc), "-nologo", "-noconfig", "-nostdlib+", "-langversion:7.3",
           "-target:library", "-deterministic+", "-optimize+", "-out:" + str(output)]
    cli += ["-r:" + str(path) for path in sorted(managed.glob("*.dll"))]
    cli += ["-r:" + str(loader / file) for file in LOADER]
    cli += [str(path) for path in (HERE / "RebornVoice.cs", HERE / "PilotPolicy.cs", HERE / "LocalPack.cs", HERE / "WavePlayer.cs", HERE / "ClipCache.cs")]
    with tempfile.TemporaryDirectory() as work:
        source = Path(work) / 'Leaders.cs'
        generate_table(source)
        if subprocess.run(cli + ['-pathmap:' + work + '=/generated', str(source)]).returncode:
            raise SystemExit("Failed to compile RebornVoice.C2.dll")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dotnet", "csc", "managed", "loader", "new_private_dll"):
        parser.add_argument(name, type=Path)
    build(*(path.resolve() for path in vars(parser.parse_args()).values()))
