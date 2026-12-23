"""Compare full injection and progressive discovery across a complete workload."""
from dataclasses import dataclass

from examples.capabilities import Scope, Tool, discover, resolve
from .request_diff import wire

ACTOR = Scope("researcher", "space-a")


def catalog(n=12):
    tools = {}
    for name in ["search", "report"] + [f"reader-{i}" for i in range(n)]:
        tools[name] = Tool(name, 1, frozenset({ACTOR}), frozenset({"execute"}))
    return tools


def definition(tool):
    return {"name": tool.name, "version": tool.version,
            "schema": {"type": "object", "required": ["source"],
                       "properties": {"source": {"type": "string"},
                                      "limit": {"type": "integer", "minimum": 1}}}}


@dataclass(frozen=True)
class Load:
    request_bytes: int
    loads: int
    calls: tuple[str, ...]


def run(registry, actor, selections, *, lazy):
    versions = {name: registry[name].version for name in discover(registry, actor)}
    loaded = []
    calls = []
    size = loads = 0
    for name in selections:
        if name not in versions:
            raise PermissionError("outside catalog")
        decision = resolve(registry, actor, name, versions[name], "execute")
        if decision != "eligible":
            raise PermissionError(decision)
        # 目录限定初始版本。后续请求移除失效定义，保留其余定义的首次加载顺序。
        visible = {k for k in discover(registry, actor) if versions.get(k) == registry[k].version}
        loaded = [k for k in (loaded if lazy else versions) if k in visible]
        directory = [{"name": k, "version": v} for k, v in versions.items() if k in visible]
        definitions = [definition(registry[k]) for k in loaded]
        if name not in loaded:
            # Extra discovery request, including definitions loaded earlier.
            size += len(wire({"directory": directory, "load": name, "tools": definitions}))
            loaded.append(name)
            definitions = [*definitions, definition(registry[name])]
            loads += 1
        data = {"tools": definitions, "call": name}
        if lazy:
            data["directory"] = directory
        size += len(wire(data))
        calls.append(name)
    return Load(size, loads, tuple(calls))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extra", type=int, nargs="+", default=[0, 12])
    parser.add_argument("--calls", nargs="+", default=["search", "report", "report"])
    args = parser.parse_args()
    for count in args.extra:
        if count < 0:
            parser.error("extra tools must be non-negative")
        for lazy in (False, True):
            print(count + 2, "lazy" if lazy else "full",
                  run(catalog(count), ACTOR, args.calls, lazy=lazy))
