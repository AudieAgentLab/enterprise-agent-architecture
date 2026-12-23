"""固定历史轨迹，比较首组变化与指定证据的回读需求。"""
import json

from examples.context_window import read_source, window_start


def resolve(view, archive, readable, source):
    """只在当前视图缺少获准版本的正文时读取档案。"""
    if source not in readable:
        raise PermissionError("source access revoked")
    if source in view:
        return view[source], False
    rows = read_source(archive, source, readable)
    view[source] = rows
    return rows, True


def same_task():
    """同一次任务内持续核对同一份材料，窗口保持不变。"""
    archive = {"S2-v3": (12, 18)}
    view = {}
    calls = []
    for step in range(1, 13):
        rows, loaded = resolve(view, archive, set(archive), "S2-v3")
        if loaded:
            calls.append(step)
    return {"checks": 12, "reads_at": calls, "total": sum(rows)}


def replay(start, depth, capacity=30):
    """depth 为空时固定复核第 12 组。每次回读的正文随新组进入历史。"""
    history = [f"source-{n}-v1" for n in range(1, 83)]
    archive = {source: (n, n + 1) for n, source in enumerate(history, 1)}
    readable = set(history[:30])
    receipts = {}
    first = max(start(30), 30 - capacity) + 1
    shifts = []
    missing = []
    verified = 0
    for n in range(31, 83):
        next_first = max(start(n), n - capacity) + 1
        if next_first != first:
            shifts.append(n)
        first = next_first
        readable.add(history[n - 1])
        view = {key: archive[key] for key in history[first - 1:n]}
        for group in range(first, n + 1):
            if group in receipts:
                key, rows = receipts[group]
                view[key] = rows
        target = 12 if depth is None else n - depth + 1
        source = history[target - 1]
        rows, loaded = resolve(view, archive, readable, source)
        if loaded:
            missing.append(n)
            receipts[n + 1] = source, rows
        verified += sum(rows) == 2 * target + 1
    return {"shifts": shifts, "readbacks": missing, "verified": verified}


def compare():
    for policy, start in (("sliding", lambda n: n - 30), ("elastic", window_start)):
        for capacity in (30, 10):
            for depth in (None, 5, 20):
                trace = replay(start, depth, capacity)
                yield dict(policy=policy, capacity=capacity, target="fixed_12" if depth is None else f"last_{depth}",
                           shifts=len(trace["shifts"]), readbacks=len(trace["readbacks"]),
                           verified=trace["verified"])


if __name__ == "__main__":
    print(json.dumps(same_task()))
    for row in compare():
        print(json.dumps(row))
