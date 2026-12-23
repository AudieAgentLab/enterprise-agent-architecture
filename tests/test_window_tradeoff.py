from pathlib import Path
import unittest

from examples.context_window import window_start
from labs.window_tradeoff import compare, replay, resolve, same_task


class WindowTradeoffTests(unittest.TestCase):
    def test_same_task_reuses_visible_body(self):
        self.assertEqual(same_task(), {"checks": 12, "reads_at": [1], "total": 30})
        view = {"v1": (12, 18)}
        self.assertEqual(resolve(view, {}, {"v1"}, "v1"), ((12, 18), False))
        with self.assertRaises(PermissionError):
            resolve(view, {}, set(), "v1")
        self.assertEqual(resolve(view, {"v2": (42,)}, {"v2"}, "v2"), ((42,), True))

    def test_returned_body_expires_with_its_group(self):
        self.assertEqual(replay(window_start, None)["readbacks"], [31, 57])
        self.assertEqual(replay(lambda n: n - 30, None)["readbacks"], [42, 73])

    def test_boundary_positions(self):
        trace = replay(window_start, 20)
        self.assertEqual(trace["shifts"], [31, 57])
        self.assertEqual(trace["readbacks"], [*range(31, 46), *range(57, 72)])
        self.assertEqual(replay(window_start, 5)["readbacks"], [])

    def test_capacity_changes_the_comparison(self):
        rows = list(compare())
        self.assertEqual(len(rows), 12)
        for row in rows:
            with self.subTest(row=row):
                self.assertEqual(row["verified"], 52)
                if row["policy"] == "sliding":
                    self.assertEqual(row["shifts"], 52)
                if row["capacity"] == 10:
                    if row["target"] != "fixed_12":
                        self.assertEqual(row["readbacks"], 52 if row["target"] == "last_20" else 0)
                    if row["policy"] == "elastic":
                        self.assertEqual(row["shifts"], 42)

    def test_published_observations(self):
        document = Path(__file__).resolve().parents[1] / "docs" / "benchmarks.md"
        text = document.read_text(encoding="utf8")
        for policy, label in (("elastic", "分批收缩"), ("sliding", "逐组滑动")):
            for capacity in (30, 10):
                rows = {r["target"]: r for r in compare()
                        if r["policy"] == policy and r["capacity"] == capacity}
                reads = [rows[key]["readbacks"] for key in ("fixed_12", "last_5", "last_20")]
                cells = (label, capacity, rows["fixed_12"]["shifts"], *reads)
                self.assertIn("| " + " | ".join(map(str, cells)) + " |", text)
