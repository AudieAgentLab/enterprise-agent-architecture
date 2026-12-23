import unittest

from benchmarks import __main__ as bench


class ComparisonTests(unittest.TestCase):
    def test_access_and_capacity_have_distinct_causes(self):
        samples = bench.history()
        self.assertEqual(samples["compact"]["retained"], ["B", "C"])
        self.assertEqual(samples["revoke"]["retained"], ["C"])
        self.assertLess(samples["compact"]["common_bytes"], samples["append"]["common_bytes"])

    def test_progressive_loading_can_cost_more_or_less(self):
        values = bench.discovery()
        for key in values:
            with self.subTest(case=key):
                self.assertEqual(values[key]["progressive"] > values[key]["full"], key == "2-mixed")

    def test_slot_time_and_admission_conservation(self):
        for policy in ("fifo", "weighted"):
            for end in (1, 5, 13, 60):
                rows = bench.simulate(policy, 4, end)
                self.assertEqual(sum(s["slot_ticks"] for s in rows.values()), end)
                for s in rows.values():
                    self.assertEqual(s["rejected"] + s["waiting"] + s["started"], 26)
                    self.assertEqual(s["finished"] + s["in_flight"], s["started"])

    def test_idle_sample_is_not_zero_wait(self):
        rows = bench.schedule()
        self.assertIsNone(rows["fifo"]["B"]["p95_started"])
        self.assertEqual(rows["weighted_count"]["A"]["in_flight"], 1)
        self.assertEqual(rows["weighted_cost"]["A"]["slot_ticks"], 40)
        self.assertEqual(rows["weighted_cost"]["B"]["slot_ticks"], 20)

    def test_retrieval_and_delivery_have_independent_evidence(self):
        rows = bench.quality()
        self.assertEqual(rows["k2"]["recall"], 1)
        self.assertIsNone(rows["revoked"]["recall"])
        self.assertEqual(rows["file_errors"], {"v1": ["Y.duration"], "v2": []})
