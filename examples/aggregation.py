"""Prevent many-to-many multiplication by aggregating each stream first."""
from collections import defaultdict


def aggregate(intervals, events, start, end):
    """Non-overlapping intervals, unique source rows, one unit and timezone."""
    durations = defaultdict(int)
    counts = defaultdict(int)
    for key, left, right in intervals:
        overlap = min(right, end) - max(left, start)
        if overlap > 0:
            durations[key] += overlap
    for key, ts in events:
        if start <= ts < end:
            counts[key] += 1
    keys = sorted(durations.keys() | counts.keys())
    return [(key, durations.get(key), counts.get(key)) for key in keys]


def main():
    intervals = [("X", -1, 2), ("X", 3, 6)]
    events = [("X", 0), ("X", 2), ("X", 4), ("Y", 4), ("X", 6)]
    naive = [(a, b) for a in intervals for b in events if a[0] == b[0] and 0 <= b[1] < 6]
    print("仅按实体关联，X 的两段区间与三条事件组合成", len(naive), "行")
    print("统计区间 [0, 6)　输出为实体、时长、事件数")
    for tick in (6, 5):
        sample = events[:-1] + [("X", tick)]
        print(f"末条事件发生在 {tick}　", aggregate(intervals, sample, 0, 6))


if __name__ == "__main__":
    main()
