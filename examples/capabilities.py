"""Synthetic grants and tool definitions. No credentials or remote calls."""
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Scope:
    user: str
    space: str


@dataclass(frozen=True)
class Tool:
    name: str
    version: int
    audience: frozenset[Scope]
    phases: frozenset[str]
    enabled: bool = True


def discover(registry, actor):
    return sorted(t.name for t in registry.values() if t.enabled and actor in t.audience)


def resolve(registry, actor, name, expected_version, phase):
    """Resolve against current state instead of using an old catalog as authority."""
    tool = registry.get(name)
    if not tool or not tool.enabled or actor not in tool.audience:
        return "unavailable"
    if phase not in tool.phases:
        return "phase restricted"
    if tool.version != expected_version:
        return "reload definition"
    return "eligible"


def main():
    actor = Scope("reader", "team")
    tool = Tool("lookup", 1, frozenset({actor}), frozenset({"execute"}))
    tools = {tool.name: tool}
    print("初次发现", discover(tools, actor), "版本", tool.version)
    print("规划阶段", resolve(tools, actor, tool.name, tool.version, "plan"))
    for label, current in [
        ("原授权", tool),
        ("定义换版", replace(tool, version=2)),
        ("撤销授权", replace(tool, audience=frozenset())),
        ("停用工具", replace(tool, enabled=False)),
    ]:
        tools[tool.name] = current
        print(label, resolve(tools, actor, tool.name, tool.version, "execute"))


if __name__ == "__main__":
    main()
