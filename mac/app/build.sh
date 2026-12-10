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
for file in portable.py dependency-registry.json prototype.py overlay.py reborn_mac_probe.py restoration-tls.delta.json support.py card_text.py graphics.py launch_options.py THIRD-PARTY-NOTICES.md; do
  cp "$root/mac/$file" "$resources/mac/"
done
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
cp "$session_assets/GwentAI.dll" "$session_assets/RebornWindow.exe" "$resources/mac/session-assets/"
python3 -B - "$resources/mac/session-assets" <<'PYTHON'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
(root / "manifest.json").write_text(json.dumps({
    "ai_sha256": hashlib.sha256((root / "GwentAI.dll").read_bytes()).hexdigest(),
    "window_sha256": hashlib.sha256((root / "RebornWindow.exe").read_bytes()).hexdigest(),
}))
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
<key>CFBundleName</key><string>GWENT Reborn</string>
<key>CFBundleShortVersionString</key><string>$base_version</string>
<key>CFBundleVersion</key><string>$base_version</string>
<key>RebornReleaseTag</key><string>mac-v$version</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSMinimumSystemVersion</key><string>15.0</string>
<key>NSHighResolutionCapable</key><true/>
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
xcrun swiftc -swift-version 5 -target arm64-apple-macos15.0 -O "$root/mac/app/main.swift" -o "$app/Contents/MacOS/GWENT Reborn"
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
zip="$output/GWENT-Reborn-macOS-Storage-C1-arm64.zip"
/usr/bin/ditto -c -k --norsrc --keepParent "$install" "$zip"
(cd "$output"; shasum -a 256 "$(basename "$zip")" > "$(basename "$zip").sha256")
