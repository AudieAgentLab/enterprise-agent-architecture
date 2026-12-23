"""Run from the repository root with python -m unittest discover -s tests -v."""
import unittest

from examples.measurements import busy_ms, weighted_hits
from examples.runtime_trace import (
    Call, Reply, common_blocks, next_step, ordered_replies, selected_version,
)


class RuntimeExamples(unittest.TestCase):
    def test_call_iterator_preserves_original_order(self):
        a, b = Call("A", 1), Call("B", 1)
        self.assertEqual(ordered_replies(iter([a, b]), [Reply(b, "second")]),
                         ((a, None), (b, "second")))

    def test_only_leading_blocks_count(self):
        self.assertEqual(common_blocks(("p", "x", "a"), ("p", "y", "a")), 1)
        self.assertEqual(common_blocks(("p",), ("p", "a")), 1)

    def test_out_of_order_same_slot(self):
        a, b = Call("A", 1), Call("B", 1)
        replies = [Reply(b, "second"), Reply(a, "first")]
        self.assertEqual(ordered_replies([a, b], replies), ((a, "first"), (b, "second")))

    def test_missing_response_stays_missing(self):
        a = Call("A", 1)
        self.assertEqual(ordered_replies([a], []), ((a, None),))

    def test_ambiguous_input(self):
        a, b = Call("A", 1), Call("B", 1)
        for calls, replies in [([a, a], []), ([a], [Reply(b, "other")]),
                               ([a], [Reply(a, "one"), Reply(a, "two")])]:
            with self.subTest(calls=calls, replies=replies), self.assertRaises(ValueError):
                ordered_replies(calls, replies)

    def test_unknown_write_has_priority_over_process_state(self):
        for write in ("unknown", "submitting"):
            for process in ("running", "exited", "missing"):
                action = next_step(authorized=True, write_state=write, process=process)
                self.assertEqual(action, "look up original receipt only")

    def test_permission_changed(self):
        self.assertEqual(next_step(authorized=False, write_state="not_sent",
                                   process="running"), "stop: permission changed")

    def test_process_and_receipt(self):
        for write, process, expected in [
            ("not_sent", "running", "follow original process"),
            ("not_sent", "exited", "collect existing output"),
            ("accepted", "missing", "keep receipt"),
            ("unclassified", "running", "inspect evidence"),
        ]:
            self.assertEqual(next_step(authorized=True, write_state=write,
                                       process=process), expected)

    def test_file_versions(self):
        files = {"v1": ("same.csv", 1), "v2": ("same.csv", 2)}
        self.assertEqual(selected_version(files, "v1", {"v1", "v2"}), ("same.csv", 1))
        with self.assertRaises(PermissionError):
            selected_version(files, "v1", {"v2"})
        with self.assertRaises(KeyError):
            selected_version(files, "v3", {"v3"})


class MeasurementExamples(unittest.TestCase):
    def test_weighted_share(self):
        self.assertEqual(weighted_hits([(1000, 900), (100, 10), (200, None)]),
                         (910 / 1100, 2, 3))

    def test_invalid_is_not_zero(self):
        self.assertEqual(weighted_hits([(20, 30), (10, None)]), (None, 0, 2))
        self.assertEqual(weighted_hits([(20, 0)]), (0, 1, 1))
        self.assertEqual(weighted_hits([(0, 0)]), (None, 1, 1))

    def test_overlap_and_idle_gap(self):
        self.assertEqual(busy_ms([(2000, 6200), (2000, 4400), (2000, 5300)]), 4200)
        self.assertEqual(busy_ms([(7, 9), (2, 4), (1, 3), (1, 2)]), 5)
        self.assertEqual(busy_ms([]), 0)

    def test_negative_time(self):
        with self.assertRaises(ValueError):
            busy_ms([(2, 1)])
