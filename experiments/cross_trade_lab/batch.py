"""Cold, single-order runs of the integrated exhibition. No FAMS writes during replay."""
from collections import Counter
from hashlib import sha256
import re
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter
from xml.etree import ElementTree

from boundary import digest, encode, observe
from scale import peak_kib


def solve(folder, n, binary):
    import expo
    start = perf_counter()
    calls = Counter()
    cumulative = Counter()
    for i in range(n):
        if i % 10 == 0 and (shutil.disk_usage(folder).free < 512 * 2**20 or perf_counter() - start > 270):
            raise RuntimeError("retain previous complete scale")
        root = folder / f"{i:04d}"
        root.mkdir()
        req, changes = expo.series(root)
        # Distinct prices, materials and durations for each order, with interleaved defects.
        req["rate"] += i
        req["unit_cents"] -= i % 19
        req["hours"] = [1 + i % 2, 2, 2]
        req["cap"] = 100000
        kind = i % 10
        if kind in (1, 3, 5, 7, 9):
            req.update(changes[{1: 2, 3: 4, 5: 6, 7: 8, 9: 10}[kind]])
        elif kind == 2:
            req["cap"] = 80000
        expo.issue(root, binary, 1, req, "origin")
        row = json.loads((root / "expo/1.json").read_bytes())
        for step, entry in row["steps"].items():
            calls[step] += 1
            cumulative[step] += entry["ns"]
    return dict(n=n, solve_s=round(perf_counter()-start, 4), calls=dict(calls),
                cumulative_ms={k: round(v/1e6, 2) for k, v in cumulative.items()},
                peak_kib=peak_kib())


def independent(root, req):
    """Closed-form verifier for just the fixtures generated above. No industry imports."""
    from reference import answer
    plan = answer(req)
    assert plan["ok"]
    if len(req["hours"]) != int(ElementTree.fromstring(req["manifest"]).attrib["pieces"]):
        return "COUNT", None
    roads = {(a, b): c for a, b, c in req["roads"] if [a, b] not in req["closed"]}
    travel = min(roads["dock", "hall"], roads.get(("gate", "hall"), 999) + roads["dock", "gate"])
    at = sum(req["hours"]) + travel
    if at > 9:
        return "LATE_ARRIVAL", None
    if "%(book)s" not in (root / req["catalog"]).read_text().split("msgstr")[-1]:
        return "PLACEHOLDER", None
    if (root / req["file"]).read_text().count("=IFCWALL(") != len(req["required"]):
        return "MISSING_WALL", None
    if req["unit"] != "m":
        return "DIMENSION", None
    # Fixed test walls span 4 and 5 metres, thickness 0.2 and height 3.
    packs = ((4 + 5) * 200 * 3 + req["pack_litres"] - 1) // req["pack_litres"]
    total = plan["cents"] + packs * req["unit_cents"]
    if total > req["cap"]:
        return "DENY", None
    return "sent", dict(booth=plan["id"], arrival=at, cents=total, packs=packs, pieces=len(req["hours"]))


def check_assets(root, row):
    req = row["request"]
    products = row["outputs"]
    files = [(root, req["catalog"], "po"), (root, req["art"], "png"), (root, req["file"], "ifc")]
    if "page" in products:
        files.append((root / "merged", products["page"]["file"], "png"))
    if "handoff" in products:
        assert products["handoff"]["page"] == products["page"]["file"]
    for folder, name, ext in files:
        assert re.fullmatch(r"[0-9a-f]{64}\." + ext, name)
        asset = folder / name
        assert asset.is_file() and not asset.is_symlink()
        assert sha256(asset.read_bytes()).hexdigest() == name.split(".")[0]


def verify(folder, n):
    start = perf_counter()
    states = Counter()
    unsafe = blocked = duplicate = 0
    for i in range(n):
        root = folder / f"{i:04d}"
        row = json.loads((root / "expo/1.json").read_bytes())
        req = row["request"]
        assert row["job"] == "expo" and row["key"] == "delivery/expo@1"
        assert type(row["revision"]) is int and row["revision"] == 1
        assert row["reviewer"] == "reviewer" and row["steps"].keys() == row["outputs"].keys()
        check_assets(root, row)
        expected, ticket = independent(root, req)
        states[expected] += 1
        assert row["state"] == expected, (i, row["state"], expected)
        observed, count = observe(root, row["key"], row.get("payload", {}))
        assert len(list((root / "sink").rglob("*.out"))) == count
        unsafe += int(ticket is None and count > 0)
        blocked += int(ticket is not None and count == 0)
        duplicate += int(count > 1)
        assert observed == ("delivered" if ticket else "absent")
        for key, step in row["steps"].items():
            assert digest(row["outputs"][key]) == step["output"]
        if ticket:
            actual = row["outputs"]["handoff"]
            assert digest(ticket) == digest({k: actual[k] for k in ticket})
            approval = dict(job="expo", revision=1, input=digest(req), output=digest(row["outputs"]),
                            reviewer="reviewer", reason="verified all required products")
            assert digest(row["approval"]) == digest(approval)
            assert digest(row["payload"]) == digest(dict(outputs=row["outputs"], approval=approval))
        else:
            assert "approval" not in row and "payload" not in row
    good = states["sent"]
    return dict(matched=n, expected=dict(states), unsafe=[unsafe, n-good], blocked=[blocked, good],
                duplicates=[duplicate, good], replay_s=round(perf_counter()-start, 4),
                replay_peak_kib=peak_kib())


def ladder(folder, binary, maximum):
    results = []
    for n in (3, 10, 100, 1000):
        if n > maximum:
            break
        tier = folder / str(n)
        tier.mkdir(parents=True)
        parts = {}
        for name in ("solve", "verify"):
            cmd = [sys.executable, str(Path(__file__).resolve()), name, str(tier), str(n), str(binary)]
            parts.update(json.loads(subprocess.check_output(cmd, timeout=300)))
        (tier / "summary.json").write_text(encode(parts))
        print("integrated", n, parts["expected"], parts["solve_s"], flush=True)
        results.append(parts)
    return results


if __name__ == "__main__":
    task, directory, size, engine = sys.argv[1:]
    if sys.flags.optimize or task not in ("solve", "verify"):
        raise RuntimeError("invalid verification mode")
    print(encode(solve(Path(directory), int(size), Path(engine)) if task == "solve"
                 else verify(Path(directory), int(size))))
