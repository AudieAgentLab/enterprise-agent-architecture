"""Evaluate a supplied ranking with access and version checks before top-k."""
from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Source:
    library: str
    doc: str
    version: int


@dataclass(frozen=True)
class Result:
    hits: tuple[Source, ...]
    recall: float | None
    reciprocal_rank: float | None
    denied: int
    stale: int
    abstained: bool


def evaluate(ranking, allowed, active, gold, k):
    if k < 1:
        raise ValueError("k must be positive")

    def current(item):
        return active.get((item.library, item.doc)) == item.version

    relevant = {item for item in gold if item.library in allowed and current(item)}
    unique = set()
    hits = []
    denied = stale = 0
    for item in ranking:
        if item in unique:
            continue
        unique.add(item)
        if item.library not in allowed:
            denied += 1
        elif not current(item):
            stale += 1
        elif len(hits) < k:
            hits.append(item)

    ranks = [pos for pos, item in enumerate(hits, 1) if item in relevant]
    recall = len(ranks) / len(relevant) if relevant else None
    rr = (1 / ranks[0] if ranks else 0.0) if relevant else None
    return Result(tuple(hits), recall, rr, denied, stale, not hits)


def fixture(allowed=frozenset({"public"}), k=2):
    current = Source("public", "policy", 2)
    old = Source("public", "policy", 1)
    private = Source("restricted", "policy", 2)
    background = Source("public", "guide", 1)
    active = {("public", "policy"): 2, ("public", "guide"): 1,
              ("restricted", "policy"): 2}
    ranking = [private, old, background, background, current]
    return evaluate(ranking, allowed, active, {current}, k)


def summarize(results):
    """Macro scores over answerable queries. Report empty targets separately."""
    scored = [r for r in results if r.recall is not None]
    empty = [r for r in results if r.recall is None]
    return {
        "queries": len(results),
        "scored": len(scored),
        "mean_recall": sum(r.recall for r in scored) / len(scored) if scored else None,
        "mrr": sum(r.reciprocal_rank for r in scored) / len(scored) if scored else None,
        "empty_target_abstentions": sum(r.abstained for r in empty),
        "empty_targets": len(empty),
    }


if __name__ == "__main__":
    for limit in (1, 2):
        print("k", limit, fixture(k=limit))
    print("revoked", fixture(set()))
    print(summarize([fixture(k=1), fixture(), fixture(set())]))
