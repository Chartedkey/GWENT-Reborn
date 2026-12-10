#!/bin/bash
# Reuse the published Windows patcher at its exact revision. Preserve the
# full card-definition guard, because macOS provides a localized manifest.
set -euo pipefail
windows_sha=65fe789502a3c2ee1ce92f8f5e190f027debeccd
output="$1"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$output"
git fetch --depth=1 origin "$windows_sha"
git archive "$windows_sha" windows/tools/PatchAI windows/tools/TestCasual windows/Core/SearchSpeed.cs | tar -xf - -C "$work"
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
curl -fsSL --proto '=https' --proto-redir '=https' https://api.nuget.org/v3-flatcontainer/mono.cecil/0.11.6/mono.cecil.0.11.6.nupkg -o "$work/cecil.zip"
printf '%s  %s\n' d2a23832aaa948ba9a01acc42b5726e34c5f995958f1b30d45c0e7c70b3a72d5 "$work/cecil.zip" | shasum -a 256 -c
unzip -q "$work/cecil.zip" lib/netstandard2.0/Mono.Cecil.dll -d "$work"
mkdir -p "$work/dist/host" "$work/dist/host-core"
unzip -p "$work/ai.zip" gwent-ai/dist/GwentAI.dll > "$work/dist/GwentAI.dll"
for name in host host-core; do cp "$work/dist/GwentAI.dll" "$work/dist/$name/"; done
dotnet run --project "$work/windows/tools/PatchAI/PatchAI.csproj" -c Release \
  "-p:CecilPath=$work/lib/netstandard2.0/Mono.Cecil.dll" -- "$work/dist" \
  054c8bfd66f2cfae2be486c8add319226aa485e3c93332474e114fe070594a26
cmp "$work/dist/GwentAI.dll" "$work/dist/host/GwentAI.dll"
cmp "$work/dist/GwentAI.dll" "$work/dist/host-core/GwentAI.dll"
dotnet run --project "$work/windows/tools/TestCasual/TestCasual.csproj" -c Release -- "$work/dist/GwentAI.dll"
cp "$work/dist/GwentAI.dll" "$output/"
