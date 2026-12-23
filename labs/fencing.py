"""Enumerate delayed writes against a resource independent of the authority."""
from dataclasses import dataclass
from itertools import permutations


@dataclass
class Resource:
    epoch: int = 1
    value: str = "pending"

    def advance(self, epoch):
        self.epoch = max(self.epoch, epoch)

    def update(self, epoch, value):
        if epoch != self.epoch:
            return False
        self.value = value
        return True


def timeline(order):
    """The authority starts a handoff. 'install' represents an atomic store update."""
    store = Resource()
    complete = False
    for action in order:
        if action == "install":
            store.advance(2)
        elif action == "announce":
            complete = True
        elif action == "late":
            accepted = store.update(1, "old result")
            after_handoff = complete
    return accepted, after_handoff, store.value


def histories(barrier):
    for order in permutations(("announce", "install", "late")):
        if barrier and order.index("announce") < order.index("install"):
            continue
        accepted, complete, value = timeline(order)
        yield dict(order=order, stale_after_handoff=accepted and complete, value=value)


if __name__ == "__main__":
    for barrier in (False, True):
        rows = list(histories(barrier))
        print("require install before announce", barrier, "orders", len(rows))
        for row in rows:
            if row["stale_after_handoff"]:
                print("stale write accepted after announcement", row["order"])
        print("violations", sum(row["stale_after_handoff"] for row in rows))
