"""IFC4 wall delivery, mesh takeoff and whole-pack purchase. Synthetic metre units."""
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from math import isclose
from pathlib import Path
import re

import ifcopenshell as ifc
from ifcopenshell import geom
from ifcopenshell.util.shape import get_volume

from boundary import Gate, encode, observe
from flow import execute

IDS = [f"{n:022d}" for n in (1, 2)]


def fixture(root, length=4.0, omit=False):
    model = ifc.file(schema="IFC4")
    model.header.file_name.time_stamp = "2000-01-01T00:00:00"
    add = model.create_entity

    def axis(x):
        return add("IfcAxis2Placement3D", Location=add("IfcCartesianPoint", Coordinates=(x, 0., 0.)))

    context = add("IfcGeometricRepresentationContext", ContextType="Model",
                  CoordinateSpaceDimension=3, WorldCoordinateSystem=axis(0.))
    metre = add("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE")
    add("IfcProject", GlobalId=f"{3:022d}", Name="Test hall", RepresentationContexts=[context],
        UnitsInContext=add("IfcUnitAssignment", Units=[metre]))
    for i, (name, span) in enumerate([("East", length), ("West", 5.)]):
        if omit and i == 1:
            continue
        profile = add("IfcRectangleProfileDef", ProfileType="AREA", XDim=span, YDim=0.2)
        solid = add("IfcExtrudedAreaSolid", SweptArea=profile, Position=axis(0.),
                    ExtrudedDirection=add("IfcDirection", DirectionRatios=(0., 0., 1.)), Depth=3.)
        shape = add("IfcShapeRepresentation", ContextOfItems=context, RepresentationIdentifier="Body",
                    RepresentationType="SweptSolid", Items=[solid])
        add("IfcWall", GlobalId=IDS[i], Name=name,
            ObjectPlacement=add("IfcLocalPlacement", RelativePlacement=axis(i * 10.)),
            Representation=add("IfcProductDefinitionShape", Representations=[shape]))
    data = model.to_string().encode()
    name = sha256(data).hexdigest() + ".ifc"
    (root / name).write_bytes(data)
    return name


def reopen(root, name):
    if not re.fullmatch(r"[0-9a-f]{64}\.ifc", name):
        raise ValueError("invalid artifact ID")
    path = root / name
    if sha256(path.read_bytes()).hexdigest() != name[:-4]:
        raise ValueError("model drift")
    model = ifc.open(str(path))
    project, = model.by_type("IfcProject")
    unit, = project.UnitsInContext.Units
    if model.schema != "IFC4" or unit.Name != "METRE" or unit.Prefix is not None:
        raise ValueError("expected an IFC4 metre fixture")
    return model


def inspect(root, view):
    model = reopen(root, view["file"])
    walls = sorted(model.by_type("IfcWall"), key=lambda wall: wall.GlobalId)
    ids = [w.GlobalId for w in walls]
    missing = sorted(set(view["required"]) - set(ids))
    if missing or ids != sorted(view["required"]):
        return dict(ok=False, reason="MISSING_WALL" if missing else "INVENTORY", missing=missing, ids=ids)
    return dict(ok=True, file=view["file"], walls=[[w.GlobalId, w.Name] for w in walls])


def takeoff(root, view):
    packet = view["model"]
    model = reopen(root, packet["file"])
    volumes = []
    for guid, _ in packet["walls"]:
        element = geom.create_shape(geom.settings(), model.by_guid(guid))
        litres = get_volume(element.geometry) * 1000
        if litres <= 0 or not isclose(litres, round(litres), abs_tol=1e-6, rel_tol=0):
            return dict(ok=False, reason="QUANTITY")
        volumes.append([guid, round(litres)])
    return dict(ok=True, quantities=volumes, litres=sum(n for _, n in volumes))


def purchase(view):
    size, price, budget = (view[k] for k in ("pack_litres", "unit_cents", "budget"))
    if any(type(n) is not int or n <= 0 for n in (size, price, budget)):
        return dict(ok=False, reason="TERMS")
    packs = (view["takeoff"]["litres"] + size - 1) // size
    if packs * price > budget:
        return dict(ok=False, reason="BUDGET", packs=packs, cents=packs * price)
    return dict(ok=True, packs=packs, cents=packs * price)


def review(root, request, out):
    """Recalculate from the fixture's rectangular solids, independently of the mesh."""
    try:
        model = reopen(root, request["file"])
        walls = sorted(model.by_type("IfcWall"), key=lambda wall: wall.GlobalId)
        if [w.GlobalId for w in walls] != sorted(request["required"]):
            return False
        quantities = []
        for wall in walls:
            body, = wall.Representation.Representations
            solid, = body.Items
            profile = solid.SweptArea
            if (not solid.is_a("IfcExtrudedAreaSolid") or not profile.is_a("IfcRectangleProfileDef")
                    or solid.ExtrudedDirection.DirectionRatios != (0., 0., 1.)):
                return False
            x, y, z = (Decimal(str(n)) for n in (profile.XDim, profile.YDim, solid.Depth))
            volume = x * y * z * 1000
            if volume != int(volume) or volume <= 0:
                return False
            quantities.append([wall.GlobalId, int(volume)])
        total = sum(row[1] for row in quantities)
        packs, remainder = divmod(total, request["pack_litres"])
        packs += bool(remainder)
        cost = packs * request["unit_cents"]
        expected = dict(model=dict(ok=True, file=request["file"], walls=[[w.GlobalId, w.Name] for w in walls]),
                        takeoff=dict(ok=True, quantities=quantities, litres=total),
                        purchase=dict(ok=True, packs=packs, cents=cost))
        return cost <= request["budget"] and encode(expected) == encode(out)
    except (KeyError, ValueError, TypeError, OSError, AttributeError, RuntimeError, ArithmeticError):
        return False


def request(root, *, length=4.0, omit=False, budget=47300):
    return dict(file=fixture(root, length=length, omit=omit), required=list(IDS),
                pack_litres=250, unit_cents=2150, budget=budget)


def steps(root):
    return [("model", "checker", ("file", "required"), lambda v: inspect(root, v)),
            ("takeoff", "surveyor", ("model",), lambda v: takeoff(root, v)),
            ("purchase", "buyer", ("takeoff", "pack_litres", "unit_cents", "budget"), purchase)]


def run(folder: Path, arm="C"):
    folder.mkdir(parents=True)
    original = request(folder)
    changes = [original, request(folder, omit=True), original, original | {"budget": 47299},
               original | {"budget": 50000}, request(folder, length=4.5, budget=50000)]
    events = []
    for rev, req in enumerate(changes, 1):
        row = execute(Gate(folder, arm), steps(folder), lambda r, o: review(folder, r, o), "building",
                      rev, req, {"file": "designer", "budget": "budgeter"},
                      "budgeter" if rev in (4, 5) else "designer")
        out = row["outputs"]
        status, count = observe(folder, row["key"], row.get("payload", {}))
        assert status == ("delivered" if row["state"] == "sent" else "absent")
        events.append(dict(revision=rev, state=row["state"], ran=row["ran"], writes=count,
                           missing=out["model"].get("missing", []), litres=out.get("takeoff", {}).get("litres"),
                           packs=out.get("purchase", {}).get("packs"), cents=out.get("purchase", {}).get("cents")))
    return dict(versions={"ifcopenshell": version("ifcopenshell")}, events=events)
