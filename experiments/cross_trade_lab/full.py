"""Run the original comparison, extended adapters, integrated order and sidecars."""
import argparse
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys

from boundary import digest, encode, save
from run import HERE, REPO, frozen, isolate, main as comparative


def audit(python, source, folder):
    args = [str(python), "-I", str(HERE / "sidecar.py"), str(source), str(folder)]
    first = json.loads(subprocess.check_output(args, timeout=45))
    second = json.loads(subprocess.check_output([*args, "--verify"], timeout=45))
    assert first == second and first["verified"] == [True, True]
    return second


def extension(root, binary, audit_python):
    import building
    import expo
    import policy
    import symmetry
    import warehouse

    root.mkdir(parents=True)
    reports = {}
    for arm in "ABCD":
        folder = root / arm
        reports[arm] = dict(warehouse=warehouse.run(folder / "warehouse", arm),
                            building=building.run(folder / "building", arm),
                            policy=policy.run(folder / "policy", binary, arm))
    for key, expected in (("warehouse", [1,0,1,0,1,0,0,1]), ("building", [1,0,1,0,1,1]),
                          ("policy", [1,0,1,0,1,0])):
        rows = [reports[a][key]["events"] for a in "ABCD"]
        assert all([r["writes"] for r in arm] == expected for arm in rows)
        assert len({digest([{k: v for k, v in r.items() if k != "ran"} for r in arm])
                    for arm in rows}) == 1
    comparison = symmetry.run(root / "symmetry")
    writes = comparison["variants"]
    assert writes["C"]["direct"]["writes"] == [1, 1, 0, 1]
    assert writes["D-repeat"]["host"]["writes"] == [1, 1, 0, 0]
    assert writes["C-all"]["direct"]["writes"] == [1, 1, 0, 0]
    order = expo.run(root / "integrated", binary)
    assert [r["state"] for r in order["events"]] == [
        "sent", "XML", "COUNT", "sent", "LATE_ARRIVAL", "sent", "PLACEHOLDER",
        "sent", "MISSING_WALL", "sent", "DIMENSION", "sent", "DENY", "sent",
        "returned", "sent", "acknowledged"]
    assert sum(r["new_writes"] for r in order["events"]) == 8
    audits = {str(n): audit(audit_python, root / "integrated/expo" / f"{n}.json",
                            root / f"audit-{n}") for n in (1, 15)}
    return dict(arms=reports, retirement=comparison, integrated=order, audits=audits)


def main(args):
    root = args.out.resolve()
    if root.is_relative_to(REPO):
        raise ValueError("use a fresh directory outside the checkout")
    root.mkdir(parents=True)
    versions = {}
    for line in (HERE / "expanded.lock").read_text().splitlines():
        name, expected = line.split()[0].split("==")
        versions[name] = version(name)
        if versions[name] != expected:
            raise ValueError("wrong distribution " + name)
    lock = frozen()
    results = dict(versions=versions, freeze=lock)
    if not args.extension_only:
        (root / "original").mkdir()
        comparative(root / "original", args.max)
    assert frozen() == lock
    results.update(extension(root / "trades", args.opa.resolve(), args.audit_python.absolute()))
    save(root / "summary.json", encode(results))
    print("Integrated", results["integrated"]["steps"], "steps and verified both audits", flush=True)
    import batch
    results["batches"] = batch.ladder(root / "integrated-scale", args.opa.resolve(), args.max)
    assert frozen() == lock
    save(root / "summary.json", encode(results))


if __name__ == "__main__":
    if sys.flags.optimize:
        raise RuntimeError("assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--opa", type=Path, required=True)
    parser.add_argument("--audit-python", type=Path, required=True)
    parser.add_argument("--max", type=int, choices=[3, 10, 100, 1000], default=10)
    parser.add_argument("--extension-only", action="store_true")
    options = parser.parse_args()
    isolate()
    main(options)
