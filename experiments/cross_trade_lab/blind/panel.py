"""Capture both independent outputs before revealing any scoring key."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from inventory import catalog, check

HERE = Path(__file__).resolve().parent
ROLES = ("sender", "receiver")
KEYS = ("studies/index.json", "licenses/index.json", "main-license-key.json",
        "scan-key.json", "version-key.json", "oracle/index.json")
CODE = ("sender.py", "receiver.py", "inventory.py", "panel.py", "PROTOCOL.md")
FLAGS = {"research": "limitation revision evaluation data".split(),
         "license": "notice source network patent noncommercial restriction exception trademark copyleft".split()}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pack(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    with path.open("xb") as stream:
        stream.write(pack(value) + b"\n")


def atoms(row):
    return {k + "/" + v for k in ("refs", "flags") for v in row[k]}


def validate(data, kind):
    check(type(data) is dict and sorted(data) == ["flags", "refs"], "invalid response")
    for key, values in data.items():
        check(type(values) is list and all(type(v) is str and v for v in values)
              and values == sorted(set(values)), "invalid " + key)
    check(set(data["flags"]) <= set(FLAGS[kind]), "unsupported flag")
    return data


def documents(root):
    yield from catalog(root)
    for section in ("studies", "licenses"):
        for obj in read(root / section / "index.json"):
            body = (root / section / (obj["id"] + ".txt")).read_bytes()
            check(sha(body) == obj["sha256"], "source drift " + obj["id"])
            meta = {k: obj[k] for k in ("kind", "id", "project", "repo", "path", "commit", "date")}
            yield dict(meta, cohort=section), body
    for obj in read(root / "oracle/index.json"):
        yield dict(kind=obj["kind"], id=obj["id"], cohort="challenge"), obj["text"].encode()


def inputs(root):
    inventory, texts = {}, {}
    for meta, body in documents(root):
        name = meta["id"]
        check(name not in inventory, "duplicate id")
        content = body.decode("utf-8")
        inventory[name] = dict(meta, sha256=sha(body), size=len(body), usable=bool(content.strip()))
        if content.strip():
            texts[name] = dict(kind=meta["kind"], text=content)
    seal = dict(files={p: sha((HERE / p).read_bytes()) for p in CODE},
                keys={p: sha((root / p).read_bytes()) for p in KEYS},
                inventory=sha(pack(inventory)))
    return inventory, texts, seal


CHILD = """
import json, runpy, sys
extract = runpy.run_path("parser.py")["extract"]
for line in sys.stdin.buffer:
    x = json.loads(line)
    print(json.dumps(extract(x["text"], x["kind"]), allow_nan=False))
"""


def run(role, texts):
    check(role in ROLES, "unknown parser")
    order = sorted(texts, key=lambda x: sha(x.encode()), reverse=role == "receiver")
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(HERE / (role + ".py"), Path(tmp) / "parser.py")
        reply = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD],
                               input=b"".join(pack(texts[x]) + b"\n" for x in order),
                               cwd=tmp, stdout=subprocess.PIPE, check=True, timeout=300)
    rows = reply.stdout.splitlines()
    check(len(rows) == len(order), "response count")
    return {x: validate(json.loads(line), texts[x]["kind"]) for x, line in zip(order, rows)}


def capture(root, out):
    inventory, texts, seal = inputs(root)
    out.mkdir(parents=True)
    write(out / "inventory.json", inventory)
    write(out / "freeze.json", seal)
    paths = {}
    for name in ROLES:
        path = out / (name + ".json")
        write(path, run(name, texts))
        paths[name] = sha(path.read_bytes())
    check(inputs(root)[2] == seal, "changed during extraction")
    write(out / "sealed.json", dict(freeze=sha(pack(seal)), outputs=paths))
    return paths


def load(root, out):
    inventory, texts, seal = inputs(root)
    check(read(out / "inventory.json") == inventory and read(out / "freeze.json") == seal, "input drift")
    sealed = read(out / "sealed.json")
    check(sealed["freeze"] == sha(pack(seal)), "freeze drift")
    predictions = {}
    for name in ROLES:
        raw = (out / (name + ".json")).read_bytes()
        check(sha(raw) == sealed["outputs"][name], "output drift")
        predictions[name] = json.loads(raw)
        check(predictions[name].keys() == texts.keys(), "coverage drift")
        for key, prediction in predictions[name].items():
            validate(prediction, texts[key]["kind"])
    return inventory, predictions


def labels(root):
    result = {}
    for path, group in zip(KEYS, ("research", "special", "major", "spot", None, "synthetic")):
        if not group:
            continue
        for row in read(root / path):
            name = ("spdx-" if group == "major" else "") + row["id"]
            check(name not in result, "duplicate key")
            result[name] = (group, atoms(row))
    return result


if __name__ == "__main__":
    print(capture(*(Path(s).resolve() for s in sys.argv[1:])))
