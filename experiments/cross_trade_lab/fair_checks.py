"""Exercise the real domain libraries separately from the native test seat."""
from copy import deepcopy
import unittest
from unittest.mock import patch

try:
    import fair
except ModuleNotFoundError as exc:
    if exc.name != "fair":
        raise
    fair = None


def execute(request):
    out = {}
    for name, _, keys, perform in fair.STEPS:
        combined = request | out
        if all(k in request or out.get(k, {}).get("ok") for k in keys):
            out[name] = perform({k: combined[k] for k in keys})
    return out


class FairChecks(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(fair, "No adapter registered for the initial work order")
        self.series = fair.events()

    def test_history(self):
        for request, expected in zip(self.series, [
            (True, "A", 11, 40000), (False, "B", 12, 56000),
            (True, "B", 12, 56000), None, (True, "B", 12, 56000),
        ], strict=True):
            results = execute(request)
            self.assertEqual(fair.review(request, results), bool(expected and expected[0]))
            if expected:
                row = results["choice"]
                self.assertEqual(tuple(row[k] for k in ("ok", "id", "finish", "cents")), expected)
            else:
                self.assertEqual(results["schedule"]["reason"], "INFEASIBLE")
                self.assertNotIn("cost", results)
        changed = execute(self.series[1])
        self.assertEqual(changed["space"]["rows"][0]["conflict"], 9)
        self.assertEqual([s["id"] for s in changed["schedule"]["rows"]], ["B"])

    def test_boundary_and_outside(self):
        request = self.series[0]
        request["booths"]["A"] = [0, 0, 4, 5]
        request["booths"]["B"] = [6, 1, 11, 4]
        request["blocked"] = [4, 0, 6, 5]
        rows = execute(request)["space"]["rows"]
        self.assertEqual([(r["inside"], r["conflict"], r["legal"]) for r in rows],
                         [(True, 0, True), (False, 0, False)])

    def test_bad_quote_and_waiting(self):
        request = self.series[0]
        offers = request["quotes"]
        for bad, reason in [([], "MISSING"), (offers[1:], "MISSING"),
                            (offers + offers[:1], "DUPLICATE"),
                            ([offers[0] | {"unit": "?"}, offers[1]], "UNIT"),
                            ([offers[0] | {"cents": 1.5}, offers[1]], "AMOUNT")]:
            result = execute(request | {"quotes": bad})["cost"]
            self.assertEqual((result["ok"], result["reason"]), (False, reason))
        schedule = execute(request)["schedule"]
        schedule["rows"][0].update(install=[11, 12], finish=12)
        result = fair.cost(dict(schedule=schedule, quotes=offers, rate=request["rate"]))
        row = next(r for r in result["rows"] if r["id"] == "A")
        self.assertEqual((row["hours"], row["cents"]), (2, 40000))

    def test_bad_evidence(self):
        req = self.series[0]
        right = execute(req)
        self.assertTrue(fair.review(req, right))
        for key, field, bad in [("cost", "cents", 40000.0), ("schedule", "finish", 11.0),
                                ("space", "inside", 1)]:
            corrupt = deepcopy(right)
            corrupt[key]["rows"][0][field] = bad
            self.assertFalse(fair.review(req, corrupt), field)
        missing_id = deepcopy(req)
        del missing_id["quotes"][0]["id"]
        self.assertFalse(execute(missing_id)["cost"]["ok"])

    def test_status_and_exception(self):
        from ortools.sat.python import cp_model
        req = self.series[0]
        view = dict(space=execute(req)["space"], install=req["install"], deadline=req["deadline"])
        timeout = fair.schedule(view, limit=0)
        self.assertEqual(timeout["reason"], "TIMEOUT")
        self.assertEqual(timeout["rows"][0]["status"], "UNKNOWN")
        for effect, reason in [(cp_model.UNKNOWN, "UNKNOWN"), (cp_model.MODEL_INVALID, "MODEL_INVALID"),
                               (cp_model.FEASIBLE, "FEASIBLE"), (RuntimeError(), "ERROR")]:
            with patch.object(cp_model.CpSolver, "solve", return_value=effect,
                              side_effect=effect if isinstance(effect, Exception) else None):
                self.assertEqual(fair.schedule(view)["reason"], reason)

    def test_tie_and_mutations(self):
        req = self.series[0]
        req["quotes"][1]["cents"] = 10000
        req["quotes"].reverse()
        req["booths"] = dict(reversed(req["booths"].items()))
        out = execute(req)
        self.assertEqual(out["choice"]["id"], "A")
        self.assertTrue(fair.review(req, out))
        for key in ("space", "cost", "choice", "proof", "schedule"):
            damaged = deepcopy(out)
            damaged[key] = {"ok": True}
            self.assertFalse(fair.review(req, damaged))
        out["schedule"]["rows"][0]["install"][0] = 9
        self.assertFalse(fair.review(req, out))

    def test_holdouts(self):
        import reference
        for i in range(48):
            req = fair.sample(i)
            out, expected = execute(req), reference.answer(req)
            self.assertEqual(fair.review(req, out), expected["ok"], i)
            for key in ("ok", "id", "finish", "cents"):
                self.assertEqual(out.get("choice", {"ok": False}).get(key), expected.get(key), i)


if __name__ == "__main__":
    unittest.main()
