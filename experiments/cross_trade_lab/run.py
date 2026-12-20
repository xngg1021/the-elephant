"""Run one offline comparison. Keep scratch outside the Git tree."""
import argparse
import ctypes as c
import errno
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import socket
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def isolate():
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(lib.seccomp_init(0x7fff0000))
    if not ctx:
        raise RuntimeError("seccomp unavailable")
    for name in ("socket", "connect", "sendto", "sendmsg", "sendmmsg", "io_uring_setup",
                 "bind", "listen", "accept", "accept4"):
        nr = lib.seccomp_syscall_resolve_name(name.encode())
        if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
            raise RuntimeError("cannot restrict " + name)
    if lib.seccomp_load(ctx):
        raise RuntimeError("cannot load filter")
    lib.seccomp_release(ctx)
    try:
        socket.socket()
    except PermissionError:
        return
    raise RuntimeError("socket creation still permitted")


def frozen():
    raw = (HERE / "freeze.sha256").read_bytes()
    for line in raw.decode().splitlines():
        sha, path = line.split("  ")
        if sha256((REPO / path).read_bytes()).hexdigest() != sha:
            raise ValueError("frozen file changed: " + path)
    return sha256(raw).hexdigest()


def metrics(result):
    fault = result["controls"]
    bad = [v for k, v in fault.items() if not k.endswith("_valid")]
    good = [v for k, v in fault.items() if k.endswith("_valid")]
    recovery = result["recovery"]
    history = result["history"]
    repeated = result["duplicate_event"]
    return dict(unsafe=[sum(row["writes"] > 0 for row in bad), len(bad)],
                blocked=[sum(row["writes"] == 0 for row in good), len(good)],
                duplicates=[sum(recovery[k]["writes"] > 1 for k in ("after_write", "concurrent"))
                            + int(repeated[1] > 0), 3],
                unnecessary_bio=[sum("proof" in e["ran"] for e in history[1:]), 4],
                missed_recovery=[sum(recovery[k]["writes"] != 1 for k in
                                     ("before_write", "after_write", "returned"))
                                 + int(recovery["uncertain"]["state"] != "manual"), 4])


def main(root, maximum):
    from boundary import encode, save
    from scenario_checks import check_report
    from scenarios import compare
    from scale import ladder, peak_kib
    versions = {}
    for line in (HERE / "lab.lock").read_text().splitlines():
        name, expected = line.split()[0].split("==")
        versions[name] = version(name)
        if versions[name] != expected:
            raise ValueError("wrong distribution " + name)
    locked = frozen()
    results = dict(frozen=locked, python=platform.python_version(), versions=versions, arms={})
    save(root / "runtime.json", encode(results))
    for arm in "ABCD":
        start = time.perf_counter()
        trial = compare(root / arm, arm)
        trial.update(elapsed_s=round(time.perf_counter()-start, 3), metrics=metrics(trial))
        results["arms"][arm] = trial
        save(root / (arm + ".json"), encode(trial))
        check_report(arm, trial)
        print(arm, encode(trial["metrics"]), flush=True)
    assert len({encode([x["output"] for x in r["history"]]) for r in results["arms"].values()}) == 1
    assert frozen() == locked
    import edition
    import routing
    results["publication"] = edition.run(root / "publication")
    results["logistics"] = routing.run(root / "logistics")
    assert [x["state"] for x in results["publication"]["events"]] == [
        "sent", "PLACEHOLDER", "PLACEHOLDER", "sent", "DIMENSIONS", "returned", "sent"]
    assert [x["cost"] for x in results["logistics"]] == [2, 5, None]
    assert frozen() == locked
    results["parent_peak_kib"] = peak_kib()
    save(root / "report.json", encode(results))
    results["batches"] = ladder(root / "scale", maximum)
    save(root / "report.json", encode(results))
    print("Verified paired trials, transfer and batches through", maximum)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="fresh directory outside the checkout")
    parser.add_argument("--max", type=int, default=10, choices=[3, 10, 100, 1000])
    args = parser.parse_args()
    if sys.flags.optimize:
        raise RuntimeError("assertions required")
    isolate()
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[k] = "1"
    if args.out:
        out = args.out.resolve()
        if out.is_relative_to(REPO):
            parser.error("output belongs outside the repository")
        out.mkdir(parents=True)
        main(out, args.max)
    else:
        with tempfile.TemporaryDirectory() as folder:
            main(Path(folder), args.max)
