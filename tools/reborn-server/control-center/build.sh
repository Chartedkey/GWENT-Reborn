#!/bin/bash
set -euo pipefail

src="$(cd "$(dirname "$0")/../../.." && pwd -P)"
ui="$src/tools/reborn-server/control-center"
out="$(mkdir -p "$1" && cd "$1" && pwd -P)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
test "$(uname -m)" = arm64

bash "$src/tools/reborn-server/deployment/build.sh" "$work/deployment"
mkdir -p "$work/install" "$work/icon.iconset"
/usr/bin/ditto -x -k "$work/deployment/Reborn-Server-macOS-ARM64.zip" "$work/deployment/extracted"
app="$work/install/Reborn Server.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
kit="$app/Contents/Resources/Kit"
mv "$work/deployment/extracted/Reborn Server" "$kit"
cp "$ui/bridge.py" "$kit/"
"$kit/python/bin/python3" -I -B - "$kit" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys
kit = Path(sys.argv[1])
files = {name: sha256((kit / "tools/reborn-server" / name).read_bytes()).hexdigest()
         for name in ("server.py", "store.py", "backups.py")}
(kit / "SERVER-SOURCE.json").write_text(json.dumps({"version": "M4.2.B", "files": files}) + "\n")
PY

xcrun swift "$ui/Icon.swift" "$work/icon.iconset"
/usr/bin/iconutil -c icns "$work/icon.iconset" -o "$app/Contents/Resources/AppIcon.icns"
xcrun swiftc -swift-version 5 -target arm64-apple-macos15.0 -O "$ui/"{Main,Model,Center}.swift     -o "$app/Contents/MacOS/Reborn Server"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>Reborn Server</string>
  <key>CFBundleIdentifier</key><string>org.chartedkey.reborn-server.control-center</string>
  <key>CFBundleName</key><string>Reborn Server</string>
  <key>CFBundleDisplayName</key><string>Reborn Server</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundleShortVersionString</key><string>4.2.3</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
test "$(/usr/bin/lipo -archs "$app/Contents/MacOS/Reborn Server")" = arm64
/usr/bin/codesign --force --deep --sign - "$app"
/usr/bin/codesign --verify --deep --strict "$app"
cp "$src/docs/architecture/m4-server-control-center.md" "$work/install/README.md"
(cd "$work/install"; /usr/bin/ditto -c -k --norsrc . "$out/Reborn-Server-Control-Center-macOS-ARM64.zip")
(cd "$out"; shasum -a 256 Reborn-Server-Control-Center-macOS-ARM64.zip > SHA256SUMS)
