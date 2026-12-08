#!/bin/bash
# CI/build-host only. No private client is needed.
set -euo pipefail
export MACOSX_DEPLOYMENT_TARGET=15.0
root="$(cd "$(dirname "$0")/.." && pwd -P)"
out="$(mkdir -p "$1" && cd "$1" && pwd -P)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
fetch() {
    curl -fsSL --proto '=https' --proto-redir '=https' "$1" -o "$3"
    printf '%s  %s\n' "$2" "$3" | shasum -c -a 256
}
fetch https://github.com/brittain9/gwent-ai/releases/download/v0.5.0/gwent-ai-v0.5.0.zip \
    d4b061f6bd949a314d3d9e87ed7e6854eb4bba6f11d14761f7cb48a43629eb11 upstream.zip
fetch https://dl.winehq.org/mono/sources/mono/mono-6.14.1.tar.xz \
    3024c97c0bc8cbcd611c401d5f994528704108ceb31f31b28dea4783004d0820 mono.tar.xz
/usr/bin/unzip -q upstream.zip 'gwent-ai/platform/macos/*' gwent-ai/LICENSE gwent-ai/NOTICE.md gwent-ai/server/LICENSE
platform="$work/gwent-ai/platform/macos"
mkdir support
bash "$platform/build-mono.sh" "$work/mono.tar.xz" "$work/support/mono-x86_64"
sed -e 's/NGINX_VERSION=1.30.5/NGINX_VERSION=1.30.8/' \
    -e 's/6c20565aa2325cb82216ae804f4a4ff1875179014759a381c42ddc8e11c4906d/f867314ada32e717b949930859656c48a72dc6657aec598db58af2f98a40e1c1/' \
    "$platform/build-nginx.sh" > build-nginx.sh
bash build-nginx.sh "$work/support/nginx"
xcrun clang -arch x86_64 -mmacosx-version-min=15.0 -O2 -Wall -Wextra \
    -dynamiclib "$platform/session_net.c" -o support/session_net.dylib
/usr/bin/codesign --force --sign - support/session_net.dylib
arch -x86_64 support/mono-x86_64/bin/mono --version
support/nginx/sbin/nginx -V
python3 -B "$root/mac/support.py" support
mkdir -p "$out/mac/support"
git -C "$root" archive HEAD mac | tar -xf - -C "$out"
mkdir -p "$out/mac/support/notices"
cp gwent-ai/LICENSE "$out/mac/support/notices/GwentAI-LICENSE"
cp gwent-ai/NOTICE.md "$out/mac/support/notices/GwentAI-NOTICE.md"
cp gwent-ai/server/LICENSE "$out/mac/support/notices/Somnia-LICENSE"
tar -cJf "$out/mac/support/runtime.tar.xz" -C support mono-x86_64 nginx session_net.dylib
(cd "$out/mac/support" && shasum -a 256 runtime.tar.xz > runtime.tar.xz.sha256 && cat runtime.tar.xz.sha256)
