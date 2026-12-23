import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.recovery import lookup_count, prepare, reconcile, status, submit_once


class LostReplyTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        prepare(self.root)

    def test_lost_reply_and_repeated_recovery(self):
        submit_once(self.root, "A")
        self.assertEqual(status(self.root, "A"), "unknown")
        for _ in range(2):
            self.assertEqual(reconcile(self.root, "A"), "accepted")
        self.assertEqual(lookup_count(self.root, "A"), 1)

    def test_query_unavailable(self):
        submit_once(self.root, "A")
        self.assertEqual(reconcile(self.root, "A", can_query=False), "unknown")
        self.assertEqual(lookup_count(self.root, "A"), 1)

    def test_fresh_process_can_recover(self):
        submit_once(self.root, "A")
        child = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; from pathlib import Path; "
             "from examples.recovery import reconcile; "
             "print(reconcile(Path(sys.argv[1]), 'A'))", str(self.root)],
            cwd=Path(__file__).resolve().parents[1],
            check=True, capture_output=True, text=True,
        )
        self.assertEqual(child.stdout.strip(), "accepted")
        self.assertEqual(status(self.root, "A"), "accepted")
        self.assertEqual(lookup_count(self.root, "A"), 1)

    def test_unrelated_receipt_does_not_match(self):
        submit_once(self.root, "A", lose_reply=False)
        with closing(sqlite3.connect(self.root / "caller.sqlite3")) as db:
            with db:
                db.execute("INSERT INTO ledger VALUES ('B', 'submitting')")
        self.assertEqual(reconcile(self.root, "B"), "submitting")
        self.assertEqual(lookup_count(self.root, "B"), 0)
        self.assertEqual(status(self.root, "A"), "accepted")

    def test_ambiguous_receipt(self):
        submit_once(self.root, "A")
        with closing(sqlite3.connect(self.root / "receiver.sqlite3")) as db:
            with db:
                db.execute("INSERT INTO deliveries VALUES ('A')")
        self.assertEqual(reconcile(self.root, "A"), "unknown")
        self.assertEqual(lookup_count(self.root, "A"), 2)

    def test_missing_intent(self):
        with self.assertRaises(KeyError):
            reconcile(self.root, "missing")
        self.assertEqual(lookup_count(self.root, "missing"), 0)

    def test_duplicate_submission_does_not_reach_receiver(self):
        submit_once(self.root, "A")
        with self.assertRaises(sqlite3.IntegrityError):
            submit_once(self.root, "A")
        self.assertEqual(lookup_count(self.root, "A"), 1)
