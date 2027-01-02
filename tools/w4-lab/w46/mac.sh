#!/bin/bash
set -euo pipefail
base="$RUNNER_TEMP/w30"
mkdir -p "$base" artifacts
curl --retry 3 -fsSL --proto '=https' --proto-redir '=https' https://github.com/Chartedkey/GWENT-Reborn/releases/download/mac-v0.1.8-test.50/GWENT-Reborn-macOS-Storage-arm64.zip -o "$base.zip"
printf '%s  %s\n' bb5f8dff6dc165bebaea325d9e81a542b0530d85d6fece4f12171620fcf16e19 "$base.zip" | shasum -a 256 -c
/usr/bin/ditto -x -k "$base.zip" "$base/install"
app="$base/install/GWENT Reborn/GWENT Reborn.app"
/usr/bin/codesign --verify --deep --strict "$app"
resources="$app/Contents/Resources"
assets="$RUNNER_TEMP/session-assets"
/usr/bin/ditto "$resources/mac/session-assets" "$assets"
/usr/bin/ditto "$resources/mac/lan" "$assets/lan"
cp candidate/tools/{profile_sync,profile_contract}.py "$assets/"
cp candidate/tools/lan-core/{backend,bridge,linked,wire}.py "$assets/lan/"
cp candidate/tools/lan-core/client/{RebornLan.dll,RebornLan.sha256} "$assets/"
echo "1a19ca908a9488eabbd18c91ba42de040e9f7b4c4e86e1e86fa04c91b9bad61f  $assets/GwentAI.dll" | shasum -a 256 -c -
dotnet run --project tools/w5-lab/opponents/tests/Tests.csproj -c Release --no-build -- "$assets/GwentAI.dll"
bash candidate/mac/app/build.sh "$resources/mac/support" "$resources/python" "$RUNNER_TEMP/pilot" 0.1.8-test.51 "$assets"
cp "$RUNNER_TEMP/pilot/GWENT-Reborn-macOS-Storage-arm64.zip" artifacts/W46-launcher-mac-arm64.zip
/usr/bin/ditto -x -k artifacts/W46-launcher-mac-arm64.zip "$RUNNER_TEMP/check"
checked="$RUNNER_TEMP/check/GWENT Reborn/GWENT Reborn.app"
/usr/bin/codesign --verify --deep --strict "$checked"
cmp candidate/tools/RebornOffline.dll "$checked/Contents/Resources/mac/session-assets/RebornOffline.dll"
cmp candidate/tools/RebornOpponents.dll "$checked/Contents/Resources/mac/session-assets/RebornOpponents.dll"
"$checked/Contents/MacOS/GWENT Reborn" --reborn-ci-profiles
"$checked/Contents/MacOS/GWENT Reborn" --reborn-ci-lan voice
"$checked/Contents/Resources/python/bin/python3" -B tools/w4-lab/w46/voice-c2/check_mac.py "$checked/Contents/Resources/mac"
"$checked/Contents/Resources/python/bin/python3" -B tools/w4-lab/w46/inspect_kit.py "$checked/Contents/Resources/mac"
"$checked/Contents/Resources/python/bin/python3" -I -B tools/w4-lab/w46/check_identity.py "$checked/Contents/Resources/mac"

"$resources/python/bin/python3" -B candidate/mac/ci_storage_update.py "$base" "$RUNNER_TEMP/pilot" mac-v0.1.8-test.50 mac-v0.1.8-test.51
mkdir channel
cp "$RUNNER_TEMP/pilot"/{GWENT-Reborn-macOS-Storage-*.zip,GWENT-Reborn-macOS-Storage-update.json,SHA256SUMS} channel/
(cd channel && shasum -a 256 -c SHA256SUMS)
