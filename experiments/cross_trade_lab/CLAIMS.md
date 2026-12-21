# Frontier claim replay

## Protocol

Base 32119627a3c0c639df2e40e279034673048befd0. Work only on public bytes and
synthetic deliveries in fresh directories. Preserve FAMS and the frozen host.
The cases follow discussion 11, comments 20562785 and 20564542. Never execute
fetched material. Do not publish a claim or change project licensing.

1. Rebuild the posted MITNC model. Test the specified DMN gap against a total
   review-table control. Count integer inputs separately from legal scenarios.
   Expect REFUTED under the seven posted premises. Remove the bridge, then
   require knowledge and actual transmission separately. Check whether the
   original premises alone conflict. Keep reconstructed formulas explicit.
2. Identify the unit of each reported fraction in a second pinned catalogue.
   Avoid equating paper, result, verification file and entire project. Demand
   a counterexample if the headline entails less than a paper-level claim.
3. Verify each Logos packet against an independently rebuilt query. Change
   one premise, the packet, or the source. Register external results in a
   separate ARK ledger per case. Test whether a positive verdict is rejected
   automatically. Treat schema validity and semantic support separately.
4. After approval, withdraw primary or secondary evidence via another
   process. Compare stock FAMS, the previous all-source adapter, and a
   receiver that reconstructs required dependencies independently. Repeat
   with an omitted source, a different case and an unrelated revocation.
   Count files after fresh-process retries. Stop on incorrect controls,
   source drift, verification failure or writes outside the synthetic sink.

## Reproduce

Use the isolated Linux/Python 3.12 sidecar in [INTEGRATION.md](INTEGRATION.md).
Only the sidecar lock is required. No native ARK range change, Lean installation,
commercial endpoint, model access or industry wheels are needed. The case
runner installs the existing process network filter. Use an unprivileged
temporary worker without credentials or inherited network handles.

Prepare public inputs online first. The independent inventory comes from
GitHub repository ID 1499311671 at d4095ece07abc1a29b3b774a14932f72dc158b13.
Use the two directory trees at that commit. No archives are downloaded.
The original posts are [the proposal](https://github.com/c0wb0yp0tat0/the-elephant/discussions/11#discussioncomment-20562785)
and [the example](https://github.com/c0wb0yp0tat0/the-elephant/discussions/11#discussioncomment-20564542).
Input pins are enforced by claim_inputs.py, including the two tree listings
in Git ls-tree format. All files are read as data. Do not run code from them.

```sh
set -eu
lab=experiments/cross_trade_lab
d=$(mktemp -d)
python3.12 -m venv "$d/sidecar"
py="$d/sidecar/bin/python"
"$py" -m pip install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r "$lab/sidecar.lock"
"$py" -m pip check
mkdir "$d/in"
raw=https://raw.githubusercontent.com
curl -fsSL "$raw/the-shop/mitnc/c60939f0d38bcd3368c16680de33d2cf96adb87a/LICENSE" -o "$d/in/MITNC.txt"
m="$raw/openai/math/25d68c071b4859f800ddbe07a3d51f37830104d2"
curl -fsSL "$m/README.md" -o "$d/in/math-README.md"
curl -fsSL "$m/lean/formalization.yaml" -o "$d/in/catalog.yaml"
g="$raw/google-deepmind/formal-papers"
curl -fsSL "$g/642cfe616ff9cac7357068d0bb3f4043ef4a7be6/README.md" -o "$d/in/google-before.md"
curl -fsSL "$g/5f21eec9435764e68c48865fc2afdb2717764574/README.md" -o "$d/in/google-after.md"
"$py" -I - "$d/in" <<'PY'
import base64, json, pathlib, sys, urllib.request
out = pathlib.Path(sys.argv[1])
def api(path):
    with urllib.request.urlopen("https://api.github.com/repositories/1499311671/git/" + path, timeout=30) as r:
        return json.load(r)
root = api("trees/d4095ece07abc1a29b3b774a14932f72dc158b13")
for directory in ("statements", "original"):
    oid, = (t["sha"] for t in root["tree"] if t["path"] == directory)
    entries = api("trees/" + oid)
    if entries["truncated"]:
        raise ValueError("truncated tree")
    rows = "".join("{mode} {type} {sha}\t{path}\n".format(**item) for item in entries["tree"])
    (out / (directory + ".tree")).write_bytes(rows.encode())
    if directory == "original":
        blob, = (t["sha"] for t in entries["tree"] if t["path"] == "tarballs.sha256")
        (out / "tarballs.sha256").write_bytes(base64.b64decode(api("blobs/" + blob)["content"]))
PY
```

With the worker offline, run from the checkout root. The output path must be new.

```sh
"$py" "$lab/claims.py" --inputs "$d/in" --out "$d/run"
"$py" "$lab/claims.py" --inputs "$d/in" --out "$d/run" --verify > "$d/reviewed.json"
```

The second command checks inputs, findings and ledgers and prints re-derived
manifests. It does not send or rerun the delivery matrix. The 12 portable
packets alone can be verified without solver search, using the expected
questions in claim_logic.py. The full check also recalculates the DMN table,
term analysis, model comparison and consistency checks. Each case gets a
separate DB. Two external claims are linked to a data snapshot and the
decision is explicitly bound to it. Evidence files do not establish authorship.

## Findings for the pinned editions

- MITNC-1.0 is input, not the project license. The 5,168 bytes match the
  cited digest. Three capitalized labels plus a lowercase control definition
  are present. The five selected expressions trigger missing-definition
  diagnostics under an analyst-supplied glossary policy. This is not an
  exhaustive search. The posted three-rule DMN encoding leaves 701 of 2,928
  integer rows uncovered: 366 without notice and 335 after day 30. Without
  notice there is no natural date origin. These are synthetic rows, not
  distinct legal outcomes. Routing both regions to review closes the table.
- The seven published premises are consistent. The license-retention query
  under the posted bridge yields REFUTED, receipt
  b4717ef9651d264594116a5ca829b459580a0e48a2da31ca08b76103739bf1aa.
  Removing the bridge yields NOT_ENTAILED. Requiring actual transmission and
  knowledge separately makes both necessary in the guarded model. An explicit
  extra protected-use fact and its implication to retention produce a
  nine-formula subset-minimal conflict. This is a reconstruction. The
  published snippet does not supply that full core. The scope and proposed
  exception comparisons are independent encodings, not legal conclusions.
- The catalogue snapshot reports 756 manuscripts in 381 families and about
  42% of top-line results formalized. Its 203 source IDs, 299 declarations
  and one project-level unchecked label supply neither a top-line denominator
  nor a paper-level rate of unchecked items. Missing per-paper labels are
  unknown. A synthetic complete 6/25 mapping returns 24%.
- The two documentation editions differ at lines 9, 11, 15 and 18. Both
  already caution against attributing translation difficulties to the paper.
  The later heading narrows the scope. This comparison does not count errors.
- The independent archive has 41 statement file names and 14 archive names
  matched to 14 checksum entries. No archive bytes or proofs were checked.
  This inventory does not identify an official corporate announcement.
- The weak and stronger ARK decision labels both pass ordinary validation.
  A decision without a linked artifact has structure-only coverage. Linked
  validation verifies the payload. Neither option decides the scope question.
  Strict provenance rejects the external-only graph, even with a changed
  display label. The experiment explicitly chooses inconclusive.

## What the host adds

An independent process reopens the recorded ARK graphs and decisions, checks
the actual Logos packets against freshly constructed questions and rebuilds
the per-case required list. The receiver checks the key and typed payload
in every arm. The bound arms additionally require the exact ordered list.
The observer counts files independently. Each test uses a new directory.
The sender sees a withdrawal after initial permission and before the write,
except where incomplete or changed input stops before permission. Retiring a
piece of evidence is a synthetic operations event, not revocation of a license.

| Sender | Normal or unrelated written | Retired primary written | Retired receipt written | Omitted receipt written | Changed verdict written |
|---|---:|---:|---:|---:|---:|
| Stock single-parent FAMS | 8/8 | 0/4 | 4/4 | 4/4 | 0/4 |
| Prior all-listed adapter | 8/8 | 0/4 | 0/4 | 4/4 | 0/4 |
| Receiver-bound + FAMS | 8/8 | 0/4 | 0/4 | 0/4 | 0/4 |
| Receiver-bound host without FAMS | 8/8 | 4/4 | 4/4 | 0/4 | 0/4 |

The last arm retains the receiver checks and local reconciliation but has
no access to FAMS authority events. Omissions are rejected before dispatch.
Stock writes have no host reconciliation. Control counts describe these
fixed interventions only. The host authors the list of required source
kinds. If both sides share the same wrong mapping, agreement is insufficient.
This harness assumes trusted local inputs, code, reviewer and filesystem.
It does not model hostile substitution of the reviewer or distributed writes.
