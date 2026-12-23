"""Race independent observers over one interrupted report in a temporary directory."""
import argparse
import json
import multiprocessing as mp
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.recovery import lookup_count, status
from . import events, faults, leases

CASES = ("receiver", "intent", "receipt", "renewed", "paused", "charged",
         "rollback", "partition", "revoked", "deadline")
KEY = ("tenant-A", "workspace-1")
CTX = mp.get_context("spawn")
TIMEOUT = 45


def crash():
    os._exit(faults.INTERRUPTED)


def receive(pipe):
    if not pipe.poll(TIMEOUT):
        raise TimeoutError("replica checkpoint timed out")
    return pipe.recv()


def leader(pipe, path, case, state, budget, receipt):
    ticket = leases.acquire(path, KEY, "original", None)
    if not leases.stage(path, ticket, state, budget, authorized=case != "revoked",
                        available=case != "partition", local_receipt=receipt):
        raise RuntimeError("failed to import original checkpoint")
    if case in {"charged", "paused"}:
        if leases.reserve(path, ticket, state) != "lookup":
            raise RuntimeError("missing original query permit")
        if case == "charged":
            crash()
        if lookup_count(path.parent, state.operation) != 1:
            raise RuntimeError("expected a matching receipt")
    if case not in {"paused", "renewed"}:
        crash()
    pipe.send("ready")
    receive(pipe)
    if case == "renewed":
        pipe.send(leases.renew(path, ticket))
    else:
        # Delayed result after takeover, issued under the original epoch.
        pipe.send(leases.publish(path, ticket, state.operation))


def contender(pipe, path, name, state):
    observed = leases.snapshot(path, KEY)
    pipe.send((os.getpid(), observed))
    receive(pipe)
    ticket = leases.acquire(path, KEY, name, observed)
    if ticket is None:
        pipe.send("lost")
        return
    action = leases.reserve(path, ticket, state)
    accepted = action == "local"
    if action == "lookup":
        accepted = lookup_count(path.parent, state.operation) == 1
    if accepted and not leases.publish(path, ticket, state.operation):
        raise RuntimeError("winner failed to publish")
    pipe.send(action)


def rollback(pipe, path, observed):
    leases.acquire(path, KEY, "uncommitted", observed, before_commit=crash)
    raise RuntimeError("cut point was not reached")


def joined(process, expected):
    process.join(TIMEOUT)
    if process.exitcode != expected:
        raise RuntimeError(f"{process.name} returned {process.exitcode}, expected {expected}")


@contextmanager
def group():
    """Own only the children created for this experiment."""
    members = []

    def start(target, *args):
        parent, child = CTX.Pipe()
        process = CTX.Process(target=target, args=(child, *args), name=target.__name__)
        process.start()
        child.close()
        members.append((process, parent))
        return process, parent

    try:
        yield start
    finally:
        for process, pipe in members:
            if process.is_alive():
                process.terminate()
            process.join()
            process.close()
            pipe.close()


def race(root, case, replicas):
    # The first crash is at a real commit point in the original report.
    faults.execute(root, case if case in ("intent", "receipt") else "receiver")
    state = events.replay(root / "trace.jsonl", "report-42")
    budget = faults.read_budget(root)
    receipt = status(root, state.operation) == "accepted"
    before = lookup_count(root, state.operation)  # Test observer only.
    path = root / "authority.sqlite3"
    leases.create(path)
    with group() as start:
        owner, control = start(leader, path, case, state, budget, receipt)
        if case in ("renewed", "paused"):
            if receive(control) != "ready":
                raise RuntimeError("missing leader checkpoint")
        else:
            joined(owner, faults.INTERRUPTED)
        initial = leases.snapshot(path, KEY)
        racers = [start(contender, path, f"r{i}", state) for i in range(replicas)]
        # Barrier: every replica has read the exact same pre-renewal generation.
        snapshots = [receive(pipe) for _, pipe in racers]
        if any(ticket != initial for _, ticket in snapshots):
            raise RuntimeError("inconsistent initial snapshots")
        if case == "renewed":
            leases.advance(path, 35)
            control.send("renew")
            if not receive(control):
                raise RuntimeError("renewal failed")
            joined(owner, 0)
        leases.advance(path, 40 if case == "deadline" else 36)
        if case == "rollback":
            interrupted, _ = start(rollback, path, initial)
            joined(interrupted, faults.INTERRUPTED)
            if leases.snapshot(path, KEY) != initial:
                raise RuntimeError("uncommitted takeover survived")
        for _, pipe in racers:
            pipe.send("go")
        results = [receive(pipe) for _, pipe in racers]
        for process, _ in racers:
            joined(process, 0)
        stale = None
        if case == "paused":
            control.send("publish")
            stale = receive(control)
            joined(owner, 0)

    final = leases.report(path, KEY)
    current = leases.snapshot(path, KEY)
    winners = [r for r in results if r != "lost"]
    return dict(case=case, replicas=len(set(pid for pid, _ in snapshots)),
                winners=len(winners), epoch=current.epoch, until=current.until,
                action=winners[0] if winners else "none", late_publication=stale,
                writes=[before, lookup_count(root, state.operation)], **final)


def experiment(case, replicas=3):
    with TemporaryDirectory() as tmp:
        return race(Path(tmp), case, replicas)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--replicas", type=int, choices=range(2, 9), default=3)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--json", action="store_true", help="include committed audit history")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("repeat must be positive")
    for _ in range(args.repeat):
        for case in ([args.case] if args.case else CASES):
            row = experiment(case, args.replicas)
            if args.json:
                print(json.dumps(row))
            else:
                print(f"{case:10} winners={row['winners']}/{row['replicas']} "
                      f"epoch={row['epoch']} {row['action']:7} {row['phase']:10} "
                      f"budget={row['attempts_left']} writes={row['writes']} "
                      f"late={row['late_publication']}")


if __name__ == "__main__":
    main()
