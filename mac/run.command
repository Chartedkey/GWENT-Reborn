#!/bin/bash
set -euo pipefail
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
umask 077
here="$(cd "$(dirname "$0")" && pwd -P)"
root="${REBORN_MAC_ROOT:-$HOME/Library/Application Support/GWENT-Reborn/Mac-0A-2}"
case "${1:-}" in
    prepare) [[ $# == 2 ]] || { echo "Usage: $0 prepare GWENT.zip" >&2; exit 2; };;
    check|play) ;;
    *) echo "Usage: $0 prepare GWENT.zip | check | play [--workers 1|2]" >&2; exit 2;;
esac

if [[ "$(uname -s)" != Darwin || "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" != 1 || "$(id -u)" == 0 ]]; then
    echo "Mac 0A-2 requires Apple Silicon and a regular macOS user." >&2
    exit 1
fi
version="$(sw_vers -productVersion)"
if [[ "${version%%.*}" -lt 15 ]]; then echo "macOS 15 or later is required." >&2; exit 1; fi
if ! arch -x86_64 /usr/bin/true; then
    echo "Rosetta is unavailable. Use the standard macOS Rosetta prompt, then retry." >&2
    exit 1
fi
mkdir -p "$root"
root="$(cd "$root" && pwd -P)"
python="$root/gwent-ai/.venv/bin/python"
if [[ "$1" == prepare && ! -x "$python" ]]; then
    [[ -f "$here/support/runtime.tar.xz" ]] || {
        echo "Use the completed Mac 0A-2 CI artifact containing mac/support/runtime.tar.xz." >&2
        exit 1
    }
    # uv fetches a managed ARM64 Python. No system Python or Xcode install.
    tmp="$(mktemp -d "$root/bootstrap.XXXXXX")"
    trap 'rm -rf "$tmp"' EXIT
    uv_archive=uv-aarch64-apple-darwin.tar.gz
    /usr/bin/curl -fSL --proto '=https' --proto-redir '=https' \
        "https://github.com/astral-sh/uv/releases/download/0.10.9/$uv_archive" -o "$tmp/uv.tar.gz"
    printf '%s  %s\n' a92f61e9ac9b0f29668c15f56152e4a60143fca148ff5bfadb86718472c3f376 "$tmp/uv.tar.gz" | shasum -a 256 -c -
    tar -xOf "$tmp/uv.tar.gz" uv-aarch64-apple-darwin/uv > "$tmp/uv"
    chmod 700 "$tmp/uv"
    export UV_PYTHON_INSTALL_DIR="$root/bootstrap-python" UV_CACHE_DIR="$tmp/cache"
    "$tmp/uv" python install 3.12
    python="$("$tmp/uv" python find --managed-python 3.12)"
fi
[[ -x "$python" ]] || { echo "Run prepare first." >&2; exit 1; }
"$python" -E -s -B "$here/prototype.py" --root "$root" "$@"
