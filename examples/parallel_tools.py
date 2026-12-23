"""Run independent reads concurrently and expose results in declaration order."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass


@dataclass(frozen=True)
class Outcome:
    name: str
    value: object = None
    error: str | None = None


def collect(reads, workers=2):
    """Each input position owns a result, including repeated tool names."""
    slots = [None] * len(reads)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        positions = {pool.submit(read): i for i, (_, read) in enumerate(reads)}
        for future in as_completed(positions):
            i = positions[future]
            name = reads[i][0]
            try:
                slots[i] = Outcome(name, value=future.result())
            except (PermissionError, TimeoutError) as exc:
                slots[i] = Outcome(name, error=f"{type(exc).__name__}: {exc}")
    return slots


def denied():
    raise PermissionError("outside visible scope")


def main():
    for label, notes in [("无权读取", denied), ("可读但无记录", lambda: [])]:
        reads = [("rows", lambda: 42), ("notes", notes), ("rows", lambda: 0)]
        print(label)
        for number, result in enumerate(collect(reads), 1):
            value = result.value if result.error is None else result.error
            print(f"  {number}  {result.name}  {value}")


if __name__ == "__main__":
    main()
