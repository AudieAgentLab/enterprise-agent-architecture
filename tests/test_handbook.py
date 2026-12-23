"""Offline checks for local paths, diagram references and documented CLI output."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from labs import capacity, scheduler
from labs.__main__ import run


ROOT = Path(__file__).resolve().parents[1]
ATLAS = ROOT / "docs" / "atlas.md"


class HandbookTests(unittest.TestCase):
    def test_local_markdown_links_match_case(self):
        pages = list(ROOT.glob("*.md")) + list((ROOT / "docs").rglob("*.md"))
        pages += list((ROOT / "examples").glob("*.md"))
        for page in pages:
            for link in re.findall(r"\]\(([^)]+)\)", page.read_text(encoding="utf8")):
                if "://" in link or link.startswith("#"):
                    continue
                with self.subTest(page=page.name, link=link):
                    filename, _, anchor = link.partition("#")
                    target = page.parent / filename
                    self.assertTrue(target.resolve().is_relative_to(ROOT))
                    self.assertTrue(target.is_file())
                    path = page.parent
                    for part in Path(filename).parts:
                        if part == "..":
                            path = path.parent
                        else:
                            self.assertIn(part, {p.name for p in path.iterdir()})
                            path = path / part
                    if anchor:
                        headings = re.findall(r"^#+ +(.+)$", target.read_text(encoding="utf8"), re.M)
                        self.assertIn(anchor, {h.lower().replace(" ", "-") for h in headings})

    def test_decision_index_matches_records(self):
        text = (ROOT / "docs/decisions.md").read_text(encoding="utf8")
        index = text.split("\n## ADR ", 1)[0]
        links = re.findall(r"\]\(\./decisions\.md#(adr-[^)]+)\)", index)
        titles = re.findall(r"^## (ADR \d+ .+)$", text, re.M)
        self.assertTrue(titles)
        self.assertEqual(len(titles), len({title.split()[1] for title in titles}))
        self.assertCountEqual(links, [title.lower().replace(" ", "-") for title in titles])

    def test_atlas_section_titles_match_sources(self):
        parts = json.loads((ROOT / "tools/chapters.json").read_text(encoding="utf8"))
        expected = []
        for part in parts:
            for section in part["sections"]:
                if section["id"] == "导读":
                    continue
                if "file" in section:
                    source = ElementTree.parse(ROOT / "svg" / section["file"])
                    title = source.getroot().findtext("{http://www.w3.org/2000/svg}title")
                else:
                    title = section["title"]
                expected.append(f'{section["id"]}　{title}')
        headings = re.findall(r"^### (.+)$", ATLAS.read_text(encoding="utf8"), re.M)
        self.assertEqual(headings, expected)

    def test_diagrams_once_and_in_order(self):
        pages = ATLAS.read_text(encoding="utf8")
        names = re.findall(r"!\[[^\]]+\]\(\.\./svg/([^)]+\.svg)\)", pages)
        folder = ROOT / "svg"
        sources = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.svg"))
        self.assertEqual(Counter(names), Counter(sources))
        essays = json.loads((ROOT / "tools/essays.json").read_text(encoding="utf8"))
        chapters = json.loads((ROOT / "tools/chapters.json").read_text(encoding="utf8"))
        expected = []
        for part in chapters:
            for section in part["sections"]:
                if "file" in section:
                    expected.append(section["file"])
                if "diagram" in section:
                    expected.append("flows/" + section["diagram"])
                for _, flow in essays.get(section["id"], {}).get("flows", []):
                    expected.append("flows/" + flow)
        self.assertEqual(names, expected)
        self.assertEqual(names[:3], ["1.1-runtime-overview.svg", "1.2-runtime-coordination.svg",
                                     "1.3-execution-boundaries.svg"])
        home = (ROOT / "README.md").read_text(encoding="utf8")
        self.assertEqual(re.findall(r"!\[[^\]]+\]\(([^)]+)\)", home), ["./svg/1.1-runtime-overview.svg"])
        for name in names:
            root = ElementTree.parse(ROOT / "svg" / name).getroot()
            self.assertTrue(root.findtext("{http://www.w3.org/2000/svg}title"), name)

    def test_first_chapter_flows_match_the_guide(self):
        essays = json.loads((ROOT / "tools/essays.json").read_text(encoding="utf8"))
        ordered = [name for _, name in essays["1.4"]["flows"]]
        self.assertEqual(ordered, ["agent-loop.svg", "report-delivery.svg"])
        for page in (ATLAS, ROOT / "docs/architecture.md"):
            text = page.read_text(encoding="utf8")
            overview = text.index("](../svg/1.1-runtime-overview.svg)")
            self.assertLess(text.index("1.1　企业级 AI Agent 系统架构"), overview)
            self.assertLess(overview, text.index("1.2　"))
            self.assertGreater(text.index("](../svg/flows/agent-loop.svg)"), text.index("1.4　"))
            first_chapter = text.split("\n## 2　", 1)[0]
            flows = re.findall(r"!\[[^\]]+\]\(\.\./svg/flows/([^)]+)\)", first_chapter)
            self.assertEqual(flows, ordered)

    def test_chapters_and_diagrams(self):
        parts = json.loads((ROOT / "tools/chapters.json").read_text(encoding="utf8"))
        chapters = [ch for part in parts for ch in part["sections"]]
        self.assertEqual([ch["id"] for ch in chapters[:3]], ["导读", "1.1", "1.2"])
        ids = [f"{n}.{k}" for n, part in enumerate(parts, 1)
               for k, _ in enumerate(part["sections"][1:] if n == 1 else part["sections"], 1)]
        self.assertEqual(ids, [ch["id"] for ch in chapters[1:]])
        names = [ch["file"] for ch in chapters if "file" in ch]
        self.assertEqual(len(set(names)), 18)
        essays = json.loads((ROOT / "tools/essays.json").read_text(encoding="utf8"))
        self.assertEqual(set(essays) | {"5.3", "8.1", "8.4"},
                         {ch["id"] for ch in chapters if "file" not in ch})
        chapter = (ROOT / "docs/architecture.md").read_text(encoding="utf8")
        preface = chapter.split("## 1.1　", 1)[0]
        self.assertIn(chapters[0]["title"], preface)
        intro = essays["导读"]
        self.assertIn(intro["lead"], preface)
        self.assertIn(intro["closing"], preface)
        for section in intro["sections"]:
            for text in section:
                self.assertIn(text, preface)
        for ch in chapters:
            if "file" not in ch:
                continue
            self.assertTrue(ch["file"].startswith(ch["id"] + "-"))
            for target in ch["related"]:
                self.assertIn(target, ids)
            root = ElementTree.parse(ROOT / "svg" / ch["file"])
            if ch["id"] == "1.1":
                topics = [e.get("data-topic") for e in root.iter() if "data-topic" in e.attrib]
                self.assertEqual(topics, ch["related"])
                continue
            if ch["id"] == "1.2":
                continue
            footer = list(root.iter("{http://www.w3.org/2000/svg}text"))[-1].text
            self.assertEqual(re.findall(r"\d\.\d", footer), ch["related"][:-1])
        self.assertEqual(names, sorted(p.name for p in (ROOT / "svg").glob("*.svg")))

    def test_dispatch_diagram_matches_each_start(self):
        diagram = ElementTree.parse(ROOT / "svg/flows/tenant-dispatch.svg")
        starts = [el.text for el in diagram.iter("{http://www.w3.org/2000/svg}text")
                  if el.text in {"A", "B"}]
        expected = "".join(scheduler.compare(policy, 2, 12, a_cost=4)
                           for policy in ("fifo", "weighted"))
        self.assertEqual("".join(starts), expected)

    def test_capacity_diagram_accounts_for_every_task(self):
        diagram = ElementTree.parse(ROOT / "svg/flows/capacity-trace.svg")
        totals = [el.text for el in diagram.iter("{http://www.w3.org/2000/svg}text")
                  if el.text and el.text.count(" / ") == 3]
        measured = []
        for hold in (4, 8):
            for arrivals in ([2, 1] * 12, ([18] + [0] * 11) * 2):
                result = capacity.trace(arrivals, hold=hold)
                measured.append(" / ".join(str(result[field]) for field in
                                           ("completed", "running", "queued", "rejected")))
        self.assertEqual(totals, measured)

    def test_review_table_matches_replayed_events(self):
        text = ATLAS.read_text(encoding="utf8").split("### 8.4　", 1)[1]
        rows = re.findall(r"\| `(\w+)` \| (\d+) \| (\d+) \| (\d+) \|", text)
        self.assertEqual([r[0] for r in rows], ["revoked", "deadline", "normal", "reconciled", "unknown"])
        for case, count, left, writes in rows:
            with self.subTest(case=case), TemporaryDirectory() as tmp:
                actual = run(Path(tmp), case)
                self.assertEqual((actual["events"], actual["attempts_left"], actual["writes"]),
                                 (int(count), int(left), int(writes)))

    def test_documented_command_targets(self):
        pages = [ROOT / "README.md", ROOT / "examples/README.md", *(ROOT / "docs").rglob("*.md"),
                 ROOT / "tools/essays.json", ROOT / "tools/guide.py"]
        for page in pages:
            content = page.read_text(encoding="utf8")
            for module in re.findall(r"python -m ((?:labs|benchmarks|tests)\b[\w.]*)", content):
                target = ROOT.joinpath(*module.split("."))
                with self.subTest(page=page.name, module=module):
                    self.assertTrue(target.with_suffix(".py").is_file() or (target / "__main__.py").is_file())
            for script in re.findall(r"python ((?:examples|tools)/[\w-]+\.py)", content):
                with self.subTest(page=page.name, script=script):
                    self.assertTrue((ROOT / script).is_file())

    def test_recovery_quickstart_matches_output(self):
        result = subprocess.run([sys.executable, "-B", "examples/recovery.py"],
                                cwd=ROOT, text=True, capture_output=True, check=True)
        self.assertIn(result.stdout.strip(), (ROOT / "README.md").read_text(encoding="utf8"))
        blocked = subprocess.run([sys.executable, "-B", "examples/recovery.py", "--no-query"],
                                 cwd=ROOT, text=True, capture_output=True, check=True)
        self.assertEqual(blocked.stdout.splitlines()[-1], "after restart: unknown, writes=1")
