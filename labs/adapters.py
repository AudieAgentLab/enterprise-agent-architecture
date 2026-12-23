"""Two fictional model dialects. No vendor SDK, network or real accounts."""
from dataclasses import dataclass
from .request_diff import wire


@dataclass(frozen=True)
class Usage:
    inputs: int
    cached: int | None


def encode(dialect, tools, history, *, effort=None):
    """Translate an ordered list of (role, text, optional call ID)."""
    messages = []
    for role, text, call_id in history:
        if role not in {"user", "assistant", "tool"}:
            raise ValueError("unsupported role")
        if role == "tool" and not call_id:
            raise ValueError("missing result identity")
        if role == "user" and call_id is not None:
            raise ValueError("user message cannot own a call")
        if dialect == "chat":
            item = {"role": role, "content": text}
            if call_id is not None:
                item["call_id"] = call_id
        elif dialect == "parts":
            item = {"speaker": role, "value": text}
            if call_id is not None:
                item["ref"] = call_id
        else:
            raise ValueError("unknown dialect")
        messages.append(item)
    if dialect == "chat":
        request = {"model": "alpha", "tools": tools}
        if effort is not None:
            if effort not in {"low", "high"}:
                raise ValueError("unsupported effort")
            request["effort"] = effort
        request["messages"] = messages
        return request
    if dialect != "parts" or effort is not None:
        raise ValueError("unsupported model or effort")
    return {"engine": "beta", "functions": tools, "parts": messages}


def normalize(dialect, raw):
    """Use only counters with the same denominator. Never substitute zero for absence."""
    names = {"chat": ("input", "hit", "miss"), "parts": ("prompt", "reused", "fresh")}
    if dialect not in names:
        raise ValueError("unknown dialect")
    total, hit, miss = (raw.get(k) for k in names[dialect])
    if type(total) is not int or total < 0:
        raise ValueError("invalid total")
    for n in (hit, miss):
        if n is not None and (type(n) is not int or not 0 <= n <= total):
            raise ValueError("invalid counter")
    if miss is not None:
        if hit is not None and hit + miss != total:
            raise ValueError("conflicting counters")
        hit = total - miss
    return Usage(total, hit)


if __name__ == "__main__":
    history = [("user", "read", None), ("assistant", "lookup", "A"), ("tool", "ok", "A")]
    for name, counters in [("chat", {"input": 100, "hit": 72}),
                           ("parts", {"prompt": 100, "fresh": 28})]:
        print(name, wire(encode(name, [], history)).decode(), normalize(name, counters))
