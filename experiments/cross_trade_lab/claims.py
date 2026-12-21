"""Offline, four-case evidence and handoff experiment. Run in the pinned sidecar."""
import argparse
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys

from run import frozen, isolate
from boundary import digest, encode, save
import claim_inputs as inputs
import claim_release as release


def require(ok, why):
    if not ok:
        raise ValueError(why)


def rebuild(folder, output, checking):
    """Re-derive expected questions from code, never trust a packet's own question."""
    import claim_logic as logic
    import claim_readings as readings
    from logos_engine import portable_receipts

    cases = inputs.load(folder)
    cure = logic.cure()
    extras = readings.run(inputs.read(folder, "MITNC.txt"))
    packet_file = output / "logos.json"
    saved = json.loads(packet_file.read_bytes()) if checking else None
    if checking:
        require(isinstance(saved, dict), "missing packet map")
    report = logic.bridge(saved)
    packets = report.pop("packets")
    verdicts = report["verdicts"]
    report.update(dmn=cure, reconstructed=extras)
    if checking:
        require((output / "logic.json").read_bytes() == encode(report).encode(), "changed findings")
    else:
        save(packet_file, encode(packets))
        save(output / "logic.json", encode(report))
    require(packets["posted"]["sha256"] ==
            "b4717ef9651d264594116a5ca829b459580a0e48a2da31ca08b76103739bf1aa", "posted packet drift")
    for query, packet in (("no_bridge", packets["posted"]),
                          ("posted", dict(packets["posted"], sha256="0"*64))):
        try:
            portable_receipts.verify(logic.questions()[query], packet)
        except ValueError:
            continue
        raise ValueError("changed evidence accepted")

    cases["mitnc"]["facts"].update(dmn=cure, terms=extras["terms"],
                                   scope=extras["scope"]["status"], readings=extras["readings"]["verdict"])
    for case_id, result in cases.items():
        facts = result.pop("facts")
        tag = "posted" if case_id == "mitnc" else case_id
        if case_id == "mitnc":
            observation = "The three-rule DMN table leaves %d integer rows unmatched." % cure["unmatched_integer_rows"]
            claim = "In the posted seven-premise model with the transmission bridge, license retention is refuted."
        elif case_id == "catalog":
            require(facts["review"] == "unchecked" and facts["paper_status_labels"] == 0, "catalog")
            observation = "There is one project status and no individual status on %d sources." % facts["sources"]
            claim = "Assigning that status to every listed paper needs a propagation rule."
        elif case_id == "revision":
            require(facts["explicit_warning_both"], "revision")
            observation = "Both editions of the note distinguish translation difficulties from source errors."
            claim = "A reported translation difficulty alone does not entail a confirmed source error."
        else:
            observation = "The archive lists %d statement files and %d archives." % (facts["statements"], facts["archives"])
            claim = "A list of statements alone does not entail proof verification for every entry."
        result.update(observation=observation, claim=claim, witness=facts,
                      verdict=verdicts[tag], receipt_sha256=packets[tag]["sha256"])
    return cases


def audit(folder, output, checking):
    import claim_ledger as ark

    cases = rebuild(folder, output, checking)
    assembled = []
    for name, summary in cases.items():
        ledger = output / name
        if checking:
            record = ark.verify(ledger, name, summary)
            full = json.loads((ledger / "validation.json").read_bytes())
            require(encode(record) == encode({k: v for k, v in full.items() if k != "decision_controls"}),
                    "ledger readback drift")
        else:
            record = ark.run(ledger, name, summary)
            save(ledger / "validation.json", encode(record))
        assembled.append(release.manifest(summary, record))
    return assembled


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    isolate()
    src, out = args.inputs.resolve(), args.out.resolve()
    require(not out.is_relative_to(Path(__file__).resolve().parents[2]), "use a fresh external output path")
    require(not sys.flags.optimize, "assertions disabled")
    for line in Path(__file__).with_name("sidecar.lock").read_text().splitlines():
        package, wanted = line.split()[0].split("==")
        require(version(package) == wanted, "unexpected version: " + package)
    lock = frozen()
    if args.verify:
        print(encode(audit(src, out, True)))
        return
    out.mkdir(parents=True)
    proposed = audit(src, out, False)
    reply = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), "--inputs",
                                     str(src), "--out", str(out), "--verify"], timeout=120)
    reviewed = json.loads(reply)
    require(encode(reviewed) == encode(proposed), "independent readback mismatch")
    save(out / "manifests.json", encode(reviewed))
    results = release.run(out / "trials", reviewed)
    save(out / "observations.json", encode(results))
    require(frozen() == lock, "freeze drift")
    print(encode(dict(freeze=lock, manifest=digest(reviewed), cases=len(results),
                      modes=release.MODES, trials=release.TRIALS)))


if __name__ == "__main__":
    main()
