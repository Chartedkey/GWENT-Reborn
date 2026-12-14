#!/bin/bash
set -euo pipefail
root="$(cd -- "$(dirname -- "$0")" && pwd -P)"
exec "$root/python/bin/python3" -I -B "$root/manage.py" install
