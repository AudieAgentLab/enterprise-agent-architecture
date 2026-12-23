"""Choose a recovery action, without submitting a new command."""
from dataclasses import dataclass, replace

from .events import State


@dataclass(frozen=True)
class Budget:
    deadline: int
    attempts: int

    def consume(self, now):
        if now >= self.deadline or self.attempts <= 0:
            raise TimeoutError("existing budget exhausted")
        return replace(self, attempts=self.attempts - 1)


def decide(state, budget, now, *, authorized, observed=None, can_lookup=True):
    """Observed is (workspace-qualified command identity, status), if available."""
    if state.phase == "accepted":
        return "finished"
    if not authorized:
        return "blocked"
    if now >= budget.deadline or budget.attempts <= 0:
        return "pause"
    if state.phase in {"unknown", "submitting"}:
        return "lookup" if can_lookup else "hold"
    if state.phase == "collecting":
        return "collect"
    if state.phase not in {"detached", "running"}:
        return "inspect"
    if observed is None:
        return "query" if can_lookup else "hold"
    command, status = observed
    if not state.command or command != state.command:
        return "identity mismatch"
    return {"running": "follow", "exited": "collect"}.get(status, "hold")


if __name__ == "__main__":
    state = State("T", 3, "detached", "work-1/command-7")
    budget = Budget(deadline=40, attempts=2)
    for now, seen in [(30, None), (35, (state.command, "running")), (39, None)]:
        action = decide(state, budget, now, authorized=True, observed=seen)
        print(now, action, budget)
        if action in {"query", "follow"}:
            budget = budget.consume(now)
