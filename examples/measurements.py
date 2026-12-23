"""Small reproducible examples for the cache and latency diagrams."""


def weighted_hits(samples):
    """Return hit share and coverage by request count, keeping unknowns."""
    hits = inputs = valid = total = 0
    for size, cached in samples:
        total += 1
        if type(size) is not int or type(cached) is not int:
            continue
        if not 0 <= cached <= size:
            continue
        valid += 1
        hits += cached
        inputs += size
    return (hits / inputs if inputs else None, valid, total)


def busy_ms(spans):
    """Union of half-open intervals on one clock, excluding idle gaps."""
    covered = 0
    end = None
    for start, stop in sorted(spans):
        if stop < start:
            raise ValueError("negative duration")
        if end is None or start >= end:
            covered += stop - start
            end = stop
        elif stop > end:
            covered += stop - end
            end = stop
    return covered


def main():
    ratio, valid, count = weighted_hits([(1000, 900), (100, 10), (200, None)])
    share = "n/a" if ratio is None else f"{ratio:.2%}"
    print(f"加权命中率 {share}　请求计量覆盖 {valid}/{count}")
    print("实验组　最晚完成分支　工具累计 ms　区间并集 ms　端到端 ms")
    for label, ends in [
        ("基准", (6200, 4400, 5300)),
        ("B 耗时减半", (6200, 3200, 5300)),
        ("A 缩短 1500 ms", (4700, 4400, 5300)),
    ]:
        spans = [(2000, end) for end in ends]
        last = "ABC"[ends.index(max(ends))]
        print(label, last, sum(end - start for start, end in spans),
              busy_ms(spans), max(ends) + 1800, sep="　")


if __name__ == "__main__":
    main()
