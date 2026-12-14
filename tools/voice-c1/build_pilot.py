"""Compile the pilot against local original client and pinned MelonLoader assemblies."""
import argparse
from hashlib import file_digest
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
FORMAT = HERE.parent.parent / "docs/localization/NativeVoiceFormat.cs"
CLIENT = {
    "Assembly-CSharp.dll": "0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f",
    "mscorlib.dll": "113a1b22308b3ccf51e036dcde43a6bc652f2163fcf23d67cfadf6bcce9e238b",
}

LOADER = {
    "0Harmony.dll": "1a21cc03424fc82c3dd1346905d16494536b9595ae4162228d99fb7c285c1031",
    "MelonLoader.dll": "33d1ed82da16eee25ed543002d4241bd4701d427dff082134df2bc62098a9511",
}


def build(dotnet, csc, managed, loader, output):
    for folder, pins in ((managed, CLIENT), (loader, LOADER)):
        for filename, expected in pins.items():
            with (folder / filename).open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError(f"Unexpected original client or MelonLoader file: {filename}")
    if output.name != "RebornVoice.dll" or output.exists():
        raise ValueError("Choose a new private output path named RebornVoice.dll")
    cli = [str(dotnet), str(csc), "-nologo", "-noconfig", "-nostdlib+", "-langversion:7.3",
           "-target:library", "-deterministic+", "-optimize+", "-out:" + str(output)]
    cli += ["-r:" + str(path) for path in sorted(managed.glob("*.dll"))]
    cli += ["-r:" + str(loader / file) for file in LOADER]
    cli += [str(path) for path in (HERE / "RebornVoice.cs", HERE / "PilotPolicy.cs", FORMAT)]
    if subprocess.run(cli).returncode:
        raise SystemExit("Failed to compile RebornVoice.dll")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dotnet", "csc", "managed", "loader", "new_private_dll"):
        parser.add_argument(name, type=Path)
    build(*(path.resolve() for path in vars(parser.parse_args()).values()))
