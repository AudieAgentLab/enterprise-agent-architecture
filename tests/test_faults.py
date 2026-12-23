import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.recovery import lookup_count
from labs import events, faults


class FaultTests(unittest.TestCase):
    def scenario(self, name):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / "trace.jsonl"
        result = faults.experiment(self.root, name)
        self.assertEqual(result.next_tenant, "B")
        self.assertEqual(result.before_writes, result.after_writes)
        return result

    def test_baseline_and_corruption(self):
        control = self.scenario("control")
        self.assertEqual((control.final_phase, control.after_writes), ("accepted", 1))
        self.assertEqual(control.audit_errors, {"v1": ("Y.duration",), "v2": ()})
        damaged = self.scenario("damaged")
        self.assertEqual(damaged.command, control.command)
        self.assertEqual(damaged.exit_code, 0)
        self.assertEqual(damaged.audit_errors, {"v1": ("Y.duration",), "v2": ("missing Y",)})
        self.assertEqual((damaged.final_phase, damaged.after_writes), ("review", 0))
        self.assertEqual(damaged.selected, "")
        self.assertFalse((self.root / "caller.sqlite3").exists())

    def test_viewer_leaves_and_catches_up_without_starting_again(self):
        result = self.scenario("client_left")
        self.assertEqual((result.exit_code, result.final_phase, result.after_writes), (0, "accepted", 1))
        self.assertEqual(result.viewer_cursor, 2)
        self.assertEqual(result.resumed_events, tuple(range(3, 11)))
        full = list(faults.read_progress(self.log, "report-42"))
        self.assertEqual(sum(e.kind == "started" for e in full), 1)
        self.assertEqual(list(faults.read_progress(self.log, "report-42", full[-1].seq)), [])
        self.assertEqual(list(faults.read_progress(self.log, "another-task")), [])

    def test_intent_and_receiver_commit_diverge(self):
        first = self.scenario("intent")
        second = self.scenario("receiver")
        for state in [first, second]:
            self.assertEqual(state.exit_code, faults.INTERRUPTED)
            self.assertEqual(state.audit_errors, {"v1": ("Y.duration",), "v2": ()})
            self.assertEqual(state.phase_before, "submitting")
            self.assertEqual(state.ledger_before, "submitting")
            self.assertEqual(state.action, "lookup")
            self.assertEqual(state.attempts_left, 0)
        self.assertEqual((first.after_writes, first.final_phase), (0, "submitting"))
        self.assertEqual((second.after_writes, second.final_phase), (1, "accepted"))

    def test_committed_receipt_repairs_journal_without_lookup(self):
        with patch("labs.faults.reconcile") as remote:
            result = self.scenario("receipt")
            remote.assert_not_called()
        self.assertEqual((result.phase_before, result.ledger_before), ("submitting", "accepted"))
        self.assertEqual((result.action, result.final_phase, result.attempts_left), ("local", "accepted", 1))

    def test_recovery_is_blocked_without_new_writes(self):
        for case, action in [("partition", "hold"), ("revoked", "blocked"), ("deadline", "pause")]:
            with self.subTest(case=case), patch("labs.faults.reconcile") as remote:
                result = self.scenario(case)
                remote.assert_not_called()
                self.assertEqual((result.action, result.final_phase, result.after_writes),
                                 (action, "submitting", 1))

    def test_repeated_recovery_after_confirmation(self):
        self.scenario("receiver")
        state = events.replay(self.log, "report-42")
        budget = faults.read_budget(self.root)
        current, action, remaining = faults.recover(
            self.log, state, authorized=True, can_lookup=True, now=39, budget=budget)
        self.assertEqual((current, action, remaining), (state, "finished", budget))
        self.assertEqual(lookup_count(self.root, state.operation), 1)

    def test_spent_attempt_survives_another_restart(self):
        self.scenario("intent")
        state = events.replay(self.log, "report-42")
        budget = faults.read_budget(self.root)
        self.assertEqual((budget.deadline, budget.attempts), (40, 0))
        with patch("labs.faults.reconcile") as query:
            _, action, _ = faults.recover(self.log, state, authorized=True,
                                          can_lookup=True, now=39, budget=budget)
            query.assert_not_called()
        self.assertEqual(action, "pause")
