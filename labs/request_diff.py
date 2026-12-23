"""Compare the exact compact JSON used by the two teaching transports."""
from dataclasses import dataclass
import json
from itertools import zip_longest


def wire(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def first_change(a, b, path="$"):
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        for left, right in zip_longest(a.keys(), b.keys()):
            if left != right:
                return f"{path}.<key-order-or-set>"
            change = first_change(a[left], b[right], f"{path}.{left}")
            if change:
                return change
    elif isinstance(a, list):
        for i, (left, right) in enumerate(zip(a, b)):
            change = first_change(left, right, f"{path}[{i}]")
            if change:
                return change
        if len(a) != len(b):
            return f"{path}[{min(len(a), len(b))}]"
    elif wire(a) != wire(b):
        return path
    return None


@dataclass(frozen=True)
class Diff:
    common_bytes: int
    path: str | None
    kind: str


def compare(before, after):
    a, b = wire(before), wire(after)
    count = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    path = first_change(before, after)
    kind = "unchanged" if path is None else "changed"
    for key in ("messages", "parts"):
        if key not in before or key not in after:
            continue
        old, new = before[key], after[key]
        if isinstance(old, list) and isinstance(new, list) and len(new) > len(old):
            with_history = dict(after)
            with_history[key] = new[:len(old)]
            if wire(with_history) == a:
                kind = "append only"
    return Diff(count, path, kind)


if __name__ == "__main__":
    a = {"tools": ["read", "write"], "messages": ["分析"]}
    print(compare(a, {**a, "messages": ["分析", "result"]}))
    print(compare(a, {**a, "tools": ["read"]}))
    print(compare(a, dict(reversed(list(a.items())))))
