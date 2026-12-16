#!/bin/bash
# Reuse the published Windows patcher at its exact revision. Preserve the
# full card-definition guard, because macOS provides a localized manifest.
set -euo pipefail
windows_sha=c9ed0935bf0a66df76df994ba8e62dcc13934202
output="$1"
work="${REBORN_ADAPTER_WORK:-$(mktemp -d)}"
if [[ -z "${REBORN_ADAPTER_WORK:-}" ]]; then trap 'rm -rf "$work"' EXIT; else mkdir "$work"; fi
mkdir -p "$output"
git fetch --depth=1 "https://github.com/Chartedkey/GWENT-Reborn.git" "$windows_sha"
git archive "$windows_sha" windows/tools/PatchAI windows/tools/TestCasual windows/Core/SearchSpeed.cs tools/profile_contract.py tools/profile_sync.py tools/lan-core tools/lan-b0 tools/test_diagnostic_export.py tools/diagnostic_export.py | tar -xf - -C "$work"
cp "$work/tools/"{profile_sync,profile_contract}.py "$output/"
mkdir -p "$work/dist"
if [[ -n "${2:-}" ]]; then
  # test.23 already contains the shared UI. Never patch it twice.
  cp "$2/GwentAI.dll" "$work/dist/"
  printf '%s  %s\n' ccd32f792d0f22fa4c5a2c98a404c2e44f73bf78e79e5e2457fe4b9210d7a011 "$work/dist/GwentAI.dll" | shasum -a 256 -c
else
curl -fsSL --proto '=https' --proto-redir '=https' https://api.nuget.org/v3-flatcontainer/mono.cecil/0.11.6/mono.cecil.0.11.6.nupkg -o "$work/cecil.zip"
printf '%s  %s\n' d2a23832aaa948ba9a01acc42b5726e34c5f995958f1b30d45c0e7c70b3a72d5 "$work/cecil.zip" | shasum -a 256 -c
unzip -q "$work/cecil.zip" lib/netstandard2.0/Mono.Cecil.dll -d "$work"
python3 -B - "$work/windows/tools/PatchAI/Program.cs" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
text = path.read_text()
anchor = "Array.Clear(bytes, offset, length);"
assert text.count(anchor) == 1
path.write_text(text.replace(anchor, "// macOS retains the exact card-definition digest guard."))
PY
curl -fsSL --proto '=https' --proto-redir '=https' https://github.com/brittain9/gwent-ai/releases/download/v0.5.0/gwent-ai-v0.5.0.zip -o "$work/ai.zip"
printf '%s  %s\n' d4b061f6bd949a314d3d9e87ed7e6854eb4bba6f11d14761f7cb48a43629eb11 "$work/ai.zip" | shasum -a 256 -c
mkdir -p "$work/dist/host" "$work/dist/host-core"
unzip -p "$work/ai.zip" gwent-ai/dist/GwentAI.dll > "$work/dist/GwentAI.dll"
for name in host host-core; do cp "$work/dist/GwentAI.dll" "$work/dist/$name/"; done
dotnet run --project "$work/windows/tools/PatchAI/PatchAI.csproj" -c Release \
  "-p:CecilPath=$work/lib/netstandard2.0/Mono.Cecil.dll" -- "$work/dist" \
  054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26
cmp "$work/dist/GwentAI.dll" "$work/dist/host/GwentAI.dll"
cmp "$work/dist/GwentAI.dll" "$work/dist/host-core/GwentAI.dll"
fi
dotnet run --project "$work/windows/tools/TestCasual/TestCasual.csproj" -c Release -- "$work/dist/GwentAI.dll"
cp "$work/dist/GwentAI.dll" "$output/"

cp "$work/tools/lan-core/client/RebornLan.dll" "$work/tools/lan-core/client/RebornLan.sha256" "$output/"
if [[ -n "${2:-}" ]]; then
  cp "$work/tools/lan-core/"{launcher_service,linked,core,wire}.py "$output/lan/"
  cmp "$work/tools/diagnostic_export.py" "$(dirname "$0")/../tools/diagnostic_export.py"
  exit 0
fi
mkdir -p "$output/lan"
for file in backend bridge core gateway launcher_service linked legacy pairing wire; do
  cp "$work/tools/lan-core/$file.py" "$output/lan/"
done
wheel=websockets-15.0.1-cp312-cp312-macosx_11_0_arm64.whl
curl -fsSL --proto '=https' --proto-redir '=https'   "https://github.com/Chartedkey/GWENT-Reborn/releases/download/deps-macos-v1/$wheel" -o "$work/$wheel"
script_dir="$(cd "$(dirname "$0")" && pwd -P)"
python3 -B - "$work/$wheel" "$script_dir/../dependencies/registry.json" "$output/lan" <<'PY_WHEEL'
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import json
import sys
wheel, registry, output = map(Path, sys.argv[1:])
digest = next(item["sha256"] for item in json.loads(registry.read_bytes())["components"] if item["id"] == "websockets-mac")
if sha256(wheel.read_bytes()).hexdigest() != digest:
    raise ValueError("LAN WebSocket dependency failed SHA-256 verification")
with ZipFile(wheel) as archive:
    archive.extractall(output)
PY_WHEEL
