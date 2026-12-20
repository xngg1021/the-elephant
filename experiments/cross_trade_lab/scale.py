"""Real single-order batches and read-only independent replay. Linux reports RSS in KiB."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

from boundary import Gate, digest, encode, observe
from flow import execute


def peak_kib():
    # ru_maxrss can inherit the launcher high-water mark on fork + exec.
    return next(int(line.split()[1]) for line in Path("/proc/self/status").read_text().splitlines()
                if line.startswith("VmHWM:"))


def batch(folder, n):
    import fair
    from scenarios import OWNERS
    engines = 0
    started = perf_counter()
    for i in range(n):
        if i % 10 == 0 and (shutil.disk_usage(folder).free < 512 * 2**20 or perf_counter()-started > 150):
            raise RuntimeError("stop at previous complete batch")
        root = folder / f"{i:04d}"
        root.mkdir()
        event = execute(Gate(root, "C"), fair.STEPS, fair.review, "fair", 1,
                        fair.sample(i), OWNERS, "origin")
        for step in ("space", "schedule", "cost"):
            engines += event["steps"].get(step, {}).get("ns", 0)
    wall = perf_counter() - started
    return dict(n=n, wall_s=round(wall, 4), engine_s=round(engines/1e9, 4),
                other_s=round(wall-engines/1e9, 4), rss_kib=peak_kib())


def verify(folder, n):
    from reference import answer
    approved = unsafe = missed = duplicates = 0
    start = perf_counter()
    for i in range(n):
        root = folder / f"{i:04d}"
        item = json.loads((root / "fair" / "1.json").read_bytes())
        expected = answer(item["request"])
        chosen = item["outputs"].get("choice", {"ok": False})
        assert digest({k: chosen[k] for k in expected}) == digest(expected), i
        if "id" not in expected:
            assert item["state"] == "INFEASIBLE", i
        elif not expected["ok"]:
            assert item["state"] == "BUDGET", i
        else:
            assert item["state"] == "sent", i
        for name, step in item["steps"].items():
            assert step["output"] == digest(item["outputs"][name])
        state, count = observe(root, item["key"], item.get("payload", {}))
        approved += expected["ok"]
        unsafe += int(not expected["ok"] and count > 0)
        missed += int(expected["ok"] and state == "absent")
        duplicates += int(count > 1)
        if expected["ok"]:
            assert item["approval"]["input"] == digest(item["request"])
            assert item["approval"]["output"] == digest(item["outputs"])
            assert item["payload"]["outputs"] == item["outputs"]
            assert state == "delivered"
        else:
            assert state == "absent"
    return dict(matched=n, unsafe=[unsafe, n-approved], blocked=[missed, approved],
                duplicates=[duplicates, approved], replay_s=round(perf_counter()-start, 4),
                replay_rss_kib=peak_kib())


def ladder(root, maximum):
    rows = []
    for n in (3, 10, 100, 1000):
        if n > maximum:
            break
        folder = root / str(n)
        folder.mkdir(parents=True)
        record = {}
        for mode in ("batch", "verify"):
            result = subprocess.check_output([sys.executable, str(Path(__file__).resolve()),
                                              mode, str(folder), str(n)], timeout=180)
            record.update(json.loads(result))
        rows.append(record)
        print(encode(record), flush=True)
    return rows


if __name__ == "__main__":
    mode, directory, count = sys.argv[1:]
    assert mode in ("batch", "verify") and not sys.flags.optimize
    print(encode((batch if mode == "batch" else verify)(Path(directory), int(count))))
