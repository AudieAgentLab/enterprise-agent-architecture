"""用合成文件模拟工作区内复用、会话临时稿与独立交付。"""
import argparse
import csv
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Scope:
    actor: str
    space: str
    execution: str
    branch: str


@dataclass(frozen=True)
class Input:
    source: str
    version: int
    original: Path

    @property
    def ref(self):
        return f"{self.source}-v{self.version}"


@dataclass(frozen=True)
class Workspace:
    owner: Scope
    configuration: str
    path: Path

    def stage(self, actor, configuration, selected, readable):
        """按顺序装载样例自带的来源与路径，不接受外部路径。"""
        if actor != self.owner:
            raise PermissionError("workspace_scope_mismatch")
        if self.configuration != configuration:
            raise ValueError("environment_changed")
        if selected.ref not in readable:
            raise PermissionError("source_access_revoked")
        dest = self.path / "input" / (selected.ref + ".csv")
        dest.parent.mkdir(exist_ok=True)
        # 只在这个临时工作区复用同一版本。脚本每次拿到独立的可写文件。
        cached = self.path / "sources" / dest.name
        if not cached.exists():
            cached.parent.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=cached.parent) as incoming:
                partial = Path(incoming) / dest.name
                shutil.copyfile(selected.original, partial)
                partial.replace(cached)
        shutil.copyfile(cached, dest)
        return dest.relative_to(self.path)


def sources(root):
    for name, version, amounts in [("S1", 1, (100, 200, 300)), ("S2", 3, (12, 18, 27))]:
        path = root / name / str(version) / "sales.csv"
        path.parent.mkdir(parents=True)
        with path.open("w", newline="", encoding="utf8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["day", "amount"])
            writer.writerows(zip([1, 1, 2], amounts))
        yield Input(name, version, path)


def preview(item):
    with item.original.open(newline="", encoding="utf8") as stream:
        return {"ref": item.ref, "name": item.original.name, "sample": next(csv.DictReader(stream))}


def worker(path):
    """在本地子进程中汇总，不依赖模型或容器。"""
    totals = {}
    with path.open(newline="", encoding="utf8") as stream:
        for row in csv.DictReader(stream):
            day = row["day"]
            totals[day] = totals.get(day, 0) + int(row["amount"])
    print(json.dumps(totals))


def compute(workspace, path):
    output = workspace.path / "report.json"
    with output.open("xb") as stream:
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker", str(path)],
            cwd=workspace.path, stdout=stream, check=True,
        )
    return output, proc.returncode


def handoff(root, case):
    """模拟已获准的同一会话。目录代表独立存储，时钟单位只用于对照。"""
    scope = Scope("user-A", "team-A", "run-7", "analysis")
    _, source = sources(root)
    draft = Input("D7", 1, root / "drafts" / "D7" / "first-day.csv")
    expiry = 10
    with TemporaryDirectory(dir=root) as tmp:
        first = Workspace(scope, "python-v1", Path(tmp))
        path = first.stage(scope, "python-v1", source, {source.ref})
        work = first.path / path
        # 仅保留第一天，再把这份中间表显式保存为临时稿。
        with work.open(newline="", encoding="utf8") as stream:
            rows = list(csv.reader(stream))
        with work.open("w", newline="", encoding="utf8") as stream:
            csv.writer(stream).writerows([rows[0], *(row for row in rows[1:] if row[0] == "1")])
        draft.original.parent.mkdir(parents=True)
        shutil.copyfile(work, draft.original)
        first.stage(scope, "python-v1", source, {source.ref})
        restored = work.read_bytes() == source.original.read_bytes()

    trace = dict(source=source.ref, draft=draft.ref, fresh_input=restored,
                 first_recycled=not first.path.exists(), starts=0)
    # 模拟会话目录的读取结果。未受理时，不改用原表或同名文件继续。
    now = expiry if case == "expired" else expiry - 1
    if case == "revoked":
        return dict(trace, result="draft_access_revoked")
    if now >= expiry:
        return dict(trace, result="draft_expired")
    next_scope = Scope(scope.actor, scope.space, "run-8", scope.branch)
    with TemporaryDirectory(dir=root) as tmp:
        second = Workspace(next_scope, "python-v1", Path(tmp))
        path = second.stage(next_scope, "python-v1", draft, {draft.ref})
        output, trace["exit_code"] = compute(second, path)
        saved = root / "artifacts" / "V3" / output.name
        saved.parent.mkdir(parents=True)
        shutil.copyfile(output, saved)
    trace.update(starts=1, second_recycled=not second.path.exists())
    return dict(trace, result="saved", version="V3", readback=json.loads(saved.read_bytes()))


def run(root, *, revoked=False, changed=False):
    scope = Scope("user-A", "team-A", "run-7", "analysis")
    inputs = {item.ref: item for item in sources(root)}
    previews = [preview(item) for item in inputs.values()]
    selected = inputs[previews[1]["ref"]]  # 合成任务明确选择第二份表格。
    readable = set(inputs)
    if revoked:
        readable.remove(selected.ref)
    manifest = {"previews": previews, "selected": selected.ref, "starts": 0}
    with TemporaryDirectory(dir=root) as tmp:
        workspace = Workspace(scope, "python-v1", Path(tmp))
        try:
            path = workspace.stage(scope, "python-v2" if changed else "python-v1", selected, readable)
        except (PermissionError, ValueError) as error:
            return dict(manifest, result=str(error))
        manifest.update(path=path.as_posix(), workspace="W7", command="C9", starts=1)
        output, manifest["exit_code"] = compute(workspace, path)
        if json.loads(output.read_text(encoding="utf8")) != {"1": 30, "2": 27}:
            raise RuntimeError("report does not match the selected source")
        saved = root / "artifacts" / "V2" / output.name
        saved.parent.mkdir(parents=True)
        shutil.copyfile(output, saved)
    # 工作区回收后，独立打开已保存的版本。
    return dict(manifest, result="saved", version="V2", recycled=not workspace.path.exists(),
                readback=json.loads(saved.read_text(encoding="utf8")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--revoked", action="store_true", help="预览后撤销所选原件的读取权限")
    group.add_argument("--changed", action="store_true", help="装载前变更工作区环境配置")
    group.add_argument("--handoff", choices=("ready", "expired", "revoked"),
                       help="在新工作区按会话临时稿续做，对照到期和撤权")
    group.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
        return
    with TemporaryDirectory() as tmp:
        if args.handoff:
            result = handoff(Path(tmp), args.handoff)
        else:
            result = run(Path(tmp), revoked=args.revoked, changed=args.changed)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
