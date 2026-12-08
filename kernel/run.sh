#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "${1:-}" = "--history" ]; then
  [ "$#" -eq 3 ] || { echo "usage: kernel/run.sh --history FULL_OPS_COMMIT OUTPUT_DIR" >&2; exit 2; }
  cd "$root"
  exec bash kernel/historical.sh "$2" "$3"
fi
[ "$#" -eq 0 ] || { echo "usage: kernel/run.sh [--history FULL_OPS_COMMIT OUTPUT_DIR]" >&2; exit 2; }
python3 - "$root" "$root/kernel" <<'PY'
import hashlib, json, pathlib, sys, datetime
root, kdir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
# Pin scope: the engine manifest (razor slice 1), read from the single source.
# Prose/snapshots/site live on ops-state; Git tree SHAs + branch protection
# guard main. Adding a file here requires it to be tracked on main.
self_files = {"kernel/engine-manifest.txt", "kernel/receipts.json"}
manifest_path = root / "kernel" / "engine-manifest.txt"
if not manifest_path.exists():
    raise SystemExit("kernel/engine-manifest.txt missing — run.sh cannot pin without it")
files = sorted(
    l.strip() for l in manifest_path.read_text(encoding="utf-8").splitlines()
    if l.strip() and not l.startswith("#") and l.strip() not in self_files
)
out = {"algorithm":"sha256","generated_at":datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),"files":{}}
for rel in files:
    out["files"][rel] = hashlib.sha256((root/rel).read_bytes()).hexdigest()
(kdir/"receipts.json").write_text(json.dumps(out, indent=2) + "\n")
print("RECEIPTS WRITTEN", len(out["files"]))
PY
