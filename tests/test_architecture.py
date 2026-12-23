import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from labs import capacity, fencing, placement


class PlacementTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_draft_keeps_the_selected_rows_after_recycling(self):
        result = placement.handoff(self.root, "ready")
        self.assertTrue(result["fresh_input"])
        self.assertTrue(result["first_recycled"])
        self.assertTrue(result["second_recycled"])
        self.assertEqual((result["starts"], result["version"]), (1, "V3"))
        self.assertEqual(result["readback"], {"1": 30})
        self.assertEqual(json.loads((self.root / "artifacts/V3/report.json").read_bytes()),
                         {"1": 30})

    def test_expired_draft_never_falls_back_to_the_complete_table(self):
        result = placement.handoff(self.root, "expired")
        self.assertEqual((result["starts"], result["result"]), (0, "draft_expired"))
        self.assertFalse((self.root / "artifacts").exists())

    def test_revoked_draft_cannot_be_used_in_a_new_workspace(self):
        result = placement.handoff(self.root, "revoked")
        self.assertEqual((result["starts"], result["result"]), (0, "draft_access_revoked"))
        self.assertFalse((self.root / "artifacts").exists())

    def test_cached_bytes_still_require_access(self):
        owner = placement.Scope("user", "space", "run", "analysis")
        workspace = placement.Workspace(owner, "v1", self.root)
        _, item = placement.sources(self.root)
        path = self.root / workspace.stage(owner, "v1", item, {item.ref})
        original = path.read_bytes()
        path.write_bytes(b"edited")
        item.original.unlink()  # 没有远端来源可再次传输，授权集合保持不变。
        workspace.stage(owner, "v1", item, {item.ref})
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaisesRegex(PermissionError, "source_access_revoked"):
            workspace.stage(owner, "v1", item, set())

    def test_selected_original_contains_more_than_preview(self):
        result = placement.run(self.root)
        a, b = result["previews"]
        self.assertEqual(a["name"], b["name"])
        self.assertNotEqual(a["ref"], b["ref"])
        self.assertEqual(b["sample"]["amount"], "12")
        self.assertEqual(result["selected"], "S2-v3")
        self.assertEqual(result["path"], "input/S2-v3.csv")
        self.assertEqual((result["starts"], result["exit_code"]), (1, 0))
        self.assertEqual(result["readback"], {"1": 30, "2": 27})

    def test_saved_version_survives_recycling(self):
        old = self.root / "artifacts/V1/report.json"
        old.parent.mkdir(parents=True)
        old.write_bytes(b"{}")
        result = placement.run(self.root)
        self.assertTrue(result["recycled"])
        self.assertEqual(old.read_bytes(), b"{}")
        saved = self.root / "artifacts/V2/report.json"
        self.assertEqual(json.loads(saved.read_bytes()), result["readback"])

    def test_revocation_never_substitutes_the_namesake(self):
        result = placement.run(self.root, revoked=True)
        self.assertEqual(result["result"], "source_access_revoked")
        self.assertEqual(result["starts"], 0)
        self.assertFalse((self.root / "artifacts").exists())

    def test_change_prevents_reuse(self):
        result = placement.run(self.root, changed=True)
        self.assertEqual((result["starts"], result["result"]), (0, "environment_changed"))
        self.assertFalse((self.root / "artifacts").exists())

    def test_workspace_belongs_to_one_scope(self):
        owner = placement.Scope("user", "space", "run", "analysis")
        workspace = placement.Workspace(owner, "v1", self.root)
        item = next(placement.sources(self.root))
        for field in ("actor", "space", "execution", "branch"):
            with self.subTest(field=field):
                other = replace(owner, **{field: "other"})
                with self.assertRaisesRegex(PermissionError, "workspace_scope_mismatch"):
                    workspace.stage(other, "v1", item, {item.ref})
                self.assertFalse((self.root / "input").exists())

    def test_grant_for_another_version_does_not_transfer(self):
        owner = placement.Scope("user", "space", "run", "analysis")
        workspace = placement.Workspace(owner, "v1", self.root)
        _, item = placement.sources(self.root)
        with self.assertRaisesRegex(PermissionError, "source_access_revoked"):
            workspace.stage(owner, "v1", item, {"S2-v2"})
        self.assertFalse((self.root / "input").exists())


class PoolTests(unittest.TestCase):
    def test_bursts_and_conservation(self):
        traces = [[2, 1] * 12, ([18] + [0] * 11) * 2]
        for hold, expected in [(4, [0, 4]), (8, [4, 12])]:
            for arrivals, refused in zip(traces, expected):
                row = capacity.trace(arrivals, hold=hold)
                self.assertEqual(row["rejected"], refused)
                self.assertEqual(sum(row[k] for k in ("completed", "running", "queued", "rejected")), 36)
                self.assertLessEqual(row["slot_seconds"], 8 * 24)

    def test_queued_samples_without_started_jobs(self):
        row = capacity.trace([2, 0], slots=0)
        self.assertIsNone(row["max_started_wait"])
        self.assertEqual(row["oldest_queued_age"], 2)

    def test_charge_failed_work(self):
        self.assertEqual(capacity.Usage(1000, 900, 50, 4, 1, 10).units(), 1752)
        self.assertEqual(capacity.Usage(100, 10, 0, 2, 0, 0).units(), 390)


class FenceTests(unittest.TestCase):
    def test_only_late_before_install_is_unsafe_after_announcement(self):
        rows = list(fencing.histories(False))
        self.assertEqual(len(rows), 6)
        self.assertEqual([r["order"] for r in rows if r["stale_after_handoff"]],
                         [("announce", "late", "install")])

    def test_fence_before_handoff(self):
        rows = list(fencing.histories(True))
        self.assertEqual(len(rows), 3)
        self.assertFalse(any(r["stale_after_handoff"] for r in rows))
        self.assertTrue(any(r["value"] == "old result" for r in rows))

    def test_reordered_install_cannot_lower_epoch(self):
        store = fencing.Resource()
        store.advance(2)
        store.advance(1)
        self.assertFalse(store.update(1, "stale"))
        self.assertTrue(store.update(2, "verified"))
