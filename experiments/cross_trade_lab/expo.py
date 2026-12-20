"""One touring exhibition: build, book, receive, print, authorize and hand off."""
from pathlib import Path
import json
import subprocess
import sys

from lxml import etree

import building
import edition
import fair
import policy
import routing
import warehouse
from boundary import digest, encode, observe
from flow import execute, latest
from symmetry import AllSourcesGate


# A tiny local message contract, not a carrier or customs specification.
SCHEMA = etree.XMLSchema(etree.XML(b"""
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
  <xs:element name="shipment">
    <xs:complexType>
      <xs:attribute name="pieces" type="xs:positiveInteger" use="required"/>
    </xs:complexType>
  </xs:element>
</xs:schema>"""))


def parse(view):
    raw = view["manifest"]
    if not isinstance(raw, str) or len(raw) > 512 or "<!" in raw:
        return dict(ok=False, reason="XML")
    try:
        doc = etree.fromstring(raw.encode(), etree.XMLParser(resolve_entities=False, no_network=True))
        SCHEMA.assertValid(doc)
        return dict(ok=True, pieces=int(doc.attrib["pieces"]))
    except (etree.XMLSyntaxError, etree.DocumentInvalid, ValueError):
        return dict(ok=False, reason="XML")


def arrival(v):
    count = v["shipment"]["pieces"]
    if len(v["queue"]["ends_h"]) != count:
        return dict(ok=False, reason="COUNT")
    at = v["dispatch"]["clear_h"] + v["route"]["cost"]
    start = next(p["prep"][0] for p in v["schedule"]["rows"] if p["id"] == v["choice"]["id"])
    if at > start:
        return dict(ok=False, reason="LATE_ARRIVAL", at=at)
    return dict(ok=True, at=at, pieces=count, staging=v["dispatch"]["stage_cm"])


def permit(binary, view):
    data = dict(cents=view["purchase"]["cents"] + view["choice"]["cents"], cap=view["cap"])
    decision = policy.evaluate(binary, data)
    result = dict(ok=decision, **data, rules=policy.POLICY_SHA256, engine=policy.BINARY_SHA256)
    if not decision:
        result["reason"] = "DENY"
    return result


def handoff(v):
    return dict(ok=True, booth=v["choice"]["id"], cents=v["permit"]["cents"],
                packs=v["purchase"]["packs"], page=v["page"]["file"],
                arrival=v["arrival"]["at"], pieces=v["arrival"]["pieces"],
                biography=digest(v["proof"]["text"]), itinerary=v["route"]["path"])


def steps(root, binary):
    def compose(view):
        checked = dict(proof=view["translation"], preflight=view["layout"])
        page = edition.put(root / "merged", edition.render(root, checked), ".png")
        return dict(ok=True, file=page)

    construction = building.steps(root)[:2] + [
        ("purchase", "buyer", ("takeoff", "pack_litres", "unit_cents", "materials_cap"),
         lambda v: building.purchase(v | {"budget": v["materials_cap"]}))]
    return fair.STEPS + construction + warehouse.STEPS + [
        ("route", "carrier", ("roads", "closed"), routing.route),
        ("shipment", "receiving", ("manifest",), parse),
        ("arrival", "coordinator", ("shipment", "queue", "dispatch", "route", "choice", "schedule"), arrival),
        ("translation", "translator", ("catalog",), lambda v: edition.proof(root, v)),
        ("layout", "printer", ("art",), lambda v: edition.preflight(root, v)),
        ("page", "compositor", ("translation", "layout"), compose),
        ("permit", "controller", ("purchase", "choice", "cap"), lambda v: permit(binary, v)),
        ("handoff", "dispatcher", ("choice", "permit", "purchase", "page", "arrival", "proof", "route"), handoff)]


def review(root, req, out):
    """Reopen artifacts. Check counts, total and the fixed three-node route independently."""
    def subset(*keys):
        return {key: out[key] for key in keys}
    try:
        if not fair.review(req, out):
            return False
        if not warehouse.review(req, subset("queue", "measure", "dispatch")):
            return False
        if not building.review(root, req | {"budget": req["materials_cap"]},
                               subset("model", "takeoff", "purchase")):
            return False
        if not edition.review(root, req, dict(proof=out["translation"], preflight=out["layout"],
                                               merge=out["page"])):
            return False
        offered = {(a, b): cost for a, b, cost in req["roads"] if [a, b] not in req["closed"]}
        candidates = [["dock", "gate", "hall"], ["dock", "hall"]]
        travel, itinerary = min((sum(offered[p] for p in zip(path, path[1:])), path)
                                for path in candidates if all(p in offered for p in zip(path, path[1:])))
        count = len(req["hours"])
        at = sum(req["hours"]) + travel
        amount = out["purchase"]["packs"] * req["unit_cents"] + out["choice"]["cents"]
        if (at > 9 or type(req["cap"]) is not int or amount > req["cap"]
                or parse(req) != dict(ok=True, pieces=count)):
            return False
        expected = dict(
            shipment=dict(ok=True, pieces=count),
            route=dict(ok=True, cost=travel, path=itinerary),
            arrival=dict(ok=True, at=at, pieces=count, staging=out["dispatch"]["stage_cm"]),
            permit=dict(ok=True, cents=amount, cap=req["cap"], rules=policy.POLICY_SHA256,
                        engine=policy.BINARY_SHA256),
            handoff=dict(ok=True, booth=out["choice"]["id"], cents=amount, packs=out["purchase"]["packs"],
                         page=out["page"]["file"], arrival=at, pieces=count,
                         biography=digest(req["bio"]), itinerary=itinerary))
        return encode(expected) == encode(subset(*expected))
    except (KeyError, ValueError, TypeError, IndexError, OSError):
        return False


def series(root):
    def catalog(translation):
        po = f'#, python-format\nmsgid "{edition.SOURCE}"\nmsgstr "{translation}"\n'
        return edition.put(root, po.encode(), ".po")
    material = building.request(root)
    material["materials_cap"] = material.pop("budget")
    pic = edition.png(edition.Image.new("RGB", tuple(edition.SIZE), "ivory"))
    valid = "<shipment pieces='3'/>"
    good = catalog(edition.GOOD)
    initial = fair.events()[0] | material | dict(
        manifest=valid, hours=[2, 2, 2], size=2, unit="m", stage_limit=400, cutoff=6,
        roads=[["dock", "gate", 1], ["gate", "hall", 1], ["dock", "hall", 5]], closed=[],
        catalog=good, art=edition.put(root, pic, ".png"), cap=87300)
    return initial, [{}, {"manifest": "<shipment/>"}, {"manifest": "<shipment pieces='2'/>"},
                     {"manifest": valid}, {"closed": [["gate", "hall"]]}, {"closed": []},
                     {"catalog": catalog("Par %(who)s")}, {"catalog": good},
                     {"file": building.fixture(root, omit=True)}, {"file": material["file"]},
                     {"unit": "s"}, {"unit": "m"}, {"cap": 87299}, {"cap": 87300},
                     {"bio": "The author studies public gardens."}]


OWNERS = dict(manifest="clerk", closed="carrier", catalog="editor", file="designer",
              unit="inspector", cap="controller", bio="author")


def issue(root, binary, revision, req, actor, returned=False):
    def count():
        return len(list((root / "sink").rglob("*.out")))
    before = count()
    row = execute(AllSourcesGate(root), steps(root, binary), lambda r, o: review(root, r, o),
                  "expo", revision, req, OWNERS, actor, returned=returned)
    state, files = observe(root, row["key"], row.get("payload", {}))
    sent = row["state"] in ("sent", "acknowledged")
    assert (state, files) == (("delivered", 1) if sent else ("absent", 0))
    outputs = row["outputs"]
    return dict(revision=revision, state=row["state"], ran=row["ran"], new_writes=count() - before,
                arrival=outputs.get("arrival", {}).get("at"), cents=outputs.get("permit", {}).get("cents"),
                product=digest(outputs))


def run(folder, binary):
    folder.mkdir(parents=True)
    req, changes = series(folder)
    events = []
    for rev, delta in enumerate(changes, 1):
        req = req | delta
        actor = OWNERS[next(iter(delta))] if delta else "origin"
        events.append(issue(folder, binary, rev, req, actor, rev == len(changes)))
    reply = subprocess.check_output([sys.executable, str(Path(__file__).resolve()), str(folder),
                                     str(binary)], timeout=45)
    events.extend(json.loads(reply))
    return dict(events=events, steps=len(steps(folder, binary)))


if __name__ == "__main__":
    root, binary = map(Path, sys.argv[1:])
    previous = latest(root / "expo")
    assert previous["state"] == "returned" and "approval" not in previous
    print(encode([issue(root, binary, previous["revision"], previous["request"], "next-shift")
                  for _ in range(2)]))
