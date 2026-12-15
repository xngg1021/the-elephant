"""Read-only reconciliation of upstream observations, packet decisions and watch snapshots.

Run python -I bot/watch_reconciliation.py [STATUS_JSON COMMENT_DELTAS_JSON] [--runs PATH].
Inputs are JSON arrays keyed by the upstream issue/PR number. The second file
is a sparse list of observed count differences. Absence of an observation
does not prove that the comment history is complete. No requests or writes.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

if __package__:
    from .watch_timing import run_timing
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from watch_timing import run_timing


def _index(rows):
    indexed = {}
    for row in rows:
        key = row["number"]
        if type(key) is not int or key < 1 or key in indexed:
            raise ValueError(f"invalid or duplicate number {key!r}")
        indexed[key] = row
    return indexed


def reconcile(observations, comment_deltas):
    statuses, comments = _index(observations), _index(comment_deltas)
    if not statuses or comments.keys() - statuses.keys():
        raise ValueError("missing upstream status")
    totals = Counter()
    rows = []
    for n, row in sorted(statuses.items()):
        actual, recorded = row["state"], row["watch_state"]
        packet = row["packet_status"]
        if (actual not in ("open", "closed") or recorded not in (None, "open", "closed")
                or not (recorded or packet) or (row.get("merged") and actual != "closed")):
            raise ValueError(f"inconsistent upstream observation #{n}")
        stale = recorded is not None and recorded != actual
        retired = packet == "prepared" and actual == "closed"
        difference = None
        if n in comments:
            entry = comments[n]
            if not recorded or entry["url"] != row["url"]:
                raise ValueError(f"unmatched comment observation #{n}")
            counts = (entry["watch_comments"], entry["comments_at_ledger_time"], entry["live_comments"])
            if any(type(count) is not int or count < 0 for count in counts):
                raise ValueError(f"invalid comment count #{n}")
            difference = counts[1] - counts[0]
            totals["live_comment_delta"] += counts[2] - counts[0]
            totals["cutoff_comment_delta"] += difference
        for key, value in (
            ("unique", True), ("packets", bool(packet)), ("watched", bool(recorded)),
            ("overlap", bool(packet and recorded)), ("stale_watch_state", stale),
            ("stale_watch_count", bool(difference)), ("stale_watch_either", stale or bool(difference)),
            ("prepared_closed", retired), ("prepared_open", packet == "prepared" and actual == "open"),
            ("state_or_packet_stale", stale or retired),
        ):
            totals[key] += int(value)
        rows.append({"number": n, "url": row["url"], "title": row["title"],
                     "upstream": "merged" if row.get("merged") else actual,
                     "packet": packet, "watch": recorded, "prepared_closed": retired,
                     "stale_watch_state": stale, "cutoff_comment_delta": difference})
    return {"totals": dict(totals), "items": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statuses", type=Path, nargs="?")
    parser.add_argument("comment_deltas", type=Path, nargs="?")
    parser.add_argument("--runs", type=Path, help="local backlog-watch Actions workflow_runs JSON")
    args = parser.parse_args()
    if bool(args.statuses) != bool(args.comment_deltas) or not (args.statuses or args.runs):
        parser.error("supply both reconciliation files, --runs PATH, or all three")
    report = reconcile(json.loads(args.statuses.read_bytes()),
                       json.loads(args.comment_deltas.read_bytes())) if args.statuses else {}
    if args.runs:
        report["runs"] = run_timing(json.loads(args.runs.read_bytes()))
    print(json.dumps(report, sort_keys=True))
