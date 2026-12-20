#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd -P)"
native_support="$1"
python_root="$2"
output="$(mkdir -p "$3" && cd "$3" && pwd -P)"
version="$4"
session_assets="$5"
[[ "$version" =~ ^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})(-test\.[1-9][0-9]{0,8})?$ ]]
base_version="${version%%-test.*}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
app="$work/GWENT Reborn.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources/mac/app"
cp "$root/mac/app/"{Reborn.icns,Tavern.png} "$resources/"
cp "$root/tools/tavern-ui/"*.png "$resources/"
cp "$root/tools/"tavern.{py,json} "$root/tools/tavern-notices.txt" "$resources/mac/"
for file in portable.py dependency-registry.json prototype.py overlay.py profile_registration.py reborn_mac_probe.py restoration-tls.delta.json support.py card_text.py graphics.py launch_options.py THIRD-PARTY-NOTICES.md; do
  cp "$root/mac/$file" "$resources/mac/"
done
cp "$root/mac/app/updates.py" "$root/mac/app/portable_updates.py" "$root/mac/app/migration.py" "$resources/mac/app/"
cp "$root/tools/dependency_archive.py" "$root/tools/storage_maintenance.py" "$root/tools/unified_profiles.py" "$root/tools/diagnostic_export.py" "$root/tools/voice_pilot.py" "$resources/mac/"
cp "$root/dependencies/registry.json" "$resources/mac/preservation-registry.json"
python3 -B - "$root/tools/local_profiles.py" "$resources/mac/local_profiles.py" <<'PY_PROFILES'
from pathlib import Path
import sys
source, target = map(Path, sys.argv[1:])
text = source.read_text()
for old, new in (('runtime / "server-data"', 'runtime / "ServerData"'),
                 (' / "profiles" / str(uid)', ' / "ByProfile" / str(uid)')):
    if old not in text:
        raise ValueError(f"Unexpected profile path: {old}")
    text = text.replace(old, new)
target.write_text(text)
PY_PROFILES
mkdir -p "$resources/mac/session-assets"
cp "$session_assets/GwentAI.dll" "$session_assets/RebornWindow.exe" "$session_assets/RebornVoice.dll" "$resources/mac/session-assets/"
if [[ -f "$session_assets/RebornLan.dll" ]]; then
  (
    cd "$session_assets"
    printf '%s  RebornLan.dll\n' "$(cat RebornLan.sha256)" | shasum -a 256 -c
  )
  cp "$session_assets/RebornLan.dll" "$resources/mac/session-assets/"
  cp "$session_assets/"{profile_sync,profile_contract}.py "$resources/mac/"
  /usr/bin/ditto "$session_assets/lan" "$resources/mac/lan"
fi
python3 -B - "$resources/mac/session-assets" <<'PYTHON'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
manifest = {
    "ai_sha256": hashlib.sha256((root / "GwentAI.dll").read_bytes()).hexdigest(),
    "window_sha256": hashlib.sha256((root / "RebornWindow.exe").read_bytes()).hexdigest(),
    "voice_sha256": hashlib.sha256((root / "RebornVoice.dll").read_bytes()).hexdigest(),
}
lan = root / "RebornLan.dll"
if lan.is_file():
    manifest["lan_sha256"] = hashlib.sha256(lan.read_bytes()).hexdigest()
(root / "manifest.json").write_text(json.dumps(manifest))
PYTHON
/usr/bin/ditto "$python_root" "$resources/python"
# Remove cached bytecode generated at its original path before signing.
find "$resources/python" -type d -name __pycache__ -prune -exec rm -rf {} +
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>GWENT Reborn</string>
<key>CFBundleIdentifier</key><string>com.chartedkey.gwent-reborn</string>
<key>CFBundleIconFile</key><string>Reborn.icns</string>
<key>CFBundleName</key><string>GWENT Reborn</string>
<key>CFBundleShortVersionString</key><string>$base_version</string>
<key>CFBundleVersion</key><string>$base_version</string>
<key>RebornReleaseTag</key><string>mac-v$version</string>
<key>RebornStorageLayout</key><integer>1</integer>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSLocalNetworkUsageDescription</key><string>Подключение к другу для матча GWENT в локальной сети.</string>
</dict></plist>
PLIST
# LaunchServices can present the system Rosetta prompt when opening this
# empty Intel app. The launcher never installs Rosetta itself.
rosetta="$app/Contents/Helpers/Rosetta Check.app/Contents"
mkdir -p "$rosetta/MacOS"
printf 'int main(void) { return 0; }\n' | xcrun clang -x c - -arch x86_64 -mmacosx-version-min=15.0 -o "$rosetta/MacOS/Rosetta Check"
cat > "$rosetta/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>Rosetta Check</string>
<key>CFBundleIdentifier</key><string>com.chartedkey.gwent-reborn.rosetta-check</string>
<key>CFBundleName</key><string>Rosetta Check</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
test "$(/usr/bin/lipo -archs "$rosetta/MacOS/Rosetta Check")" = x86_64
xcrun swiftc -swift-version 5 -target arm64-apple-macos15.0 -O "$root/mac/app/main.swift" "$root/mac/app/Tavern.swift" "$root/mac/app/DeckGallery.swift" -o "$app/Contents/MacOS/GWENT Reborn"
[[ "$(/usr/bin/lipo -archs "$app/Contents/MacOS/GWENT Reborn")" == arm64 ]]
[[ "$(/usr/bin/lipo -archs "$resources/python/bin/python3")" == arm64 ]]
mkdir -p "$resources/mac/support"
(
  cd "$native_support"
  shasum -a 256 -c runtime.tar.xz.sha256
)
cp "$native_support/runtime.tar.xz" "$native_support/runtime.tar.xz.sha256" "$resources/mac/support/"
if [[ -d "$native_support/notices" ]]; then /usr/bin/ditto "$native_support/notices" "$resources/mac/support/notices"; fi
/usr/bin/codesign --force --deep --sign - "$app"
/usr/bin/codesign --verify --deep --strict "$app"
test "$("$app/Contents/MacOS/GWENT Reborn" --reborn-ci-smoke)" = com.chartedkey.gwent-reborn
test "$("$app/Contents/MacOS/GWENT Reborn" --reborn-ci-version)" = "macOS · $version"
"$app/Contents/MacOS/GWENT Reborn" --reborn-ci-settings

install="$output/install/GWENT Reborn"
mkdir -p "$install/Core/macOS"
/usr/bin/ditto "$app" "$install/GWENT Reborn.app"
printf '%s\n' '{"layout":1,"platform":"macos-arm64"}' > "$install/Core/macOS/layout.json"
installer="$output/GWENT-Reborn-macOS-Storage-arm64.zip"
/usr/bin/ditto -c -k --norsrc --keepParent "$install" "$installer"
component="$work/component/GWENT Reborn.app"
mkdir -p "$(dirname "$component")"
/usr/bin/ditto "$app" "$component"
rm -r "$component/Contents/Resources/mac/support"
/usr/bin/ditto -c -k --norsrc --keepParent "$component" "$output/GWENT-Reborn-macOS-Storage-arm64-app.zip"
python3 -B - "$output" "$version" "$native_support/runtime.tar.xz" <<'PY_METADATA'
import hashlib
import json
from pathlib import Path
import sys
root, version, runtime = sys.argv[1:]
root = Path(root)
def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
(root / "GWENT-Reborn-macOS-Storage-update.json").write_text(json.dumps({
    "schema": 1, "layout": 1, "platform": "macos-arm64", "min_macos": "15.0",
    "tag": "mac-v" + version,
    "client_sha256": "145cb314466fae0c8db0347875d2468f20d8281c3cee0fcdbe32758aee1235ff",
    "component_sha256": digest(root / "GWENT-Reborn-macOS-Storage-arm64-app.zip"),
    "full_sha256": digest(root / "GWENT-Reborn-macOS-Storage-arm64.zip"),
    "runtime_sha256": digest(Path(runtime)),
}, indent=2) + "\n")
PY_METADATA
(cd "$output"; shasum -a 256 GWENT-Reborn-macOS-Storage-*.zip GWENT-Reborn-macOS-Storage-update.json > SHA256SUMS)
