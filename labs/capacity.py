"""Trace a bounded execution pool. All durations and rates are synthetic."""
import argparse
import json
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    reused: int
    output_tokens: int
    slot_seconds: int
    gib_hours: int
    transfer_mib: int

    def units(self):
        """Integer credits per token, slot-second, GiB-hour and MiB."""
        return ((self.input_tokens - self.reused) * 4 + self.reused
                + self.output_tokens * 8 + self.slot_seconds * 10
                + self.gib_hours * 2 + self.transfer_mib)


def trace(arrivals, *, slots=8, hold=4, queue_limit=8):
    """Each arrival needs one slot. Tick order is finish, enqueue, start, sample."""
    waiting = deque()
    active = []
    delays = []
    done = denied = occupied = 0
    for now, count in enumerate(arrivals):
        done += active.count(now)
        active = [end for end in active if end > now]
        waiting.extend([now] * count)
        while waiting and len(active) < slots:
            delays.append(now - waiting.popleft())
            active.append(now + hold)
        while len(waiting) > queue_limit:
            waiting.pop()
            denied += 1
        occupied += len(active)
    return dict(offered=sum(arrivals), completed=done, running=len(active),
                queued=len(waiting), rejected=denied, slot_seconds=occupied,
                max_started_wait=max(delays, default=None),
                oldest_queued_age=len(arrivals) - waiting[0] if waiting else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hold", type=int, default=4)
    args = parser.parse_args()
    if args.hold < 1:
        parser.error("hold must be positive")
    for name, arrivals in [("smooth", [2, 1] * 12), ("burst", [18] + [0] * 11 + [18] + [0] * 11)]:
        print(name, json.dumps(trace(arrivals, hold=args.hold)))
    delivered = Usage(1000, 900, 50, 4, 1, 10)
    failed = Usage(100, 10, 0, 2, 0, 0)
    print("credits, one delivery including one failure", delivered.units() + failed.units())


if __name__ == "__main__":
    main()
