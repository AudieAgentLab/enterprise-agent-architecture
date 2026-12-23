import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from labs import delivery, retrieval


class RetrievalTests(unittest.TestCase):
    def test_policy_before_top_k(self):
        top = retrieval.fixture(k=2)
        self.assertEqual((top.denied, top.stale), (1, 1))
        self.assertEqual((top.recall, top.reciprocal_rank), (1.0, 0.5))
        self.assertEqual([s.library for s in top.hits], ["public"] * 2)
        self.assertEqual(retrieval.fixture(k=1).recall, 0)

    def test_empty_targets_are_separate(self):
        empty = retrieval.fixture(set())
        self.assertTrue(empty.abstained)
        self.assertIsNone(empty.recall)
        scores = retrieval.summarize([retrieval.fixture(), empty])
        self.assertEqual((scores["queries"], scores["scored"], scores["mrr"]), (2, 1, 0.5))
        self.assertIsNone(retrieval.summarize([empty])["mean_recall"])

    def test_missing_gold_is_still_a_miss(self):
        doc = retrieval.Source("a", "X", 1)
        result = retrieval.evaluate([], {"a"}, {("a", "X"): 1}, {doc}, 1)
        self.assertTrue(result.abstained)
        self.assertEqual((result.recall, result.reciprocal_rank), (0, 0))

    def test_duplicate_document_does_not_fill_two_slots(self):
        a = retrieval.Source("a", "X", 1)
        b = retrieval.Source("b", "X", 1)
        result = retrieval.evaluate([a, a, b], {"a", "b"}, {("a", "X"): 1, ("b", "X"): 1},
                                    {a, b}, 2)
        self.assertEqual(result.hits, (a, b))
        self.assertEqual(result.recall, 1.0)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.files = dict(delivery.generate(Path(work.name)))

    def audit(self, version):
        return delivery.inspect(self.files, version, set(self.files), delivery.EXPECTED)

    def test_same_name_different_evidence(self):
        self.assertEqual(self.files["v1"].name, self.files["v2"].name)
        self.assertEqual(self.audit("v1").errors, ("Y.duration",))
        self.assertEqual(self.audit("v2").errors, ())

    def test_revoked_file(self):
        with self.assertRaises(PermissionError):
            delivery.inspect(self.files, "v1", {"v2"}, delivery.EXPECTED)

    def test_quoted_field_and_last_line_without_newline_are_valid(self):
        self.files["v2"].write_bytes(b'entity,duration,events\r\nX,5,3\r\nY,,"1"')
        self.assertEqual(self.audit("v2").errors, ())

    def test_malformed_and_missing_rows(self):
        self.files["v2"].write_text("entity,duration,events\nX,5,3\nX,5,3\nZ,1,1\nX\n",
                                    encoding="utf-8")
        self.assertEqual(self.audit("v2").errors,
                         ("row 3: duplicate", "row 4: unexpected entity", "row 5: width", "missing Y"))

    def test_missed_delivery_and_no_revision(self):
        good, bad = self.audit("v2"), self.audit("v1")
        result = delivery.quality([(good, None), (bad, good), (None, None)])
        self.assertEqual(result, {"first_pass": 1 / 3, "repair_pass": 1})
        self.assertIsNone(delivery.quality([(good, None)])["repair_pass"])

    def test_revision_without_output_counts_as_failed_attempt(self):
        missing = delivery.Audit("v2", ("not produced",))
        result = delivery.quality([(self.audit("v1"), missing)])
        self.assertEqual(result, {"first_pass": 0.0, "repair_pass": 0.0})

    def test_wrong_header(self):
        self.files["v1"].write_text("entity,events,duration\nX,3,5\n", encoding="utf-8")
        self.assertEqual(self.audit("v1").errors, ("header",))
