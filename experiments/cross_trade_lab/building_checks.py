"""Independent IFC fixture checks on the extended industry seat."""
from pathlib import Path
import json
import tempfile
import unittest


class Building(unittest.TestCase):
    def test_express(self):
        import building
        from ifcopenshell import validate
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for opts in ({}, {"omit": True}, {"length": 4.5}):
                request = building.request(root, **opts)
                model = building.reopen(root, request["file"])
                log = validate.json_logger()
                validate.validate(model, log, express_rules=True)
                self.assertFalse(log.statements)
            solid = model.by_type("IfcExtrudedAreaSolid")[0]
            solid.ExtrudedDirection.DirectionRatios = (1., 0., 0.)
            log = validate.json_logger()
            validate.validate(model, log, express_rules=True)
            self.assertEqual(len(log.statements), 1)
            self.assertIn("ValidExtrusionDirection", str(log.statements[0]))

    def test_projections(self):
        import building
        from flow import compute
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            request = building.request(folder)
            steps = building.steps(folder)
            original, _ = compute(steps, request, {}, False)
            self.assertTrue(building.review(folder, request, original))
            invalid, _ = compute(steps, request | {"pack_litres": 0}, {}, False)
            self.assertEqual(invalid["purchase"]["reason"], "TERMS")
            invalid, _ = compute(steps, request | {"required": [building.IDS[0]]}, {}, False)
            self.assertEqual(invalid["model"]["reason"], "INVENTORY")
            self.assertNotIn("takeoff", invalid)
            original["takeoff"]["quantities"][0][1] += 1
            self.assertFalse(building.review(folder, request, original))

    def test_handoff(self):
        import building
        import ifcopenshell
        import ifcopenshell.validate as validator
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "test"
            events = building.run(root)["events"]
            self.assertEqual([r["state"] for r in events],
                             ["sent", "MISSING_WALL", "sent", "BUDGET", "sent", "sent"])
            self.assertEqual([r["writes"] for r in events], [1, 0, 1, 0, 1, 1])
            self.assertEqual(events[1]["missing"], [building.IDS[1]])
            self.assertEqual(events[1]["ran"], ["model"])
            self.assertEqual(events[3]["ran"], ["purchase"])
            self.assertEqual(events[4]["ran"], ["purchase"])
            self.assertEqual(events[0]["litres"], 5400)
            self.assertEqual((events[0]["packs"], events[0]["cents"]), (22, 47300))
            self.assertEqual((events[-1]["litres"], events[-1]["packs"]), (5700, 23))
            row = json.loads((root / "building/1.json").read_bytes())
            original = root / row["request"]["file"]
            model = ifcopenshell.open(str(original))
            self.assertEqual(model.schema, "IFC4")
            self.assertEqual([w.Name for w in model.by_type("IfcWall")], ["East", "West"])
            log = validator.json_logger()
            validator.validate(model, log)
            self.assertFalse(log.statements, log.statements)
            self.assertTrue(building.review(root, row["request"], row["outputs"]))
            row["outputs"]["purchase"]["cents"] = 47300.0
            self.assertFalse(building.review(root, row["request"], row["outputs"]))
            row["outputs"]["purchase"]["cents"] = 47300
            original.write_bytes(b"drift")
            self.assertFalse(building.review(root, row["request"], row["outputs"]))


if __name__ == "__main__":
    unittest.main()
