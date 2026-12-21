"""Read only source data from two pinned GitHub tar archives. No network or extraction to disk."""
import hashlib
import json
import tarfile

SPDX = "31ba1a50e5397e00a304dbadc76531740e89ee48"
SCAN = "5c8c4c5b599bfe84c1b175504ac42602224ca7b1"
PINS = {SPDX: {"json": "efca2e7a255a8bf7a0c13ac340436b241ba14714",
               "text": "39e0f8ae9c0d72b911c7a113c1896f5eb0f1b74f"},
        SCAN: {"docs": "b89fc62331285f781acb52313182f03a348a6065"}}


def check(valid, label):
    if not valid:
        raise ValueError(label)


def git_id(kind, data):
    return hashlib.sha1(kind + b" " + str(len(data)).encode() + b"\0" + data).digest()


def tree(entries):
    content = []
    for name, item in entries.items():
        directory = isinstance(item, dict)
        mode, sha = (b"40000", tree(item)) if directory else item
        content.append((name + (b"/" if directory else b""), mode + b" " + name + b"\0" + sha))
    return git_id(b"tree", b"".join(line for _, line in sorted(content)))


def read_archive(path, commit):
    roots, subset = {}, {}
    with tarfile.open(path, "r:gz") as archive:
        check(archive.pax_headers.get("comment") == commit, "unrecognized snapshot")
        for entry in archive:
            rel = entry.name.partition("/")[2]
            if entry.isdir() or rel.partition("/")[0] not in PINS[commit]:
                continue
            check(entry.isfile(), "unexpected member")
            data = archive.extractfile(entry).read()
            *parts, name = rel.encode().split(b"/")
            parent = roots
            for part in parts:
                parent = parent.setdefault(part, {})
            check(name not in parent, "duplicate file")
            parent[name] = (b"100755" if entry.mode & 0o111 else b"100644", git_id(b"blob", data))
            if rel.startswith("text/") or rel in ("json/licenses.json", "json/exceptions.json") or (
                    rel.startswith("docs/") and rel.endswith(".json")):
                subset[rel] = data
    for directory, expected in PINS[commit].items():
        check(tree(roots[directory.encode()]).hex() == expected, "subtree mismatch " + directory)
    return subset


def catalog(root):
    spdx = read_archive(root / "spdx.tgz", SPDX)
    for part, field in (("licenses", "licenseId"), ("exceptions", "licenseExceptionId")):
        index = json.loads(spdx["json/" + part + ".json"])
        for row in index[part]:
            name = row[field]
            path = "text/" + name + ".txt"
            if path not in spdx and row["isDeprecatedLicenseId"]:
                path = "text/deprecated_" + name + ".txt"
            yield dict(id="spdx-" + name, kind="license", cohort="spdx-" + part,
                       repo="spdx/license-list-data", path=path, commit=SPDX,
                       osi=row.get("isOsiApproved", False), deprecated=row["isDeprecatedLicenseId"]), spdx[path]
    scan = read_archive(root / "scan.tgz", SCAN)
    listed = {r["license_key"] for r in json.loads(scan.pop("docs/index.json"))}
    for path, raw in sorted(scan.items()):
        obj = json.loads(raw)
        name = obj["key"]
        check(path == "docs/" + name + ".json", "key mismatch")
        yield dict(id="scan-" + name, kind="license", cohort="scan", repo="aboutcode-org/scancode-licensedb",
                   path=path, commit=SCAN, category=obj["category"], indexed=name in listed,
                   exception=obj.get("is_exception", False), deprecated=obj.get("is_deprecated", False),
                   spdx=obj.get("spdx_license_key")), obj.get("text", "").encode()
        listed.discard(name)
    check(not listed, "index entry without a record")
