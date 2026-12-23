import unittest
from dataclasses import replace
from random import Random

from labs.scheduler import Job, Limit, Scheduler, compare


def pool(**overrides):
    options = {"slots": 3, "sandboxes": 1, "waiting": 6, "ttl": 5}
    return Scheduler({"A": Limit(2, 2, 4), "B": Limit(1, 1, 3)}, **(options | overrides))


class AllocationTests(unittest.TestCase):
    def test_fixed_supply_and_weighted_share(self):
        self.assertEqual(compare("fifo", 2, 12), "A" * 12)
        for weight in (1, 2, 3, 5):
            trace = compare("weighted", weight, 20 * (weight + 1))
            self.assertEqual(trace.count("B"), 20)

    def test_cost_changes_selection(self):
        order = compare("weighted", 2, 12, a_cost=4)
        self.assertEqual(order, "ABB" * 4)
        self.assertEqual(4 * order.count("A"), 2 * order.count("B"))

    def test_two_limits_and_expiry(self):
        scheduler = pool(waiting=5)
        for i in range(4):
            self.assertEqual(scheduler.submit(Job("A", str(i), "q", 2)), "queued")
        self.assertEqual(scheduler.submit(Job("A", "4", "q", 10)), "tenant full")
        job = Job("B", "0", "q", 10)
        self.assertEqual(scheduler.submit(job), "queued")
        self.assertEqual(scheduler.submit(replace(job, name="1")), "pool full")
        scheduler.advance(2)
        self.assertEqual(len(scheduler.closed), 4)
        self.assertEqual(scheduler.dispatch("x").job, job)
        self.assertEqual(scheduler.submit(job), "duplicate")
        self.assertEqual(scheduler.submit(Job("A", "0", "q", 3)), "duplicate")

    def test_session_and_tenant_boundaries(self):
        scheduler = pool(sandboxes=3)
        for job in [Job("A", "1", "s", 20), Job("A", "2", "s", 20),
                    Job("B", "1", "s", 20), Job("A", "3", "t", 20)]:
            scheduler.submit(job)
        leases = [scheduler.dispatch(str(i)) for i in range(3)]
        self.assertEqual([x.job.key for x in leases], [("A", "1"), ("B", "1"), ("A", "3")])
        self.assertTrue(scheduler.complete(leases[0], "exited"))
        self.assertEqual(scheduler.dispatch("new").job.name, "2")

    def test_sandbox_shortage_preserves_session_order(self):
        scheduler = pool()
        scheduler.submit(Job("A", "box", "s", 10))
        box = scheduler.dispatch("1")
        scheduler.submit(Job("B", "box", "s", 10))
        scheduler.submit(Job("B", "later", "s", 10, sandbox=False))
        scheduler.submit(Job("B", "other", "t", 10, sandbox=False))
        self.assertEqual(scheduler.dispatch("2").job.name, "other")
        self.assertIsNone(scheduler.dispatch("3"))
        scheduler.complete(box, "exited")
        self.assertIsNone(scheduler.dispatch("4"))  # B is at its own slot cap.

    def test_renewal_beats_outdated_scan(self):
        scheduler = pool()
        scheduler.submit(Job("A", "1", "s", 10))
        scanned = scheduler.dispatch("first")
        scheduler.advance(4)
        renewed = scheduler.renew(scanned)
        scheduler.advance(5)
        self.assertIsNone(scheduler.takeover(scanned, "second"))
        self.assertFalse(scheduler.complete(scanned, "exited"))
        self.assertTrue(scheduler.complete(renewed, "exited"))

    def test_no_slot_reuse_on_timeout_alone(self):
        scheduler = pool(slots=1)
        scheduler.submit(Job("A", "1", "s", 5))
        scheduler.submit(Job("B", "1", "s", 20))
        old = scheduler.dispatch("old")
        scheduler.advance(5)
        self.assertIsNone(scheduler.dispatch("new"))
        self.assertIsNone(scheduler.renew(old))
        lease = scheduler.takeover(old, "new")
        self.assertEqual(lease.generation, 2)
        self.assertIsNone(scheduler.takeover(old, "third"))
        self.assertIsNone(scheduler.renew(lease))
        self.assertFalse(scheduler.complete(old, "exited"))
        self.assertFalse(scheduler.complete(lease, "unknown"))
        self.assertTrue(scheduler.complete(lease, "exited"))
        self.assertFalse(scheduler.complete(lease, "exited"))
        self.assertEqual(scheduler.dispatch("new").job.tenant, "B")

    def test_bad_inputs_and_deadlines(self):
        scheduler = pool()
        scheduler.advance(7)
        with self.assertRaises(ValueError):
            scheduler.advance(6)
        self.assertEqual(scheduler.submit(Job("X", "1", "a", 9)), "unknown tenant")
        self.assertEqual(scheduler.submit(Job("A", "1", "a", 7)), "expired")
        self.assertEqual(scheduler.submit(Job("A", "1", "a", 9, cost=0)), "invalid demand")

    def test_mixed_load_invariants(self):
        rng = Random(42)
        scheduler = pool()
        for tick in range(120):
            scheduler.advance(tick)
            for lease in list(scheduler.active.values()):
                if tick >= lease.until:
                    lease = scheduler.takeover(lease, "reconciler")
                if rng.random() < 0.5:
                    scheduler.complete(lease, "exited")
            for n in range(3):
                scheduler.submit(Job(rng.choice("AB"), f"{tick}-{n}", str(rng.randrange(3)),
                                     tick + rng.randint(1, 6), rng.randint(1, 4), rng.choice([True, False])))
            while scheduler.dispatch("worker") is not None:
                pass
            jobs = [x.job for x in scheduler.active.values()]
            self.assertLessEqual(len(jobs), scheduler.slots)
            self.assertLessEqual(sum(j.sandbox for j in jobs), scheduler.sandboxes)
            self.assertEqual(len(jobs), len({j.lock for j in jobs}))
            self.assertLessEqual(len(scheduler.queue), scheduler.waiting)
            for name, quota in scheduler.limits.items():
                self.assertLessEqual(sum(j.tenant == name for j in jobs), quota.slots)
                self.assertLessEqual(sum(j.tenant == name for j in scheduler.queue), quota.waiting)
