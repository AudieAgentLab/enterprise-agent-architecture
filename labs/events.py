"""Replay facts without repeating side effects. Run with python -m labs.events."""
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Event:
    task: str
    seq: int
    kind: str
    ref: str


@dataclass(frozen=True)
class State:
    task: str
    seq: int = 0
    phase: str = "new"
    command: str = ""
    versions: tuple[str, ...] = ()
    selected: str = ""
    operation: str = ""


TRANSITIONS = {
    ("new", "opened"): "ready",
    ("ready", "denied"): "blocked",
    ("ready", "started"): "running",
    ("running", "disconnected"): "detached",
    ("detached", "rejoined"): "running",
    ("running", "exited"): "collecting",
    ("detached", "exited"): "collecting",
    ("collecting", "saved"): "review",
    ("review", "saved"): "review",
    ("review", "selected"): "verified",
    ("verified", "submitted"): "submitting",
    ("submitting", "lost"): "unknown",
    ("submitting", "accepted"): "accepted",
    ("unknown", "accepted"): "accepted",
}


def apply(state, event):
    if event.task != state.task or event.seq != state.seq + 1:
        raise ValueError("wrong task or missing event")
    if not event.ref:
        raise ValueError("missing reference")
    key = state.phase, event.kind
    if key not in TRANSITIONS:
        raise ValueError(f"invalid transition {key}")
    changes = {}
    if event.kind == "started":
        changes["command"] = event.ref
    elif event.kind in {"disconnected", "rejoined", "exited"}:
        if event.ref != state.command:
            raise ValueError("not the original command")
    elif event.kind == "saved":
        if event.ref in state.versions:
            raise ValueError("duplicate version")
        changes["versions"] = state.versions + (event.ref,)
    elif event.kind == "selected":
        if event.ref not in state.versions:
            raise ValueError("version was never saved")
        changes["selected"] = event.ref
    elif event.kind == "submitted":
        changes["operation"] = event.ref
    elif event.kind in {"lost", "accepted"} and event.ref != state.operation:
        raise ValueError("unrelated receipt")
    return replace(state, seq=event.seq, phase=TRANSITIONS[key], **changes)


def append(path, state, kind, ref):
    """One writer per new log. The returned projection can be discarded."""
    event = Event(state.task, state.seq + 1, kind, ref)
    updated = apply(state, event)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(asdict(event)) + "\n")
    return updated


def replay(path, task, checkpoint=None):
    """Read a complete journal, verifying a supplied checkpoint at its boundary."""
    state = State(task)
    if checkpoint is not None and checkpoint.seq == 0 and checkpoint != state:
        raise ValueError("invalid initial checkpoint")
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            state = apply(state, Event(**json.loads(line)))
            if checkpoint and state.seq == checkpoint.seq and state != checkpoint:
                raise ValueError("checkpoint disagrees with journal")
    if checkpoint and not 0 <= checkpoint.seq <= state.seq:
        raise ValueError("checkpoint outside journal")
    return state


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        log = Path(tmp) / "events.jsonl"
        saved = append(log, State("T"), "opened", "source-v2")
        state = append(log, saved, "started", "job-1")
        append(log, state, "disconnected", "job-1")
        print(replay(log, "T", saved))
