import copy
import tempfile
import unittest
from pathlib import Path

import eventproof as ep


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = ep.load(ep.FIXTURES / "scenario.json")
        self.good = ep.load(ep.FIXTURES / "pass.json")

    def grade(self, case, **changes):
        answers = copy.deepcopy(self.good)
        answers[case].update(changes)
        return ep.evaluate(self.fixture, answers)[case]

    def test_correct_answers(self):
        self.assertFalse(any(ep.evaluate(self.fixture, self.good).values()))

    def test_wrong_camera(self):
        self.assertIsNotNone(self.grade("camera", citations=["b1"], clip="media/b1.gif"))

    def test_time_boundaries(self):
        for wrong in ("a0", "a4"):
            self.assertIsNotNone(self.grade("camera", citations=[wrong], clip=f"media/{wrong}.gif"))

    def test_wrong_clip(self):
        self.assertIsNotNone(self.grade("camera", clip="media/a2.gif"))

    def test_repeated_track(self):
        self.assertIsNotNone(self.grade("unique", citations=["a1", "a2"]))
        self.assertIsNone(self.grade("unique", citations=["a2", "a3"]))

    def test_count_is_not_boolean_or_float(self):
        self.assertIsNotNone(self.grade("unique", count=2.0))
        self.assertIsNotNone(self.grade("neg", count=False))

    def test_unknown_is_not_negative(self):
        self.assertIsNotNone(self.grade("unknown", status="not_found", count=0))
        self.assertIsNotNone(self.grade("untracked", status="found", count=1, citations=["c1"]))

    def test_incomplete_coverage(self):
        case = next(c for c in self.fixture["cases"] if c["id"] == "neg")
        case["coverage"] = False
        self.assertIsNotNone(self.grade("neg"))
        self.assertIsNone(self.grade("neg", status="insufficient_evidence", count=None))

    def test_requires_complete_answers(self):
        del self.good["unknown"]
        self.assertIn("_coverage", ep.evaluate(self.fixture, self.good))

    def test_duplicate_json_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "invalid.json"
            p.write_text('{"camera": {}, "camera": {}}')
            with self.assertRaises(ValueError):
                ep.load(p)

    def test_offsets_and_required_timezone(self):
        self.assertEqual(ep.timestamp("2026-01-01T04:05:00-05:00"), ep.timestamp("2026-01-01T09:05:00Z"))
        with self.assertRaises(ValueError):
            ep.timestamp("2026-01-01T09:05:00")

    def test_protocol_errors(self):
        self.assertIsNone(ep.rpc(self.fixture, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        request = {"id": 10, "jsonrpc": "2.0", "method": "tools/call", "params": {"name": "search_events"}}
        self.assertTrue(ep.rpc(self.fixture, request)["result"]["isError"])
        request["method"] = "unknown"
        self.assertEqual(ep.rpc(self.fixture, request)["error"]["code"], -32601)

    def test_stdio_demo(self):
        self.assertEqual(ep.demo(self.fixture), 0)


if __name__ == "__main__":
    unittest.main()
