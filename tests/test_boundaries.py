from dataclasses import replace
from threading import Event
from unittest.mock import patch
import unittest

from examples.aggregation import aggregate
from examples.capabilities import Scope, Tool, discover, resolve
from examples.context_window import (
    ToolResult, Turn, file_and_image, plan_request, project, read_rows, read_source,
)
from examples.parallel_tools import collect, denied


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.a = Turn("A", "read", "result", 4, frozenset({"S"}))
        self.b = Turn("B", "format", "ok", 2)
        self.archive = (self.a, self.b)

    def test_exact_fit_and_smaller_window(self):
        self.assertEqual(project(self.archive, 9, 3, {"S"})[0], self.archive)
        self.assertEqual(project(self.archive, 8, 3, {"S"})[0], (self.b,))
        self.assertEqual(project(self.archive, 9, 3, {"S"})[0], self.archive)

    def test_revocation_blocks_derived_data(self):
        derived = replace(self.b, sources=frozenset({"S"}))
        self.assertEqual(project((self.a, derived), 20, 1, set()), ((), "access boundary"))

    def test_reservation_too_large(self):
        with self.assertRaises(ValueError):
            project(self.archive, 2, 3, {"S"})


class SingleTaskTests(unittest.TestCase):
    def setUp(self):
        self.first = ToolResult("R1", "C1", "completed", "S2-v3", 56, 4)
        self.budget = dict(limit=100, contract=18, goal=14, evidence=8, output=20)

    def test_no_history_can_still_overflow(self):
        view = plan_request((), (self.first,), {"S2-v3"}, **self.budget)
        self.assertEqual((view["action"], view["used"]), ("references", 64))
        self.assertEqual(view["results"], (("R1", "C1", "completed", "S2-v3"),))
        self.assertEqual(self.first.body_units, 56)

    def test_count_boundary_and_saved_start(self):
        history = tuple(Turn(str(n), "ask", "reply", 1) for n in range(1, 58))
        for n, start in [(0, 0), (30, 0), (31, 26), (40, 26), (56, 26), (57, 52)]:
            result = plan_request(history[:n], (), set(), **self.budget)
            self.assertEqual(result["start"], start)
            self.assertEqual(result["turns"], history[start:n])
        narrow = plan_request(history[:40], (), set(), **dict(self.budget, limit=63))
        resumed = plan_request(history[:41], (), set(), saved_start=narrow["start"], **self.budget)
        self.assertEqual(resumed["turns"], history[37:41])

    def test_large_receipt_does_not_displace_history_that_still_fits(self):
        history = (Turn("A", "keep original", "ack", 36),)
        result = plan_request(history, (self.first,), {"S2-v3"}, **self.budget)
        self.assertEqual(result["turns"], history)
        self.assertEqual(result["used"], 100)

    def test_cut_history_before_current_body(self):
        turn = Turn("A", "read", "result", 6)
        active = replace(self.first, body_units=40)
        view = plan_request((turn,), (active,), {"S2-v3"}, **self.budget)
        self.assertEqual((view["action"], view["turns"], view["used"]), ("inline", (), 100))

    def test_same_call_id_in_different_responses_and_unknown_write(self):
        second = replace(self.first, response="R2", state="unknown", source="op-A")
        view = plan_request((), iter([self.first, second]), {"S2-v3", "op-A"}, **self.budget)
        self.assertEqual(view["results"], (("R1", "C1", "completed", "S2-v3"),
                                           ("R2", "C1", "unknown", "op-A")))

    def test_minimum_exact_fit_and_overflow(self):
        self.budget["goal"] = 50
        self.assertEqual(plan_request((), [self.first], {"S2-v3"}, **self.budget)["used"], 100)
        self.budget["goal"] = 51
        self.assertEqual(plan_request((), [self.first], {"S2-v3"}, **self.budget),
                         dict(action="stop", required=101, limit=100))

    def test_restore_keeps_old_reference_and_new_receipt(self):
        second = replace(self.first, response="R2", body_units=20)
        prior = plan_request((), (self.first,), {"S2-v3"}, **self.budget)
        self.budget["limit"] = 200
        result = plan_request((), (self.first, second), {"S2-v3"},
                              retained=prior["results"], **self.budget)
        self.assertEqual(result["results"], (prior["results"][0], second))
        self.assertEqual(result["used"], 84)

    def test_many_small_results_stop_after_first_sufficient_reduction(self):
        results = [replace(self.first, response=f"R{i}", body_units=16) for i in range(3)]
        view = plan_request((), results, {"S2-v3"}, **self.budget)
        self.assertEqual(view["used"], 96)
        self.assertEqual(view["results"][1:], tuple(results[1:]))

    def test_readback_rechecks_version_and_permission(self):
        archive = {"S2-v3": (12, 18, 27), "S2-v4": (99,)}
        self.assertEqual(read_rows(archive, "S2-v3", {"S2-v3"}, 0, 2), (12, 18))
        with self.assertRaises(PermissionError):
            read_rows(archive, "S2-v3", {"S2-v4"}, 0, 2)
        self.assertEqual(plan_request((), [self.first], set(), **self.budget),
                         {"action": "access_changed"})


class FileAndImageTests(unittest.TestCase):
    def test_resume_below_reference_budget_does_not_read_pixels(self):
        with patch("examples.context_window.read_source") as read:
            _, resumed, view, pixels = file_and_image(limit=67)
        self.assertEqual(resumed, {"action": "stop", "required": 68, "limit": 67})
        self.assertIsNone(view)
        self.assertIsNone(pixels)
        read.assert_not_called()

    def test_reopen_then_reread_original_image(self):
        compact, resumed, view, pixels = file_and_image()
        self.assertEqual((compact["used"], resumed["used"], view["used"]), (68, 68, 112))
        refs = (("R1", "C1", "completed", "S2-v3"), ("R2", "C2", "completed", "I7-v2"))
        self.assertEqual(compact["results"], refs)
        self.assertEqual(resumed["results"], refs)
        self.assertEqual(view["results"], refs + (
            ToolResult("R3", "C3", "completed", "I7-v2", 44, 4, needs_body=True),))
        self.assertEqual(pixels, ((255, 0), (0, 0)))

    def test_required_pixels_cannot_be_replaced_by_a_reference(self):
        _, _, view, _ = file_and_image(limit=100)
        self.assertEqual(view, {"action": "stop", "required": 112, "limit": 100})
        _, _, exact, _ = file_and_image(limit=112)
        self.assertEqual(exact["used"], 112)
        self.assertTrue(exact["results"][-1].needs_body)

    def test_new_version_does_not_replace_an_expired_original(self):
        with self.assertRaises(KeyError):
            read_source({"I7-v3": ((0, 255),)}, "I7-v2", {"I7-v2", "I7-v3"})

    def test_revoke_image_but_keep_independent_sheet(self):
        archive = {"S2-v3": (12, 18, 27), "I7-v2": ((255, 0),)}
        readable = {"S2-v3", "I7-v3"}
        with self.assertRaises(PermissionError):
            read_source(archive, "I7-v2", readable)
        self.assertEqual(sum(read_rows(archive, "S2-v3", readable, 0, 2)), 30)
        observation = Turn("image", "inspect", "top left", 4, frozenset({"I7-v2"}))
        self.assertEqual(project((observation,), 100, 0, readable), ((), "access boundary"))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.actor = Scope("U", "A")
        self.tool = Tool("index", 1, frozenset({self.actor}), frozenset({"run"}))
        self.registry = {"index": self.tool}

    def test_stale_catalog(self):
        self.assertEqual(discover(self.registry, self.actor), ["index"])
        self.registry["index"] = replace(self.tool, enabled=False)
        self.assertEqual(resolve(self.registry, self.actor, "index", 1, "run"), "unavailable")

    def test_scopes(self):
        for actor in [Scope("U", "B"), Scope("V", "A")]:
            self.assertEqual(discover(self.registry, actor), [])
            self.assertEqual(resolve(self.registry, actor, "index", 1, "run"), "unavailable")

    def test_version_and_phase_are_independent(self):
        for version, phase, expected in [(1, "plan", "phase restricted"),
                                         (2, "run", "reload definition"),
                                         (1, "run", "eligible")]:
            self.assertEqual(resolve(self.registry, self.actor, "index", version, phase), expected)


class ConcurrentReads(unittest.TestCase):
    def test_forced_reordering_and_isolation(self):
        ready = Event()

        def first():
            self.assertTrue(ready.wait(timeout=5))
            return 4

        def last():
            ready.set()
            return 0

        results = collect([("x", first), ("y", denied), ("x", last)], workers=3)
        self.assertEqual([r.value for r in results], [4, None, 0])
        self.assertIn("PermissionError", results[1].error)

    def test_unexpected_failure_surfaces(self):
        with self.assertRaises(ZeroDivisionError):
            collect([("broken", lambda: 1 / 0)])


class AggregationTests(unittest.TestCase):
    def test_crossing_and_half_open_boundaries(self):
        spans = [("X", -1, 2), ("X", 3, 6)]
        events = [("X", 0), ("X", 2), ("X", 4), ("X", 6)]
        self.assertEqual(aggregate(spans, events, 0, 6), [("X", 5, 3)])

    def test_missing_side_is_not_zero(self):
        self.assertEqual(aggregate([("X", 0, 3)], [("Y", 2)], 0, 4),
                         [("X", 3, None), ("Y", None, 1)])
