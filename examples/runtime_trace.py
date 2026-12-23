"""Synthetic trace. No model, network, file storage or external writes."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Call:
    response: str
    slot: int


@dataclass(frozen=True)
class Reply:
    call: Call
    fact: str


def ordered_replies(calls, arrivals):
    """Reassemble an arrival log in declaration order across responses."""
    calls = tuple(calls)
    declared = set(calls)
    if len(declared) != len(calls):
        raise ValueError("ambiguous call identity")
    received = {}
    for reply in arrivals:
        if reply.call in received or reply.call not in declared:
            raise ValueError("duplicate or unrelated reply")
        received[reply.call] = reply.fact
    return tuple((call, received.get(call)) for call in calls)


def common_blocks(left, right):
    """Count equal leading blocks, not tokens or provider cache hits."""
    for i, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return i
    return min(len(left), len(right))


def next_step(*, authorized, write_state, process):
    """Recommend one action for a single operation. Never execute it."""
    if not authorized:
        return "stop: permission changed"
    if write_state in {"submitting", "unknown"}:
        return "look up original receipt only"
    if write_state == "accepted":
        return "keep receipt"
    if write_state != "not_sent":
        return "inspect evidence"
    if process == "running":
        return "follow original process"
    if process == "exited":
        return "collect existing output"
    return "inspect evidence"


def selected_version(versions, selected_id, readable_ids):
    """Resolve an exact artifact, even when display names coincide."""
    if selected_id not in readable_ids:
        raise PermissionError("file is outside the readable set")
    return versions[selected_id]


def main():
    # The same slot number can occur in different model responses.
    a, b = Call("response-A", 1), Call("response-B", 1)
    first = ("policy", ("read", "compute"), "inspect source")
    second = first + (a, "two columns")
    third = second + (b, "saved v2")
    changed = ("policy", ("read",), "inspect source")
    print("追加消息后的共同前缀块数", common_blocks(second, third))
    print("移除工具后的共同前缀块数", common_blocks(second, changed))
    # An archive reader may return records out of order after both calls ended.
    arrivals = [Reply(b, "saved v2"), Reply(a, "two columns")]
    for label, replies in [("乱序到达", arrivals), ("缺失 A", arrivals[:1])]:
        ordered = ordered_replies([a, b], replies)
        print(label, [(call.response, call.slot, fact) for call, fact in ordered])
    files = {"v1": ("report.csv", 2), "v2": ("report.csv", 3)}
    print("同名文件按版本读取 v2", selected_version(files, "v2", {"v2"}))
    for state, process in [("not_sent", "running"), ("unknown", "exited")]:
        print(state, process, next_step(authorized=True, write_state=state, process=process))


if __name__ == "__main__":
    main()
