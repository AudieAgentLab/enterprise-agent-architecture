"""A deterministic single-writer scheduler. Time is supplied by the experiment."""
import argparse
from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction


@dataclass(frozen=True)
class Limit:
    weight: int
    slots: int
    waiting: int


@dataclass(frozen=True)
class Job:
    tenant: str
    name: str
    session: str
    deadline: int
    cost: int = 1
    sandbox: bool = True

    @property
    def key(self):
        return self.tenant, self.name

    @property
    def lock(self):
        return self.tenant, self.session


@dataclass(frozen=True)
class Lease:
    job: Job
    owner: str
    generation: int
    until: int


class Scheduler:
    """In-memory admission and ownership model, with one serialized decision maker."""

    def __init__(self, limits, *, slots, sandboxes, waiting, ttl=5, policy="weighted"):
        if min(slots, waiting, ttl) <= 0 or sandboxes < 0 or policy not in {"weighted", "fifo"}:
            raise ValueError("invalid pool")
        if any(min(q.weight, q.slots, q.waiting) <= 0 for q in limits.values()):
            raise ValueError("invalid tenant limit")
        self.limits = dict(limits)
        self.slots, self.sandboxes, self.waiting = slots, sandboxes, waiting
        self.policy, self.ttl = policy, ttl
        self.queue = []
        self.active = {}
        self.closed = {}
        self.service = {t: Fraction(0) for t in limits}
        self.floor = Fraction(0)
        self.now = 0

    def advance(self, now):
        if now < self.now:
            raise ValueError("clock moved backwards")
        self.now = now
        for job in self.queue:
            if job.deadline <= now:
                self.closed[job.key] = "expired in queue"
        self.queue = [j for j in self.queue if j.deadline > now]

    def submit(self, job):
        limit = self.limits.get(job.tenant)
        if limit is None:
            return "unknown tenant"
        if job.cost <= 0 or (job.sandbox and self.sandboxes == 0):
            return "invalid demand"
        if job.deadline <= self.now:
            return "expired"
        if job.key in self.active or job.key in self.closed or any(
                item.key == job.key for item in self.queue):
            return "duplicate"
        backlog = sum(item.tenant == job.tenant for item in self.queue)
        if backlog >= limit.waiting:
            return "tenant full"
        if len(self.queue) >= self.waiting:
            return "pool full"
        if not backlog:
            # An idle tenant does not bank unused scheduling credit.
            self.service[job.tenant] = max(self.floor, self.service[job.tenant])
        self.queue.append(job)
        return "queued"

    def dispatch(self, owner):
        if len(self.active) >= self.slots:
            return None
        busy = [lease.job for lease in self.active.values()]
        counts = Counter(j.tenant for j in busy)
        free_boxes = self.sandboxes - sum(j.sandbox for j in busy)
        seen = {j.lock for j in busy}
        eligible = []
        for index, job in enumerate(self.queue):
            if job.lock in seen:
                continue
            # A later request must not jump over a blocked predecessor in this session.
            seen.add(job.lock)
            if counts[job.tenant] >= self.limits[job.tenant].slots:
                continue
            if job.sandbox and not free_boxes:
                continue
            priority = self.service[job.tenant] if self.policy == "weighted" else 0
            eligible.append((priority, index))
        if not eligible:
            return None
        _, index = min(eligible)
        job = self.queue.pop(index)
        tenant = job.tenant
        self.floor = max(self.floor, self.service[tenant])
        self.service[tenant] += Fraction(job.cost, self.limits[tenant].weight)
        lease = Lease(job, owner, 1, min(self.now + self.ttl, job.deadline))
        self.active[job.key] = lease
        return lease

    def renew(self, lease):
        current = self.active.get(lease.job.key)
        if current != lease or self.now >= current.until or self.now >= lease.job.deadline:
            return None
        updated = replace(current, until=min(self.now + self.ttl, current.job.deadline))
        self.active[current.job.key] = updated
        return updated

    def takeover(self, observed, owner):
        """Transfer observation rights only. No new execution is dispatched."""
        current = self.active.get(observed.job.key)
        if current != observed or self.now < current.until:
            return None
        # Past the deadline only local exit accounting is allowed.
        until = self.now + self.ttl
        if self.now < current.job.deadline:
            until = min(until, current.job.deadline)
        new = replace(current, owner=owner, generation=current.generation + 1, until=until)
        self.active[current.job.key] = new
        return new

    def complete(self, lease, outcome):
        """Only a current owner with terminal execution evidence can free a slot."""
        if outcome not in {"exited", "not started", "cancelled by executor"}:
            return False
        if self.active.get(lease.job.key) != lease or self.now >= lease.until:
            return False
        del self.active[lease.job.key]
        self.closed[lease.job.key] = outcome
        return True


def compare(policy, weight, count, a_cost=1):
    """Hold supply, arrival order and job cost fixed. Only selection changes."""
    limits = {"A": Limit(weight, 1, count), "B": Limit(1, 1, count)}
    pool = Scheduler(limits, slots=1, sandboxes=1, waiting=count * 2, policy=policy)
    for tenant in limits:
        for index in range(count):
            job = Job(tenant, str(index), "shared-name", count + 1,
                      cost=a_cost if tenant == "A" else 1)
            if pool.submit(job) != "queued":
                raise RuntimeError("invalid comparison workload")
    order = []
    for tick in range(count):
        pool.advance(tick)
        lease = pool.dispatch("worker")
        order.append(lease.job.tenant)
        pool.advance(tick + 1)
        if not pool.complete(lease, "exited"):
            raise RuntimeError("lost comparison lease")
    return "".join(order)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weight", type=int, default=2)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--a-cost", type=int, default=1, help="estimated cost of each A job")
    args = parser.parse_args()
    if min(args.weight, args.steps, args.a_cost) < 1:
        parser.error("weight, steps and cost must be positive")
    for policy in ("fifo", "weighted"):
        order = compare(policy, args.weight, args.steps, args.a_cost)
        first = order.find("B")
        print(policy, order, "A", order.count("A"), "B", order.count("B"),
              "first B tick", first if first >= 0 else "not observed")
    pool = Scheduler({"A": Limit(2, 1, 1), "B": Limit(1, 1, 2)},
                     slots=2, sandboxes=1, waiting=2)
    print("admission:", [pool.submit(Job(t, str(i), "session", 20))
                         for i, t in enumerate("AABB")])
    original = pool.dispatch("worker-1")
    pool.advance(5)
    successor = pool.takeover(original, "worker-2")
    print("stale completion:", pool.complete(original, "exited"))
    print("confirmed:", pool.complete(successor, "exited"))
    print("next tenant:", pool.dispatch("worker-2").job.tenant)


if __name__ == "__main__":
    main()
