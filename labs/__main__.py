"""One synthetic report task. No external service required."""
import argparse
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.capabilities import resolve
from examples.recovery import prepare, submit_once, lookup_count, reconcile
from . import adapters, delivery, events, loading, request_diff, resume, retrieval

CASES = ("normal", "revoked", "deadline", "unknown", "reconciled")


def run(root, case, dialect="chat", *, on_commit=None, before_read=None,
        on_budget=None, on_started=None, on_audit=None):
    """Use a fresh temporary directory per experiment. Return auditable facts."""
    if case not in CASES:
        raise ValueError("unknown case")
    log = root / "trace.jsonl"
    task = "report-42"
    state = events.append(log, events.State(task), "opened", "report")
    report = {"case": case, "writes": 0, "versions": []}
    budget = resume.Budget(40, 2)

    def spend_attempt(now):
        nonlocal budget
        budget = budget.consume(now)
        if on_budget is not None:
            on_budget(budget)

    def finish(action):
        restored = events.replay(log, task, state)
        return {**report, "action": action, "events": restored.seq,
                    "phase": restored.phase, "selected": restored.selected,
                    "attempts_left": budget.attempts}

    tools = loading.catalog()
    actor = loading.ACTOR
    work = loading.run(tools, actor, ["search"], lazy=True)
    report["search_loads"] = work.loads
    result = retrieval.fixture()
    # The active policy is a synthetic task requirement, not an online relevance score.
    source = retrieval.Source("public", "policy", 2)
    if source not in result.hits:
        return finish("missing source")
    report["source"] = f"{source.library}/{source.doc}@{source.version}"
    loaded = [loading.definition(tools["search"])]
    history = [("user", "Create the report", None)]
    before = adapters.encode(dialect, loaded, history)
    history += [("assistant", "search", "A"), ("tool", report["source"], "A")]
    after = adapters.encode(dialect, loaded, history)
    report["history"] = request_diff.compare(before, after).kind
    pinned_version = tools["report"].version
    if case == "revoked":
        tools["report"] = replace(tools["report"], enabled=False)
    permission = resolve(tools, actor, "report", pinned_version, "execute")
    if permission != "eligible":
        state = events.append(log, state, "denied", "report")
        return finish("stop before dispatch")

    expanded = adapters.encode(dialect, loaded + [loading.definition(tools["report"])], history)
    report["schema_change"] = request_diff.compare(after, expanded).path
    command = "workspace-1/job-7"
    checkpoint = events.append(log, state, "started", command)
    if on_started is not None:
        on_started(log)
    events.append(log, checkpoint, "disconnected", command)
    state = events.replay(log, task, checkpoint)
    now = 40 if case == "deadline" else 32
    action = resume.decide(state, budget, now, authorized=True, observed=(command, "running"))
    if action != "follow":
        return finish(action)
    spend_attempt(now)
    report["resume"] = action
    state = events.append(log, state, "rejoined", command)
    state = events.append(log, state, "exited", command)
    files = {}
    for version, path in delivery.generate(root):
        files[version] = path
        state = events.append(log, state, "saved", version)
        if before_read is not None:
            before_read(version, path)
        audit = delivery.inspect(files, version, set(files), delivery.EXPECTED)
        report["versions"].append((version, audit.errors))
        if on_audit is not None:
            on_audit(audit)
        if not audit.errors:
            state = events.append(log, state, "selected", version)
            break
    if not state.selected:
        return finish("review required")

    prepare(root)
    operation = f"{task}/{state.selected}/destination"
    state = events.append(log, state, "submitted", operation)
    lost = case in {"unknown", "reconciled"}
    submit_once(root, operation, lose_reply=lost, on_commit=on_commit)
    if lost:
        state = events.append(log, state, "lost", operation)
        now = 36
        action = resume.decide(state, budget, now, authorized=True, can_lookup=case != "unknown")
        if action == "lookup":
            spend_attempt(now)
            if reconcile(root, operation) == "accepted":
                state = events.append(log, state, "accepted", operation)
    else:
        state = events.append(log, state, "accepted", operation)
        action = "keep receipt"
    # White-box test oracle only. This observation never drives the decision above.
    report["writes"] = lookup_count(root, operation)
    return finish(action)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, default="normal")
    parser.add_argument("--dialect", choices=["chat", "parts"], default="chat")
    parser.add_argument("--trace", action="store_true", help="print the synthetic event journal")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        results = run(root, args.case, args.dialect)
        if args.trace:
            print((root / "trace.jsonl").read_text(encoding="utf-8"), end="")
        for key, value in results.items():
            print(f"{key}: {value}")


if __name__ == "__main__":
    main()
