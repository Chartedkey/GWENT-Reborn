#!/bin/bash
# Only for Actions. Compile a synthetic Unity-shaped process and a marker
# DLL. Exercise the real 0.5.7 version.dll without redistributing a client.
set -euo pipefail
work="$1"
curl -fsSL --proto '=https' --proto-redir '=https' https://github.com/Chartedkey/GWENT-Reborn/releases/download/deps-common-v1/MelonLoader.x64.zip -o "$work/loader.zip"
printf '%s  %s\n' 147d79e2d61ffd4d1da2811162478d3e22764bc2c5c93fa2c7f0e47dc792b4d0 "$work/loader.zip" | shasum -a 256 -c
unzip -p "$work/loader.zip" version.dll > "$work/version.dll"
curl -fsSL --proto '=https' --proto-redir '=https' https://files.pythonhosted.org/packages/e6/14/3587387c715175ed5bb103c94c0df554fabac5bc97de153e9eec2fa905aa/ziglang-0.13.0-py3-none-macosx_12_0_arm64.whl -o "$work/zig.zip"
printf '%s  %s\n' 5408ad3a6cb342fb4e4e2351a3725adfcae82eaadebe85fdbbdad9c0ac8b1e24 "$work/zig.zip" | shasum -a 256 -c
unzip -q "$work/zig.zip" -d "$work/compiler"
zig="$work/compiler/ziglang/zig"
chmod +x "$zig"
cat > "$work/probe.c" <<'C'
#include <windows.h>
int main(void) {
    if (!LoadLibraryW(L"version.dll")) return 21;
    if (!GetModuleHandleW(L"Bootstrap.dll")) return 22;
    if (GetFileAttributesW(L"Mods\\GwentAI.dll") == INVALID_FILE_ATTRIBUTES) return 23;
    if (GetFileAttributesW(L"Mods\\RebornLan.dll") == INVALID_FILE_ATTRIBUTES) return 24;
    if (!GetEnvironmentVariableW(L"REBORN_LAN_HTTP", NULL, 0) ||
        GetEnvironmentVariableW(L"REBORN_LAN_LOCAL_TOKEN", NULL, 0) != 65) return 25;
    return 0;
}
C
echo '__declspec(dllexport) int probe(void) { return 1; }' > "$work/marker.c"
"$zig" cc -target x86_64-windows-gnu -Os "$work/probe.c" -o "$work/Gwent.exe"
"$zig" cc -target x86_64-windows-gnu -Os -shared "$work/marker.c" -o "$work/Bootstrap.dll"
