"""Recovery invariants for single-host, independent worker processes."""
import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from labs import leases, replicas
from labs.events import State
from labs.resume import Budget


class LeaseTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "leases.db"
        leases.create(self.path)
        self.ticket = leases.acquire(self.path, replicas.KEY, "worker", None)
        self.state = State("report-42", phase="submitting", operation="op")
        leases.stage(self.path, self.ticket, self.state, Budget(40, 1))

    def test_renewal_invalidates_scan_even_after_new_expiry(self):
        leases.advance(self.path, 35)
        current = leases.renew(self.path, self.ticket)
        self.assertEqual((current.epoch, current.until), (1, 39))
        leases.advance(self.path, 39)
        self.assertIsNone(leases.acquire(self.path, replicas.KEY, "new", self.ticket))
        self.assertEqual(leases.acquire(self.path, replicas.KEY, "new", current).epoch, 2)

    def test_expired_ticket_and_reused_worker_name(self):
        self.assertEqual(leases.reserve(self.path, self.ticket, self.state), "lookup")
        leases.advance(self.path, 36)
        self.assertIsNone(leases.renew(self.path, self.ticket))
        self.assertFalse(leases.publish(self.path, self.ticket, "op"))
        new = leases.acquire(self.path, replicas.KEY, self.ticket.owner, self.ticket)
        self.assertEqual(leases.reserve(self.path, self.ticket, self.state), "fenced")
        self.assertFalse(leases.publish(self.path, new, "op"))
        self.assertEqual(leases.reserve(self.path, new, self.state), "pause")

    def test_original_operation_and_single_publication(self):
        changed = replace(self.state, operation="other")
        self.assertEqual(leases.reserve(self.path, self.ticket, changed), "unrelated")
        self.assertFalse(leases.publish(self.path, self.ticket, "op"))
        self.assertEqual(leases.reserve(self.path, self.ticket, self.state), "lookup")
        self.assertFalse(leases.publish(self.path, self.ticket, "other"))
        self.assertTrue(leases.publish(self.path, self.ticket, "op"))
        self.assertFalse(leases.publish(self.path, self.ticket, "op"))
        self.assertEqual(leases.reserve(self.path, self.ticket, self.state), "finished")

    def test_revoke_during_lookup(self):
        leases.reserve(self.path, self.ticket, self.state)
        with leases.writer(self.path) as (db, _):
            db.execute("UPDATE evidence SET authorized=0 WHERE tenant=? AND workspace=?", replicas.KEY)
        self.assertFalse(leases.publish(self.path, self.ticket, "op"))
        self.assertEqual(leases.reserve(self.path, self.ticket, self.state), "blocked")

    def test_scope_and_checkpoint_ownership(self):
        for key in [("tenant-B", "workspace-1"), ("tenant-A", "workspace-2")]:
            sibling = leases.acquire(self.path, key, "worker", None)
            self.assertEqual(sibling.epoch, 1)
            self.assertEqual(leases.reserve(self.path, sibling, self.state), "unrelated")
        with self.assertRaises(sqlite3.IntegrityError):
            leases.stage(self.path, self.ticket, self.state, Budget(100, 5))
        self.assertEqual(leases.report(self.path, replicas.KEY)["attempts_left"], 1)

    def test_deadline_can_precede_lease_expiration(self):
        leases.advance(self.path, 37)
        new = leases.acquire(self.path, replicas.KEY, "new", self.ticket)
        self.assertEqual(leases.reserve(self.path, new, self.state), "lookup")
        leases.advance(self.path, 40)
        self.assertFalse(leases.publish(self.path, new, "op"))


class ReplicaTests(unittest.TestCase):
    def test_crashes_races_and_late_results(self):
        outcomes = {
            "receiver": ("lookup", 0, True),
            "intent": ("lookup", 0, False),
            "receipt": ("local", 1, True),
            "renewed": ("none", 1, False),
            "paused": ("pause", 0, False),
            "charged": ("pause", 0, False),
            "rollback": ("lookup", 0, True),
            "partition": ("hold", 1, False),
            "revoked": ("blocked", 1, False),
            "deadline": ("pause", 1, False),
        }
        self.assertEqual(set(outcomes), set(replicas.CASES))
        for case, (action, left, accepted) in outcomes.items():
            with self.subTest(case=case):
                result = replicas.experiment(case, 3)
                count = int(case != "renewed")
                self.assertEqual(result["replicas"], 3)
                self.assertEqual(result["winners"], count)
                self.assertEqual(result["epoch"], 1 + count)
                self.assertEqual(result["until"], 39 if not count else 44 if case == "deadline" else 40)
                self.assertEqual(result["late_publication"], False if case == "paused" else None)
                self.assertEqual(result["writes"], [0, 0] if case == "intent" else [1, 1])
                self.assertEqual(result["action"], action)
                self.assertEqual(result["phase"], "accepted" if accepted else "submitting")
                self.assertEqual(result["attempts_left"], left)
                self.assertEqual(result["published_epoch"], 2 if accepted else None)
                history = [event for _, _, _, event in result["history"]]
                self.assertEqual(history.count("takeover"), count)
                self.assertEqual(history.count("publish"), int(accepted))
                self.assertEqual(history.count("lookup"), 1 - left)
