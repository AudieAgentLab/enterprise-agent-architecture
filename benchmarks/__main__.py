"""Compare observable outcomes under fixed workloads. All inputs are synthetic."""
import argparse
import json
import platform
import sys
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from examples.context_window import Turn, project
from labs import adapters, delivery, faults, loading, request_diff, retrieval
from labs.scheduler import Job, Limit, Scheduler


def history():
    # The same evidence appears in a source read and its dependent calculation.
    archive = (Turn("A", "inspect", "2 columns", 4, frozenset({"S"})),
               Turn("B", "compute", "sum=42", 3, frozenset({"S"})),
               Turn("C", "format", "CSV", 2))
    tools = [loading.definition(loading.catalog()["report"])]
    previous = []
    for turn in archive:
        previous.extend([("user", turn.request, None), ("assistant", turn.reply, None)])
    base = adapters.encode("chat", tools, previous)
    rows = {}
    for label, units, scope in [("append", 12, {"S"}), ("compact", 8, {"S"}),
                                ("revoke", 12, set())]:
        selected, reason = project(archive, units, 3, scope)
        messages = previous[2 * (len(archive) - len(selected)):] + [("user", "Deliver", None)]
        current = adapters.encode("chat", tools, messages)
        diff = request_diff.compare(base, current)
        rows[label] = dict(retained=[t.name for t in selected], boundary=reason,
                           request_bytes=len(request_diff.wire(current)),
                           common_bytes=diff.common_bytes, first_change=diff.path)
    return rows


def discovery():
    rows = {}
    for extra in (0, 12):
        catalog = loading.catalog(extra)
        for label, calls in [("mixed", ["search", "report", "report"]),
                             ("repeat", ["search", "search"])]:
            full, lazy = [loading.run(catalog, loading.ACTOR, calls, lazy=x)
                          for x in (False, True)]
            rows[f"{len(catalog)}-{label}"] = dict(full=full.request_bytes,
                progressive=lazy.request_bytes, additional_loads=lazy.loads)
    return rows


def nearest_rank(samples, fraction):
    return sorted(samples)[ceil(fraction * len(samples)) - 1] if samples else None


def simulate(policy, estimate, horizon=60):
    """One non-preemptive slot. A arrives first. Both queues are full at tick 0."""
    pool = Scheduler({"A": Limit(2, 1, 24), "B": Limit(1, 1, 24)},
                     slots=1, sandboxes=1, waiting=48, ttl=8, policy=policy)
    duration = {"A": 4, "B": 1}
    rejected = Counter()
    starts = {"A": [], "B": []}
    occupied = Counter()
    done = Counter()
    for t in starts:
        for j in range(26):
            status = pool.submit(Job(t, str(j), "session", 1000, estimate if t == "A" else 1))
            if status != "queued":
                rejected[t] += 1
    active = None
    for tick in range(horizon):
        pool.advance(tick)
        if active is None:
            active = pool.dispatch("worker")
            if active is None:
                break
            tenant = active.job.tenant
            starts[tenant].append(tick)
            stop = tick + duration[tenant]
        occupied[tenant] += 1
        if tick + 1 == stop:
            pool.advance(stop)
            if not pool.complete(active, "exited"):
                raise RuntimeError("lost lease in fixed-duration trace")
            done[tenant] += 1
            active = None
    return {t: dict(first_tick=s[0] if s else None, p95_started=nearest_rank(s, .95),
                    started=len(s), finished=done[t], slot_ticks=occupied[t],
                    in_flight=len(s)-done[t], waiting=24-len(s), rejected=rejected[t])
            for t, s in starts.items()}


def schedule():
    return {"fifo": simulate("fifo", 1), "weighted_count": simulate("weighted", 1),
            "weighted_cost": simulate("weighted", 4), "overestimate": simulate("weighted", 8)}


def quality():
    results = {}
    for name, hit in [("k1", retrieval.fixture(k=1)), ("k2", retrieval.fixture(k=2)),
                      ("revoked", retrieval.fixture(set()))]:
        results[name] = dict(recall=hit.recall, rr=hit.reciprocal_rank, visible=len(hit.hits))
    with TemporaryDirectory() as tmp:
        versions = dict(delivery.generate(Path(tmp)))
        results["file_errors"] = {key: list(delivery.inspect(versions, key, set(versions),
                                                          delivery.EXPECTED).errors)
                                  for key in versions}
    return results


def recovery():
    rows = {}
    for case in faults.SCENARIOS:
        with TemporaryDirectory() as tmp:
            r = faults.experiment(Path(tmp), case)
        rows[case] = dict(phase=r.final_phase, action=r.action, before=r.before_writes,
                          after=r.after_writes, next_tenant=r.next_tenant,
                          attempts_left=r.attempts_left, catch_up=list(r.resumed_events))
    return rows


SUITES = {"history": history, "discovery": discovery, "schedule": schedule,
          "quality": quality, "recovery": recovery}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=SUITES)
    parser.add_argument("--repeat", type=int, default=1, help="include local timing for N runs when N > 1")
    parser.add_argument("--check", action="store_true", help="compare deterministic fields with baseline")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    baseline = {}
    if args.check:
        baseline = json.loads(Path(__file__).with_name("baseline.json").read_text(encoding="utf8"))
    data, timings, different = {}, {}, set()
    for key in [args.suite] if args.suite else SUITES:
        samples = []
        for _ in range(args.repeat):
            start = perf_counter()
            result = SUITES[key]()
            samples.append((perf_counter() - start) * 1000)
            if (args.check and result != baseline.get(key)) or (key in data and data[key] != result):
                different.add(key)
            data[key] = result
        if args.repeat > 1:
            timings[key] = dict(median_ms=round(median(samples), 3),
                                p95_ms=round(nearest_rank(samples, .95), 3))
    if args.check and not args.suite:
        different.update(set(baseline) - set(data))
    if timings:
        data["local_timing"] = dict(repeats=args.repeat, python=platform.python_version(),
                                    system=platform.system(), suites=timings)
    print(json.dumps(data, indent=2, sort_keys=True))
    if different:
        sys.exit("Unexpected outcomes in " + ", ".join(sorted(different)))


if __name__ == "__main__":
    main()
