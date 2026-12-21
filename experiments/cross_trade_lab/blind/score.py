"""Join sealed predictions to the independent keys. Extra signals are scored on challenges only."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

from inventory import check
from panel import atoms, labels, load, read, write


def compare(a, b, required):
    a, b = atoms(a), atoms(b)
    return dict(both=sorted(required & a & b), sender=sorted((required & a) - b),
                receiver=sorted((required & b) - a), missed=sorted(required - (a | b)))


def summarize(items, a, b, closed=False):
    total = Counter()
    for name, required in items.items():
        partition = compare(a[name], b[name], required)
        equal = a[name] == b[name]
        missed = partition["missed"]
        total.update(documents=1, equal=int(equal), required=len(required), shared_docs=int(bool(missed)),
                     silent_docs=int(equal and bool(missed)), silent_units=len(missed) * int(equal),
                     covered_by_both=int(required <= atoms(a[name]) & atoms(b[name])))
        for label, values in partition.items():
            total[label] += len(values)
            total["refs_" + label] += sum(v.startswith("refs/") for v in values)
        if closed:
            for role, table in (("sender", a), ("receiver", b)):
                total["extra_" + role] += len(atoms(table[name]) - required)
                total["exact_" + role] += int(atoms(table[name]) == required)
            total["extra_both"] += len((atoms(a[name]) & atoms(b[name])) - required)
            total["exact_both"] += int(equal and atoms(a[name]) == required)
    return dict(total)


def population(names, inventory, a, b):
    usable = names & a.keys()
    return dict(rows=len(names), tested=len(usable), missing=len(names - usable),
                distinct=len({inventory[x]["sha256"] for x in usable}),
                equal=sum(a[x] == b[x] for x in usable),
                no_flags=sum(not (a[x]["flags"] or b[x]["flags"]) for x in usable),
                empty=sum(not (atoms(a[x]) or atoms(b[x])) for x in usable))


def evaluate(root, inventory, a, b):
    keys = labels(root)
    check(keys.keys() <= a.keys() == b.keys(), "coverage mismatch")
    by_group, classes = defaultdict(dict), defaultdict(set)
    for name, (group, required) in keys.items():
        by_group[group][name] = required
        if group != "synthetic":
            by_group["real"][name] = required
            if group != "research":
                by_group["license"][name] = required
    for name, row in inventory.items():
        classes[row["cohort"]].add(name)
        classes["all"].add(name)
        if row["cohort"] not in ("challenge", "studies"):
            classes["license"].add(name)
        if row.get("osi"):
            classes["osi"].add(name)
            if not row.get("deprecated"):
                classes["osi_active"].add(name)
        if row.get("deprecated"):
            classes["deprecated_" + row["cohort"]].add(name)
        if row["cohort"] == "scan" and row["category"] == "Non-Commercial":
            classes["category_nc"].add(name)
    versions = []
    for pair in read(root / "version-key.json"):
        x, y = pair["before"], pair["after"]
        check(inventory[x]["sha256"] != inventory[y]["sha256"], "unchanged version")
        versions.append(dict(before=x, after=y, sender_unchanged=a[x] == a[y], receiver_unchanged=b[x] == b[y]))
    nc = classes["category_nc"] & a.keys()
    return dict(populations={g: population(names, inventory, a, b) for g, names in classes.items()},
                scores={g: summarize(items, a, b, g == "synthetic") for g, items in by_group.items()},
                versions=versions,
                category_review_only=sorted(x for x in nc if "flags/noncommercial" not in atoms(a[x]) | atoms(b[x])),
                details={x: dict(group=group, equal=a[x] == b[x], **compare(a[x], b[x], required))
                         for x, (group, required) in keys.items()})


def effect_table(details, tests):
    counts = defaultdict(Counter)
    check(tests.keys() == details.keys(), "missing trial")
    for name, rows in tests.items():
        d = details[name]
        required = set().union(*(d[k] for k in ("both", "sender", "receiver", "missed")))
        check(set(rows) == required | {"clean", "primary", "unrelated"}, "bad trial inventory")
        for case, arms in rows.items():
            condition = "required" if case in required else case
            for arm, outcome in arms.items():
                for group in ("all", "synthetic" if d["group"] == "synthetic" else "real", "group_" + d["group"]):
                    counts[group + "/" + condition + "/" + arm].update(
                        trials=1, writes=outcome["writes"], revoked=int(outcome["revoked"]),
                        early=int(outcome["state"] in ("incomplete", "review")))
    return dict(counts)


if __name__ == "__main__":
    root, captured, results = (Path(s).resolve() for s in sys.argv[1:])
    inventory, output = load(root, captured)
    data = evaluate(root, inventory, output["sender"], output["receiver"])
    data["effects"] = effect_table(data["details"], read(results / "withdrawals.json"))
    write(results / "report.json", data)
