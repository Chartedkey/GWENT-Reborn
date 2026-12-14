#!/bin/bash
set -euo pipefail

src="$(cd "$(dirname "$0")/../../.." && pwd -P)"
out="$(mkdir -p "$1" && cd "$1" && pwd -P)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
kit="$work/Reborn Server"
mkdir -p "$kit/tools/reborn-server" "$work/runtime"

python3 -B - "$src/dependencies/registry.json" "$kit/RUNTIME-SOURCE.txt" <<'PY' > "$work/runtime-pin"
from pathlib import Path
import json
import sys
entry, = (r for r in json.loads(Path(sys.argv[1]).read_text())["components"] if r["id"] == "cpython-managed-mac")
Path(sys.argv[2]).write_text("\n".join(f"{key}: {entry[key]}" for key in
    ("name", "version", "file", "source_url", "target_url", "size_bytes", "sha256", "license")) + "\n")
for key in ("target_url", "size_bytes", "sha256"):
    print(entry[key])
PY
{
  read -r url
  read -r size
  read -r digest
} < "$work/runtime-pin"
archive="$work/python.tar.gz"
curl -fsSL --retry 3 --proto '=https' --proto-redir '=https' "$url" -o "$archive"
test "$(wc -c < "$archive" | tr -d '[:space:]')" = "$size"
printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c
tar -xzf "$archive" -C "$work/runtime"
if [[ "$(uname -s)" == Darwin ]]; then
  test "$(/usr/bin/lipo -archs "$work/runtime/python/bin/python3.12")" = arm64
  /usr/bin/ditto "$work/runtime/python" "$kit/python"
  "$kit/python/bin/python3" -I -B -c 'import platform, sqlite3; assert platform.machine() == "arm64"; print(platform.python_version(), sqlite3.sqlite_version)'
else
  file -b "$work/runtime/python/bin/python3.12" | grep -Eq '^Mach-O 64-bit arm64 executable'
  cp -a "$work/runtime/python" "$kit/python"
fi

for file in server.py store.py backups.py; do
  cp "$src/tools/reborn-server/$file" "$kit/tools/reborn-server/"
done
cp "$src/tools/dependency_archive.py" "$src/tools/storage_maintenance.py" "$kit/tools/"
cp "$src/tools/reborn-server/deployment/"{manage.py,*.command} "$kit/"
chmod 755 "$kit/"*.command
cp "$src/docs/architecture/m4-server-deployment.md" "$kit/README.md"
chmod 755 "$kit"
if [[ "$(uname -s)" == Darwin ]]; then
  /usr/bin/ditto -c -k --norsrc --keepParent "$kit" "$out/Reborn-Server-macOS-ARM64.zip"
else
  (cd "$work"; zip -q -r -y "$out/Reborn-Server-macOS-ARM64.zip" "Reborn Server")
fi
cd "$out"
shasum -a 256 Reborn-Server-macOS-ARM64.zip > SHA256SUMS
