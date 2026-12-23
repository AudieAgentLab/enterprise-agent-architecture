"""Inject faults into the offline report task, then verify independent evidence."""
import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.recovery import lookup_count, reconcile, status
from . import events, resume
from .scheduler import Job, Limit, Scheduler


# Only the experiment's own short-lived Python child terminates at a commit point.
INTERRUPTED = 75
CUTS = {"intent": "intent", "receiver": "receiver", "receipt": "receipt",
        "partition": "receiver", "revoked": "receiver", "deadline": "receiver"}
SCENARIOS = ("control", "client_left", "damaged", *CUTS)


def read_progress(log, task, after=0):
    """A short-lived read-only viewer. The cursor belongs to the viewer alone."""
    with log.open(encoding="utf-8") as stream:
        for line in stream:
            event = events.Event(**json.loads(line))
            if event.task == task and event.seq > after:
                yield event


def _worker(root, scenario):
    from .__main__ import run

    def cut(point):
        if CUTS.get(scenario) == point:
            os._exit(INTERRUPTED)

    def damage(version, path):
        if scenario == "damaged" and version == "v2":
            # Preserve the header while removing the last data row before readback.
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")

    def disconnect_viewer(log):
        # The viewer closes its file after 'started'. Execution never reads this cursor.
        seen = list(read_progress(log, "report-42"))
        (root / "viewer.cursor").write_text(str(seen[-1].seq), encoding="utf-8")

    def report_audit(audit):
        # 仅供父进程观察。故障点可能直接退出，逐版刷新已完成的检查。
        print(json.dumps(asdict(audit)), flush=True)

    run(root, "normal", on_commit=cut, before_read=damage,
        on_audit=report_audit,
        on_budget=lambda budget: save_budget(root, budget),
        on_started=disconnect_viewer if scenario == "client_left" else None)


def save_budget(root, budget):
    """Single recovery owner. Commit remaining allowance before an external read."""
    pending = root / "budget.tmp"
    pending.write_text(json.dumps(asdict(budget)), encoding="utf-8")
    pending.replace(root / "budget.json")


def read_budget(root):
    return resume.Budget(**json.loads((root / "budget.json").read_text(encoding="utf-8")))


def execute(root, scenario):
    """Run inside a fresh directory supplied by the parent lab."""
    child = subprocess.run(
        [sys.executable, "-B", "-E", "-s", "-c",
         "import sys; from pathlib import Path; from labs.faults import _worker; "
         "_worker(Path(sys.argv[1]), sys.argv[2])", str(root.resolve()), scenario],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True, text=True, timeout=30,
    )
    expected = INTERRUPTED if scenario in CUTS else 0
    if child.returncode != expected:
        raise RuntimeError(f"worker returned {child.returncode}, expected {expected}: {child.stderr}")
    audits = [json.loads(line) for line in child.stdout.splitlines()]
    return child.returncode, {row["version"]: tuple(row["errors"]) for row in audits}


def recover(log, state, *, authorized, can_lookup, now, budget):
    """The recovery path has no submission function. Only confirmed facts advance it."""
    if state.phase == "review":
        return state, "review", budget
    action = resume.decide(state, budget, now, authorized=authorized, can_lookup=can_lookup)
    if action in {"lookup", "hold"} and status(log.parent, state.operation) == "accepted":
        confirmed = events.append(log, state, "accepted", state.operation)
        return confirmed, "local", budget
    if action != "lookup":
        return state, action, budget
    budget = budget.consume(now)
    save_budget(log.parent, budget)
    if reconcile(log.parent, state.operation) == "accepted":
        state = events.append(log, state, "accepted", state.operation)
    return state, action, budget


@dataclass(frozen=True)
class Evidence:
    scenario: str
    exit_code: int
    command: str
    audit_errors: dict[str, tuple[str, ...]]
    phase_before: str
    ledger_before: str
    action: str
    final_phase: str
    selected: str
    before_writes: int
    after_writes: int
    attempts_left: int
    next_tenant: str
    viewer_cursor: int | None
    resumed_events: tuple[int, ...]


def observe(root, state):
    """Test-only receiver view. Never feed these values to recovery."""
    if not state.operation:
        if (root / "receiver.sqlite3").exists():
            raise AssertionError("receiver initialized before file selection")
        return "absent", 0
    return status(root, state.operation), lookup_count(root, state.operation)


def experiment(root, scenario):
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    # Two tenants have the same task and session names but distinct ownership.
    pool = Scheduler({"A": Limit(1, 1, 1), "B": Limit(1, 1, 1)},
                     slots=1, sandboxes=1, waiting=2, ttl=6)
    pool.advance(31)
    for tenant, deadline in [("A", 40), ("B", 50)]:
        if pool.submit(Job(tenant, "report-42", "S", deadline)) != "queued":
            raise AssertionError("invalid fixture")
    original = pool.dispatch("worker-1")
    exit_code, audit_errors = execute(root, scenario)
    log = root / "trace.jsonl"
    initial = events.replay(log, original.job.name)
    ledger, before = observe(root, initial)
    now = 40 if scenario == "deadline" else 38 if exit_code else 36
    pool.advance(now)
    if exit_code:
        if pool.dispatch("worker-2") is not None:
            raise AssertionError("expired lease released an unconfirmed slot")
        owner = pool.takeover(original, "worker-2")
        if owner is None or pool.complete(original, "exited"):
            raise AssertionError("stale owner could change active allocation")
    else:
        owner = original
    budget = read_budget(root)
    if budget.deadline != original.job.deadline:
        raise ValueError("inconsistent task deadline")
    state, action, remaining = recover(
        log, initial, authorized=scenario != "revoked", can_lookup=scenario != "partition",
        now=now, budget=budget,
    )
    final = events.replay(log, original.job.name, state)
    _, after = observe(root, final)
    # subprocess.run observed worker termination. Only compute capacity is freed.
    if not pool.complete(owner, "exited"):
        raise AssertionError("worker exit did not release the compute slot")
    following = pool.dispatch("worker-2")
    cursor, resumed = None, ()
    if scenario == "client_left":
        cursor = int((root / "viewer.cursor").read_text(encoding="utf-8"))
        resumed = tuple(e.seq for e in read_progress(log, final.task, cursor))
    return Evidence(scenario, exit_code, initial.command, audit_errors,
                    initial.phase, ledger, action, final.phase,
                    final.selected, before, after, remaining.attempts,
                    following.job.tenant if following else "none", cursor, resumed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=SCENARIOS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    for name in ([args.case] if args.case else SCENARIOS):
        with TemporaryDirectory() as path:
            result = experiment(Path(path), name)
        if args.json:
            print(json.dumps(asdict(result)))
        else:
            print(f"{name:10} {result.ledger_before:11} {result.action:9} "
                  f"{result.final_phase:11} writes={result.before_writes}->{result.after_writes} "
                  f"next={result.next_tenant}")
            if result.viewer_cursor is not None:
                print("  viewer left at", result.viewer_cursor, "received on return", result.resumed_events)


if __name__ == "__main__":
    main()
