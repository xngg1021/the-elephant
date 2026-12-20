"""Synthetic book fair. Hours are absolute, money is in integer cents."""
from copy import deepcopy
import json
from random import Random
from threading import local
from time import monotonic

import duckdb
from ortools.sat.python import cp_model
from shapely import box


def events():
    order = dict(venue=[0, 0, 10, 5], blocked=None, deadline=12, budget=50000,
                 booths={"A": [1, 1, 4, 4], "B": [6, 1, 9, 4]}, install={"A": 1, "B": 2},
                 quotes=[dict(id="A", cents=20000, unit="cent"), dict(id="B", cents=26000, unit="cent")],
                 rate=10000, bio="The author writes about city gardens.")
    changes = [{}, {"blocked": [0, 0, 5, 5]}, {"budget": 60000}, {"deadline": 11}, {"deadline": 12}]
    history = []
    for change in changes:
        order.update(change)
        history.append(deepcopy(order))
    return history


def sample(i):
    """Vary geometry, identities, order, feasibility, and prices independently."""
    rng = Random(7543 + i)
    left, right = sorted(rng.sample("CDEFGHIJKLMNOPQRSTUVWXY", 2), reverse=bool(i % 2))
    split = rng.randint(4, 10)
    width = split + rng.randint(4, 10)
    booths = [(left, [0, 0, split, 4]), (right, [split, 1, width, 5])]
    quotes = [dict(id=k, cents=rng.randrange(7000, 35000), unit="cent") for k, _ in booths]
    rng.shuffle(quotes)
    if i % 4 < 2:
        booths.reverse()
    return dict(venue=[0, 0, width, 5], booths=dict(booths), quotes=quotes,
                blocked=[None, [0, 0, split, 5], [split, 0, width, 5]][i % 3],
                install={left: rng.randint(1, 3), right: rng.randint(1, 3)},
                deadline=rng.randint(11, 13), rate=rng.randrange(5000, 15000),
                budget=rng.randint(20000, 90000), bio="The author collects maps.")


def space(view):
    hall = box(*view["venue"])
    ban = None if view["blocked"] is None else box(*view["blocked"])
    available = hall if ban is None else hall.difference(ban)
    rows = []
    for key, coords in sorted(view["booths"].items()):
        booth = box(*coords)
        inside = bool(hall.covers(booth))
        conflict = 0.0 if ban is None else booth.intersection(ban).area
        rows.append(dict(id=key, inside=inside, conflict=conflict, legal=inside and conflict == 0))
    result = dict(rows=rows, usable=available.area)
    if not any(row["legal"] for row in rows):
        return dict(result, ok=False, reason="NO_SPACE")
    return dict(result, ok=True)


def schedule(view, limit=2.0):
    rows = []
    deadline = view["deadline"]
    for row in view["space"]["rows"]:
        if not row["legal"]:
            continue
        key = row["id"]
        duration = view["install"][key]
        model = cp_model.CpModel()
        prep = model.new_int_var(9, 24, "prepare")
        start = model.new_int_var(9, 24, "install")
        model.add_no_overlap([model.new_fixed_size_interval_var(prep, 1, "setup"),
                              model.new_fixed_size_interval_var(start, duration, "build")])
        model.add(prep + 1 <= start)
        model.add(start + duration <= deadline)
        model.minimize(start + duration)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.max_time_in_seconds = limit
        try:
            started = monotonic()
            status = solver.solve(model)
        except RuntimeError:
            return dict(ok=False, reason="ERROR", rows=rows, failed=key)
        plan = dict(id=key, status=solver.status_name(status))
        rows.append(plan)
        if status == cp_model.INFEASIBLE:
            plan.update(deadline=deadline, earliest=10 + duration)
            continue
        if status != cp_model.OPTIMAL:
            # UNKNOWN by itself does not establish that a deadline was hit.
            timed_out = status == cp_model.UNKNOWN and monotonic() - started >= limit
            return dict(ok=False, reason="TIMEOUT" if timed_out else plan["status"], rows=rows)
        p, s = solver.value(prep), solver.value(start)
        plan.update(prep=[p, p + 1], install=[s, s + duration], finish=s + duration)
    if not any(p["status"] == "OPTIMAL" for p in rows):
        return dict(ok=False, rows=rows, reason="INFEASIBLE",
                    detail="Extend the deadline or reduce installation time.")
    return dict(ok=True, rows=rows)


# Reuse one empty in-memory engine per worker. No tables or order state persist.
_worker = local()
_BILL = """
WITH tasks AS (
  SELECT unnest(?::STRUCT(id VARCHAR, prep INTEGER[], install INTEGER[], finish INTEGER)[], recursive:=true)
), offers AS (
  SELECT unnest(?::STRUCT(id VARCHAR, unit VARCHAR, cents BIGINT)[], recursive:=true)
), labor AS (
  SELECT id, finish, prep[2]-prep[1]+install[2]-install[1] AS hours FROM tasks
)
SELECT id, finish, hours, count(offers.id), min(unit), min(cents), min(cents) + hours * ?
FROM labor LEFT JOIN offers USING (id)
GROUP BY id, finish, hours ORDER BY id
"""


def cost(view):
    offers, rate = view["quotes"], view["rate"]
    if type(rate) is not int or rate < 0 or any(
            type(q.get("cents")) is not int or q["cents"] < 0 for q in offers):
        return dict(ok=False, reason="AMOUNT")
    if any(not isinstance(q.get("id"), str) or not q["id"] for q in offers):
        return dict(ok=False, reason="MISSING")
    if any(q.get("unit") != "cent" for q in offers):
        return dict(ok=False, reason="UNIT")
    tasks = [{k: p[k] for k in ("id", "prep", "install", "finish")}
             for p in view["schedule"]["rows"] if p["status"] == "OPTIMAL"]
    if not hasattr(_worker, "db"):
        _worker.db = duckdb.connect(":memory:", config={"threads": 1, "enable_external_access": False})
    rows = []
    for key, end, hours, n, unit, rent, total in _worker.db.execute(_BILL, [tasks, offers, rate]).fetchall():
        if n != 1:
            return dict(ok=False, reason="MISSING" if n == 0 else "DUPLICATE", id=key, matches=n)
        rows.append(dict(id=key, finish=end, hours=hours, rent=rent, cents=total))
    return dict(ok=True, rows=rows) if rows else dict(ok=False, reason="NO_PLAN")


def proof(view):
    text = view["bio"]
    if not text.strip() or "  " in text or not text.endswith("."):
        return dict(ok=False, reason="COPY")
    return dict(ok=True, text=text)


def choice(view):
    best = min(view["cost"]["rows"], key=lambda r: (r["cents"], r["id"]))
    picked = {k: best[k] for k in ("id", "finish", "cents")}
    if best["cents"] > view["budget"]:
        return dict(picked, ok=False, reason="BUDGET")
    return dict(picked, ok=True)


STEPS = [
    ("space", "planner", ("venue", "booths", "blocked"), space),
    ("proof", "proofreader", ("bio",), proof),
    ("schedule", "scheduler", ("space", "install", "deadline"), schedule),
    ("cost", "buyer", ("schedule", "quotes", "rate"), cost),
    ("choice", "selector", ("cost", "budget"), choice),
]


def _same(a, b):
    # Python equality alone conflates true, 1 and 1.0.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def review(request, outputs):
    """Check the delivered certificate against the request, without test answers."""
    try:
        if any(outputs[k]["ok"] is not True for k, *_ in STEPS):
            return False
        if outputs["proof"]["text"] != request["bio"]:
            return False
        hall = box(*request["venue"])
        ban = request["blocked"]
        usable = hall.difference(box(*ban)) if ban else hall
        if usable.area != outputs["space"]["usable"]:
            return False
        plans = iter(outputs["schedule"]["rows"])
        charges = iter(outputs["cost"]["rows"])
        feasible = []
        rows = outputs["space"]["rows"]
        for (key, coords), row in zip(sorted(request["booths"].items()), rows, strict=True):
            geom = box(*coords)
            conflict = geom.intersection(box(*ban)).area if ban else 0
            if (row["id"] != key or row["inside"] is not bool(hall.covers(geom))
                    or row["conflict"] != conflict or row["legal"] is not bool(usable.covers(geom))):
                return False
            if not row["legal"]:
                continue
            plan = next(plans)
            hours = 1 + request["install"][key]
            end = 9 + hours
            if plan["id"] != key:
                return False
            if end > request["deadline"]:
                if plan["status"] != "INFEASIBLE":
                    return False
                continue
            if not _same(plan, dict(id=key, status="OPTIMAL", prep=[9, 10],
                                    install=[10, end], finish=end)):
                return False
            offer, = [q for q in request["quotes"] if q["id"] == key]
            rent = offer["cents"]
            total = rent + request["rate"] * hours
            expected = dict(id=key, finish=end, hours=hours, rent=rent, cents=total)
            if offer["unit"] != "cent" or type(total) is not int or not _same(next(charges), expected):
                return False
            if total <= request["budget"]:
                feasible.append((total, key, end))
        price, key, end = min(feasible)
        return (not list(plans) and not list(charges)
                and _same(outputs["choice"], dict(ok=True, id=key, finish=end, cents=price)))
    except (KeyError, ValueError, TypeError, StopIteration):
        return False
