"""Synthetic host. Roles are projections and policy checks, not OS principals."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import re
from time import perf_counter_ns

from boundary import digest, encode, observe, save


def product(step, data, prior, reuse):
    name, role, keys, perform = step
    view = {k: deepcopy(data[k]) for k in keys}
    token = digest(view)
    old = prior.get("steps", {}).get(name, {})
    before = perf_counter_ns()
    if reuse and token == old.get("input") and old["ok"]:
        value = prior["outputs"][name]
        if digest(value) != old["output"]:
            raise ValueError("changed cached artifact")
        action = "reuse"
    else:
        action = "run"
        try:
            value = perform(view)
        except TimeoutError:
            value = {"ok": False, "reason": "TIMEOUT"}
        except Exception as exc:
            value = {"ok": False, "reason": "ERROR", "type": type(exc).__name__}
    if not isinstance(value, dict) or type(value.get("ok")) is not bool:
        value = {"ok": False, "reason": "MALFORMED"}
    return name, value, dict(role=role, needs=list(keys), input=token, output=digest(value),
                             action=action, ok=value["ok"], ns=perf_counter_ns() - before)


def compute(steps, request, previous, extra):
    outputs, ledger = {}, {}
    pending = list(steps)
    while pending:
        ready = [s for s in pending if all(k in request or outputs.get(k, {}).get("ok")
                                           for k in s[2])][:2 if extra else 1]
        if not ready:
            break
        inputs = request | outputs
        if len(ready) > 1:
            with ThreadPoolExecutor(max_workers=2) as pool:
                batch = list(pool.map(lambda step: product(step, inputs, previous, extra), ready))
        else:
            batch = [product(ready[0], inputs, previous, extra)]
        for name, value, record in batch:
            outputs[name], ledger[name] = value, record
        pending = [s for s in pending if s not in ready]
    return outputs, ledger


def latest(root):
    files = list(root.glob("[0-9]*.json"))
    return json.loads(max(files, key=lambda p: int(p.stem)).read_bytes()) if files else {}


def binding(row, role):
    return dict(job=row["job"], revision=row["revision"], input=digest(row["request"]),
                output=digest(row["outputs"]), reviewer=role, reason="verified all required products")


def release(gate, row, approval, after_policy=None, crash=False):
    head = latest(gate.root / row["job"])
    if row["revision"] != head["revision"]:
        return {"state": "late"}
    if (approval != binding(row, "reviewer") or approval != head.get("approval")
            or row["payload"] != {"approval": approval, "outputs": row["outputs"]}
            or (row["key"], row["refs"]) != (head["key"], head["refs"])):
        return {"state": "binding"}
    return gate.send(row["key"], row["refs"], row["payload"], after_policy, crash)


def execute(gate, steps, review, job, revision, request, owners, actor, *, reviewer="reviewer",
            returned=False, crash=False, after_policy=None, alternate=None, prepare=False):
    if not re.fullmatch("[a-zA-Z0-9_-]+", job) or type(revision) is not int or revision < 1:
        raise ValueError("invalid job")
    folder = gate.root / job
    before = latest(folder)
    current = before.get("revision", 0)
    if revision < current:
        return {"state": "late"}
    if revision == current and digest(before["request"]) != digest(request):
        return {"state": "conflict"}
    if revision > current + 1:
        return {"state": "gap"}
    if before and (request.keys() != before["request"].keys() or any(
            owners.get(k) != actor for k in request if digest(before["request"][k]) != digest(request[k]))):
        return {"state": "unauthorized"}
    if revision == current and before.get("state") in ("sent", "recovered", "acknowledged"):
        state, _ = observe(gate.root, before["key"], before["payload"])
        return before | {"state": "acknowledged" if state == "delivered" else "manual", "ran": []}

    path = folder / f"{revision}.json"
    old = before if revision > current else {}
    reason = [k for k in request if old and digest(old["request"][k]) != digest(request[k])]
    if old:
        gate.withdraw(old["refs"][0], "superseded: " + ",".join(reason))
    parent = f"{job}@{revision}"
    row = dict(job=job, revision=revision, request=request, actor=actor, changed=reason,
               refs=[parent] + [f"{job}/{k}/{digest(v)}" for k, v in sorted(request.items())],
               key="delivery/" + parent, reviewer=reviewer, state="started")

    def record(state):
        row["state"] = state
        save(path, encode(row))
        with (folder / "attempts.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(encode({k: v for k, v in row.items() if k not in ("payload", "outputs")}) + "\n")
        return row

    outputs, ledger = compute(steps, request, before, gate.extra)
    row.update(outputs=outputs, steps=ledger, ran=[k for k, s in ledger.items() if s["action"] == "run"],
               retired=[k for k, s in old.get("steps", {}).items()
                        if ledger.get(k, {}).get("input") != s["input"]])
    for value in outputs.values():
        if not value["ok"]:
            return record(value.get("reason", "invalid"))
    if reviewer in {s[1] for s in steps} or reviewer != "reviewer":
        return record("self")
    if len(outputs) != len(steps) or not review(deepcopy(request), deepcopy(outputs)):
        return record("invalid")
    if returned:
        return record("returned")
    row["approval"] = binding(row, reviewer)
    row["payload"] = dict(approval=row["approval"], outputs=outputs)
    record("approved")
    if prepare:
        return row
    result = release(gate, row, row["approval"] if alternate is None else alternate, after_policy, crash)
    row.update(result)
    return record(row["state"])
