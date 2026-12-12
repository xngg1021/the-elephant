#!/bin/sh
set -eu
[ "$#" -eq 0 ] || { echo "usage: kernel/run.sh" >&2; exit 2; }
cd "$(dirname "$0")/.."
exec python3 checks/pins.py --refresh
