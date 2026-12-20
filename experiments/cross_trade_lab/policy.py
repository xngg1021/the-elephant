"""Offline, fixed Rego decision consuming a real priced plan.

Official static binary and digest:
https://github.com/open-policy-agent/opa/releases/download/v1.23.3/opa_linux_amd64_static
https://github.com/open-policy-agent/opa/releases/download/v1.23.3/opa_linux_amd64_static.sha256
"""
import hashlib
from pathlib import Path
import subprocess
import tempfile

from boundary import Gate, digest, encode, observe
from flow import execute
import fair

BINARY_SHA256 = "eb9f15fa31dcef64b0becae753dbd3e27ec6fe7641748614d4ea7903af50bd1c"
POLICY_SHA256 = "0a324541c68bba598e51c37ac709faf346b19453db769a4647aec8fd5f396eb9"


def evaluate(binary, data):
    """Exactly one local query. Process failure or ambiguous output is never a permit."""
    binary = Path(binary).resolve(strict=True)
    with binary.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != BINARY_SHA256:
            raise ValueError("expected OPA 1.23.3 static linux/amd64")
    rules = Path(__file__).with_name("dispatch.rego").read_bytes()
    if hashlib.sha256(rules).hexdigest() != POLICY_SHA256:
        raise ValueError("policy changed")
    with tempfile.TemporaryDirectory() as folder:
        policy = Path(folder) / "dispatch.rego"
        policy.write_bytes(rules)
        try:
            proc = subprocess.run(
                [str(binary), "eval", "--strict", "--strict-builtin-errors", "--fail",
                 "--format=raw", "--timeout=2s", "--data", str(policy),
                 "--stdin-input", "data.lab.dispatch.permit"],
                cwd=folder, env={"GOMAXPROCS": "1"}, input=encode(data).encode(),
                check=True, capture_output=True, timeout=5)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("policy timeout") from error
    raw = proc.stdout.strip()
    if raw not in (b"true", b"false") or proc.stderr:
        raise ValueError("ambiguous policy result")
    return raw == b"true"


def decide(binary, view):
    data = {"cap": view["cap"]}
    if view["include_cents"]:
        data["cents"] = view["choice"]["cents"]
    permit = evaluate(binary, data)
    result = dict(ok=permit, permit=permit, input=data, choice_digest=digest(view["choice"]),
                  rules=POLICY_SHA256, engine=BINARY_SHA256)
    if not permit:
        result["reason"] = "DENY"
    return result


def release(view):
    decision = view["policy"]
    return dict(ok=decision["permit"] is True, decision=digest(decision),
                amount=decision["input"]["cents"], plan=decision["choice_digest"])


def review(request, outputs):
    if not fair.review(request, outputs):
        return False
    choice, decision = outputs["choice"], outputs["policy"]
    expected = dict(cents=choice["cents"], cap=request["cap"])
    return (request["include_cents"] is True and type(request["cap"]) is int
            and 0 <= choice["cents"] <= request["cap"]
            and decision["permit"] is True and decision["ok"] is True
            and digest(decision["input"]) == digest(expected)
            and decision["rules"] == POLICY_SHA256 and decision["engine"] == BINARY_SHA256
            and decision["choice_digest"] == digest(choice)
            and digest(outputs["release"]) == digest(dict(
                ok=True, decision=digest(decision), amount=choice["cents"], plan=digest(choice))))


def run(folder, binary, arm="C"):
    folder.mkdir(parents=True)
    gate = Gate(folder, arm)
    steps = fair.STEPS + [
        ("policy", "auditor", ("choice", "cap", "include_cents"), lambda v: decide(binary, v)),
        ("release", "dispatcher", ("policy",), release),
    ]
    request = fair.events()[0] | dict(cap=40000, include_cents=True)
    initial = request["quotes"]
    raised = [initial[0] | {"cents": initial[0]["cents"] + 1}, *initial[1:]]
    owners = dict(cap="controller", include_cents="exporter", quotes="buyer")
    events = []
    changes = [{}, dict(quotes=raised), dict(quotes=initial), dict(include_cents=False),
               dict(include_cents=True), dict(cap=39999)]
    for n, delta in enumerate(changes, 1):
        request = request | delta
        actor = owners[next(iter(delta))] if delta else "origin"
        row = execute(gate, steps, review, "order", n, request, owners, actor)
        decision = row["outputs"]["policy"]
        status, count = observe(folder, row["key"], row.get("payload", {}))
        assert status == ("delivered" if decision["permit"] else "absent")
        events.append(dict(revision=n, state=row["state"], ran=row["ran"], writes=count,
                           cents=decision["input"].get("cents"), cap=request["cap"],
                           permit=decision["permit"], choice_digest=decision["choice_digest"]))
    return dict(engine="OPA 1.23.3", binary_sha256=BINARY_SHA256, policy_sha256=POLICY_SHA256,
                events=events)
