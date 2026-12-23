import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from labs.events import State, Event, append, apply, replay
from labs.resume import Budget, decide
from labs.__main__ import run


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.log = Path(temp.name) / "history"
        self.ready = append(self.log, State("T"), "opened", "report")
        self.started = append(self.log, self.ready, "started", "w/c")

    def test_replay_is_pure(self):
        before = self.log.read_bytes()
        for _ in range(2):
            self.assertEqual(replay(self.log, "T", self.ready), self.started)
        self.assertEqual(self.log.read_bytes(), before)

    def test_gaps_and_duplicates(self):
        for n in [1, 2, 4]:
            with self.assertRaises(ValueError):
                apply(self.started, Event("T", n, "exited", "w/c"))

    def test_foreign_event(self):
        with self.assertRaises(ValueError):
            apply(self.started, Event("another", 3, "exited", "w/c"))

    def test_conflicting_checkpoint(self):
        for bad in (replace(self.ready, phase="verified"), State("T", 8)):
            with self.assertRaises(ValueError):
                replay(self.log, "T", bad)

    def test_torn_record_is_not_skipped(self):
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write('{"task":')
        with self.assertRaises(json.JSONDecodeError):
            replay(self.log, "T")

    def test_cannot_bind_unsaved_or_unrelated_result(self):
        ended = append(self.log, self.started, "exited", "w/c")
        saved = append(self.log, ended, "saved", "v1")
        with self.assertRaises(ValueError):
            append(self.log, saved, "selected", "v2")
        selected = append(self.log, saved, "selected", "v1")
        waiting = append(self.log, selected, "submitted", "op1")
        lost = append(self.log, waiting, "lost", "op1")
        for kind, ref in [("accepted", "op2"), ("submitted", "op1")]:
            with self.assertRaises(ValueError):
                append(self.log, lost, kind, ref)
        self.assertEqual(replay(self.log, "T"), lost)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.task = State("T", 3, "detached", "W/P")
        self.budget = Budget(10, 1)

    def test_identity_and_observations(self):
        for observed, action in [(None, "query"), (("W/P", "running"), "follow"),
                                 (("W/P", "exited"), "collect"),
                                 (("other/P", "running"), "identity mismatch")]:
            self.assertEqual(decide(self.task, self.budget, 9, authorized=True,
                                    observed=observed), action)

    def test_budget_does_not_restart(self):
        remaining = self.budget.consume(9)
        self.assertEqual(remaining, Budget(10, 0))
        for budget, now in [(remaining, 9), (self.budget, 10)]:
            self.assertEqual(decide(self.task, budget, now, authorized=True), "pause")
            with self.assertRaises(TimeoutError):
                budget.consume(now)

    def test_unknown_overrides_process(self):
        state = replace(self.task, phase="unknown", operation="op")
        for auth, lookup, expected in [(False, True, "blocked"),
                                       (True, False, "hold"), (True, True, "lookup")]:
            self.assertEqual(decide(state, self.budget, 1, authorized=auth,
                                    observed=("W/P", "running"), can_lookup=lookup), expected)


class FullTraceTests(unittest.TestCase):
    def test_unreadable_revision_never_reaches_receiver(self):
        for error, contents in [
            ("file missing", None),
            ("invalid UTF-8", b"\xff"),
            ("invalid CSV", b'entity,duration,events\nX,5,3\nY,,"1'),
        ]:
            def damage(version, path):
                if version == "v2":
                    if contents is None:
                        path.unlink()
                    else:
                        path.write_bytes(contents)

            with self.subTest(error=error), TemporaryDirectory() as tmp:
                result = run(Path(tmp), "normal", before_read=damage)
                self.assertIn(error, result["versions"][-1][1][0])
                self.assertEqual((result["phase"], result["selected"], result["writes"]),
                                 ("review", "", 0))
                self.assertFalse((Path(tmp) / "caller.sqlite3").exists())
                self.assertFalse((Path(tmp) / "receiver.sqlite3").exists())

    def test_reconciliation_charges_the_original_budget_before_query(self):
        saved = []

        def observe_query(root, operation):
            self.assertEqual(saved, [Budget(40, 1), Budget(40, 0)])
            return "unknown"

        with TemporaryDirectory() as tmp, patch("labs.__main__.reconcile", side_effect=observe_query) as query:
            result = run(Path(tmp), "reconciled", on_budget=saved.append)
            query.assert_called_once()
            self.assertEqual((result["attempts_left"], result["phase"]), (0, "unknown"))

    def test_two_bad_versions_block_delivery(self):
        with TemporaryDirectory() as tmp, patch("labs.delivery.EXPECTED", {"X": (99, 3)}):
            result = run(Path(tmp), "normal")
            self.assertEqual((result["phase"], result["action"], result["writes"]),
                             ("review", "review required", 0))
            self.assertEqual(result["selected"], "")

    def test_all_paths_in_both_dialects(self):
        for dialect in ["chat", "parts"]:
            for case, phase, count in [
                ("normal", "accepted", 1), ("revoked", "blocked", 0),
                ("deadline", "detached", 0), ("unknown", "unknown", 1),
                ("reconciled", "accepted", 1),
            ]:
                with self.subTest(case=case, dialect=dialect), TemporaryDirectory() as tmp:
                    r = run(Path(tmp), case, dialect)
                    self.assertEqual((r["phase"], r["writes"]), (phase, count))
                    expected = {"revoked": 2, "deadline": 2, "reconciled": 0}
                    self.assertEqual(r["attempts_left"], expected.get(case, 1))
                    self.assertEqual(r["selected"], "v2" if count else "")
                    self.assertEqual(r["versions"], [("v1", ("Y.duration",)), ("v2", ())]
                                     if count else [])
                    self.assertEqual(r["history"], "append only")
                    if case != "revoked":
                        self.assertEqual(r["schema_change"], "$.tools[1]" if dialect == "chat"
                                         else "$.functions[1]")
                    if not count:
                        self.assertFalse((Path(tmp) / "receiver.sqlite3").exists())

    def test_unqueryable_receiver_is_not_reconciled(self):
        with TemporaryDirectory() as tmp, patch("labs.__main__.reconcile") as query:
            self.assertEqual(run(Path(tmp), "unknown")["action"], "hold")
            query.assert_not_called()
