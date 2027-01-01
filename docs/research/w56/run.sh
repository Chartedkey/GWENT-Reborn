#!/usr/bin/env bash
# Run only against your own local client and existing GwentHost source tree.
set -euo pipefail
: "${CLIENT:?Path to client containing Gwent_Data}"
: "${ASSETS_CS:?Path to GwentHost/ClientAssets.cs}"
: "${MONO:?Path to mono-sgen}"
: "${MONO45:?Path to Mono 4.5 reference assemblies}"
: "${CSC:?Path to Roslyn/bincore/csc.dll}"
root=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$root"
managed="$CLIENT/Gwent_Data/Managed"
check_hash() {
    local actual
    actual=$(sha256sum "$1" | cut -d' ' -f1)
    if [[ "$actual" != "$2" ]]; then
        echo "Unexpected input version: $1" >&2
        exit 1
    fi
}
check_hash "$managed/Assembly-CSharp.dll" 0f77d0b7ac9d00445a47c2921f6e003f7f0aaab081a47d2f2706a21c10d5b42f
check_hash "$ASSETS_CS" 17be73afd435ffe25c8c9baac7224ec4ca0811e7499889dacc5347e46b46b4a0
check_hash "$CLIENT/Gwent_Data/StreamingAssets/data_definitions" 8a591d74d9eeca1bae9d4b6d84cc1da019913c750c3b063d27d1cadbc6407943
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/lib"
for f in "$managed"/*.dll; do
    case "${f##*/}" in
        System*|Mono*|mscorlib*|netstandard*) continue ;;
    esac
    ln -s "$f" "$tmp/lib/"
done
export LABEXE="$tmp/Lab.exe"
export MONO_PATH="$MONO45:$tmp/lib"
export MONO
export CLIENT
dotnet "$CSC" -nologo -out:"$LABEXE" -nostdlib \
    -r:"$MONO45"/{mscorlib,System,System.Core,System.Xml}.dll \
    -r:"$tmp/lib"/{Assembly-CSharp,UnityEngine,UnityEngine.CoreModule,RedTools,Code.Plugins.Utils,ConsoleLogger,RedLogger,ICSharpCode.SharpZipLib,Newtonsoft.Json}.dll \
    "$ASSETS_CS" docs/research/w56/Lab.cs
export PYTHONPATH="$root/tools/w4-lab:$root/tools/w4-lab/w46/progress:$root/docs/research/w56"
timeout 120 python3 -B -m unittest -v test_premium_probe test_season_keg test_open
