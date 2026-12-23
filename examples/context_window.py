"""同一会话的历史窗口与单次任务超限。所有容量均为合成单位。"""
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Turn:
    name: str
    request: str
    reply: str
    units: int
    sources: frozenset[str] = frozenset()


def window_start(count):
    """已完成的真实用户请求组数。窗口起点用从零开始的序号表示。"""
    recent, maximum = 5, 30
    step = maximum - recent + 1
    return max(0, (count - recent) // step) * step


def project(archive, budget, reserved, readable):
    """Stop at a gap so later evidence cannot silently bridge it."""
    if reserved > budget:
        raise ValueError("current input alone exceeds budget")
    remaining = budget - reserved
    chosen = []
    for turn in reversed(archive):
        if not turn.sources.issubset(readable):
            return tuple(reversed(chosen)), "access boundary"
        if turn.units > remaining:
            return tuple(reversed(chosen)), "capacity boundary"
        chosen.append(turn)
        remaining -= turn.units
    return tuple(reversed(chosen)), "full history"


@dataclass(frozen=True)
class ToolResult:
    response: str
    call: str
    state: str
    source: str
    body_units: int
    reference_units: int
    needs_body: bool = False


def plan_request(history, results, readable, *, limit, contract, goal, evidence, output,
                 retained=(), saved_start=0):
    """只构建下一次请求的视图。调用身份、状态和最新错误已计入 evidence。"""
    results = tuple(results)
    fixed = contract + goal + evidence + output
    if any(item.source not in readable for item in results):
        return {"action": "access_changed"}
    # 保留之前采用的引用，容量恢复时不自动重新展开已移出的正文。
    def reference(item):
        return item.response, item.call, item.state, item.source

    compact = set(retained).intersection(reference(item) for item in results if not item.needs_body)

    def render():
        return tuple(reference(item) if reference(item) in compact else item
                     for item in results)

    total = fixed + sum(item.reference_units if reference(item) in compact else item.body_units
                        for item in results)
    # 先试算没有旧历史的请求。为当前判断专门取回的正文或像素必须可见。
    for item in results:
        if total <= limit:
            break
        ref = reference(item)
        if item.needs_body or ref in compact or item.reference_units >= item.body_units:
            continue
        compact.add(ref)
        total -= item.body_units - item.reference_units
    if total > limit:
        return dict(action="stop", required=total, limit=limit)

    # 示例使用只追加的档案和连续后缀。恢复沿用上次起点，不把旧材料自动补回。
    start = max(saved_start, window_start(len(history)))
    turns, reason = project(history[start:], limit, total, readable)
    return dict(action="references" if compact else "inline",
                turns=turns, results=render(), reason=reason, start=len(history) - len(turns),
                used=total + sum(t.units for t in turns))


def read_source(archive, source, readable):
    """按原版本重新核权。已失效的原件由调用方区分缺失与撤权。"""
    if source not in readable:
        raise PermissionError("source access revoked")
    return archive[source]


def read_rows(archive, source, readable, start, stop):
    return read_source(archive, source, readable)[start:stop]


def file_and_image(limit=120):
    """用两行灰度像素模拟已解码的图片。每次新读取都有自己的调用身份。"""
    archive = {
        "S2-v3": (12, 18, 27),
        "I7-v2": ((255, 0), (0, 0)),
    }
    readable = set(archive)
    sheet = ToolResult("R1", "C1", "completed", "S2-v3", 42, 4)
    image = ToolResult("R2", "C2", "completed", "I7-v2", 44, 4)
    budget = dict(contract=18, goal=14, evidence=8, output=20)
    compact = plan_request((), (sheet, image), readable, limit=100, **budget)
    refs = compact["results"]

    # 之后出现了同名新版，标记移到右下角。恢复时沿用已保存的请求视图。
    archive["I7-v3"] = ((0, 0), (0, 255))
    readable.add("I7-v3")
    resumed = plan_request((), (sheet, image), readable, limit=limit, retained=refs, **budget)
    if resumed["action"] == "stop":
        return compact, resumed, None, None

    # 复核请求明确指向原图。读取结果作为新的回执追加，旧引用不变。
    source = next(version for response, call, _, version in refs
                  if (response, call) == (image.response, image.call))
    pixels = read_source(archive, source, readable)
    reread = ToolResult("R3", "C3", "completed", source, 44, 4, needs_body=True)
    view = plan_request((), (sheet, image, reread), readable, limit=limit,
                        retained=refs, **budget)
    return compact, resumed, view, pixels


def single_task():
    options = dict(limit=100, contract=18, evidence=8, output=20)
    receipt = ToolResult("R1", "C1", "completed", "S2-v3", 56, 4)
    for label, goal, readable in [
        ("空历史，正文外置", 14, {"S2-v3"}),
        ("最小请求仍超限", 51, {"S2-v3"}),
        ("回读前撤权", 14, set()),
    ]:
        plan = plan_request((), (receipt,), readable, goal=goal, **options)
        print(label, plan["action"], plan.get("used", plan.get("required", "—")), "/", options["limit"])
    small = [replace(receipt, response=f"R{i}", call=f"C{i}", body_units=16) for i in (1, 2, 3)]
    view = plan_request((), small, {"S2-v3"}, goal=14, **options)
    inline = [item.call for item in view["results"] if isinstance(item, ToolResult)]
    print("三份回执累积", view["used"], "保留正文的调用", inline)
    print("核对第一天", read_rows({"S2-v3": (12, 18, 27)}, "S2-v3", {"S2-v3"}, 0, 2))


def main():
    print("历史组数与自动带入组数", [(n, n - window_start(n)) for n in (30, 31, 40, 56, 57)])
    archive = (
        Turn("A", "read", "2 columns", 4, frozenset({"S"})),
        Turn("B", "compute", "sum=42", 3, frozenset({"S"})),
        Turn("C", "format", "PDF preferred", 2),
    )
    for budget, readable in [(12, {"S"}), (8, {"S"}), (12, set())]:
        turns, reason = project(archive, budget, 3, readable)
        print("预算", budget, "可见分组", [t.name for t in turns], reason)
    print("档案组数", len(archive))
    single_task()
    compact, resumed, view, pixels = file_and_image()
    print("表格正文和图片改为引用", compact["used"], compact["results"])
    print("窗口扩大，尚未补图", resumed["used"])
    print("补读原图", view["used"], view["results"][-1].source, pixels)
    print("窗口仍为 100，必须看图", file_and_image(limit=100)[2])


if __name__ == "__main__":
    main()
