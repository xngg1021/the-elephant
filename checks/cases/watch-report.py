"""A report must distinguish a stale watch from a stale packet."""
import json
from pathlib import Path
import sys


def check(tree, normal):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(tree))
    from bot.watch_reconciliation import reconcile, run_timing
    row = dict(number=7, state="closed", watch_state="open", packet_status="prepared",
               url="offline", title="test")
    if normal:
        counts = reconcile([row], [])["totals"]
        return counts["stale_watch_state"] == counts["prepared_closed"] == counts["unique"] == 1
    for fn, args in ((reconcile, ([row, row], [])), (run_timing, ([{"run_number": 1}] * 2,))):
        try:
            fn(*args)
        except ValueError:
            continue
        return False
    return True


if __name__ == "__main__":
    root, case, mode = sys.argv[1:]
    if case != "watch-report" or mode not in {"allow", "deny", "regression"}:
        raise SystemExit("invalid case")
    passed = check(Path(root).resolve(), mode == "allow")
    print(json.dumps(dict(case=case, mode=mode, passed=passed), sort_keys=True))
    raise SystemExit(int(not passed))
