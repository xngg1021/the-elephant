"""Pinned public metadata. Inputs are data, never Python, build files or proof scripts."""
from hashlib import sha256
import re

import claim_catalog
from boundary import digest

PINS = {
    "MITNC.txt": "2090f6c6012b88de074e5c60de0a0fcd54bccae4b6250be747ebe0e90c9dfb71",
    "math-README.md": claim_catalog.README, "catalog.yaml": claim_catalog.CATALOGUE,
    "google-before.md": "f441fecfa082e97215627ac860ddbaf2d0442a12f2e567efda47c06fd5c8d232",
    "google-after.md": "62b03566e963d57521696a9960cda9825028321811d3054ff59cbe7658ac05a7",
    "statements.tree": "3e44448e886d63cf849fe7fd46d9f231ec758edaf725d2257df4af9d092d7f37",
    "original.tree": "6bc8f60b421c6d2d6d4a824528ac08da847f0b2898b7343c106be44779a6472d",
    "tarballs.sha256": "1447670f881c1cb075c5da4f545f40a0753f0478b7b35a2c2dce82d7e9f7248d",
}


def read(folder, name):
    data = (folder / name).read_bytes()
    if sha256(data).hexdigest() != PINS[name]:
        raise ValueError("snapshot drift " + name)
    return data.decode()


def revision(before, after):
    first, second = before.splitlines(), after.splitlines()
    changed = [i for i, (a, b) in enumerate(zip(first, second, strict=True), 1) if a != b]
    warned = ["not be read as claims of errors" in first[14].replace("**", ""),
              "not claims of errors" in second[14].replace("**", "")]
    if not all(warned) or changed != [9, 11, 15, 18]:
        raise ValueError("unexpected edition contrast")
    return dict(changed_lines=changed, explicit_warning_both=True, note_line=15,
                narrower_heading=second[8].startswith("## Formalization Accuracy"),
                affected_paper_count=None)


def archive(statements, originals, manifest):
    def names(text):
        rows = [line.split("\t", 1) for line in text.splitlines()]
        if not all(re.fullmatch("100644 blob [0-9a-f]{40}", obj) for obj, name in rows):
            raise ValueError("not a regular file")
        return [name for obj, name in rows]

    ids = [n for n in names(statements) if n.endswith(".lean")]
    bundles = [n for n in names(originals) if n.endswith(".tar.gz")]
    pairs = [line.split("  ", 1) for line in manifest.splitlines()]
    if (len(ids) != len(set(ids)) or not bundles or len(set(bundles)) != len(bundles)
            or sorted(bundles) != sorted(n for sha, n in pairs)
            or not all(re.fullmatch("[0-9a-f]{64}", sha) for sha, n in pairs)):
        raise ValueError("incomplete inventory")
    return dict(statements=len(ids), archives=len(bundles), listed_digests=len(pairs),
                archive_bytes_verified=False, proofs_checked=0, corporate_attribution="unverified")


def load(folder):
    def case(names, analyze):
        docs = [read(folder, n) for n in names]
        sources = [PINS[n] for n in names]
        return dict(sources=sources, source_sha256=sources[0] if len(names) == 1 else digest(sources),
                    facts=analyze(*docs))

    return {
        "mitnc": case(["MITNC.txt"], lambda text: dict(bytes=len(text.encode()))),
        "catalog": case(["math-README.md", "catalog.yaml"], claim_catalog.run),
        "revision": case(["google-before.md", "google-after.md"], revision),
        "archive": case(["statements.tree", "original.tree", "tarballs.sha256"], archive),
    }
