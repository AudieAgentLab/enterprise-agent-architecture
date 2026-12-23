"""校验已生成的手册，无需启动浏览器或改写 PDF。"""
from collections import Counter
import re
from xml.etree import ElementTree as ET

import pymupdf as pdf
from guide import ESSAYS, FIGURES, INTROS, PAGE, PARTS, REVIEW_LINKS, ROOT, SECTIONS, outline, page_titles


def verify(path):
    with pdf.open(path) as doc:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "OpenAction")
        target = re.fullmatch(r"\[\s*(\d+)\s+0\s+R\s*/XYZ\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", value)
        if (kind != "array" or not target or int(target[1]) != doc[0].xref
                or abs(float(target[2]) - doc[0].rect.height) > 0.01 or float(target[3]) != 0.7):
            raise ValueError("Expected a first-page destination at 70%")
        toc = doc.get_toc()
        titles = page_titles()
        if doc.metadata["title"] != titles[0] or len(doc) != len(titles):
            raise ValueError(f"Wrong guide or page count in {path}")
        if toc != outline() or [p for level, _, p in toc if level == 2] != list(range(2, len(doc)+1)):
            raise ValueError("Incomplete or misordered chapter bookmarks")
        for level, label, dest, detail in doc.get_toc(simple=False):
            if level == 1 and dest > 1 and not detail.get("collapse"):
                raise ValueError(f"Expanded chapter {label}")
        total = 0
        for i, page in enumerate(doc):
            title = titles[i]
            text = page.get_text()
            compact = "".join(text.split())
            diagrams = []
            if "".join(title.split()) not in compact or f"{i+1:02}/{len(doc)}" not in compact:
                raise ValueError(f"Missing title or footer on {i+1}")
            if i == 0:
                if "AgentHarness" in compact or "AgentRuntime" in compact:
                    raise ValueError("The contents page must only show navigation")
                expected = list(range(1, len(doc))) + [PAGE[g["sections"][0]["id"]] for g in PARTS]
                for n, label in enumerate(titles[1:], 2):
                    if SECTIONS[n-2]["id"] + "".join(label.split()) + f"{n:02}" not in compact:
                        raise ValueError(f"Missing contents entry for page {n}")
            else:
                sid = SECTIONS[i-1]["id"]
                expected = [0]
                if sid == "8.4":
                    expected.extend(PAGE[target] for group in REVIEW_LINKS for target in group)
                if sid in INTROS and "".join(INTROS[sid][1].split()) not in compact:
                    raise ValueError(f"Incomplete chapter introduction on {i+1}")
                if sid in ("导读", "8.5"):
                    intro = ESSAYS[sid]
                    labels = [intro["lead"], *(line for section in intro["sections"] for line in section),
                              intro["closing"]]
                    if "".join("".join(labels).split()) not in compact:
                        raise ValueError(f"Incomplete text on {i+1}")
                diagrams = [ROOT / "svg" / "flows" / name for _, name in
                            ESSAYS.get(SECTIONS[i-1]["id"], {}).get("flows", [])]
                if i in FIGURES:
                    chapter = FIGURES[i]
                    expected.extend(PAGE[n] for n in chapter["related"])
                    if title != chapter["title"]:
                        raise ValueError(f"Unexpected topic at {i+1}")
                    diagrams.append(ROOT / "svg" / chapter["file"])
            if i and "diagram" in SECTIONS[i-1]:
                diagrams.append(ROOT / "svg" / "flows" / SECTIONS[i-1]["diagram"])
            for diagram in diagrams:
                svg = ET.parse(diagram)
                standalone = {node for group in svg.findall(".//*[@class='standalone-footer']")
                              for node in group if node.get("class") != "caption"}
                labels = [e.text for e in svg.iter("{http://www.w3.org/2000/svg}text")
                          if e.text and e not in standalone]
                for label in labels:
                    if "".join(label.split()) not in compact:
                        raise ValueError((i + 1, label))
            links = page.get_links()
            if i and SECTIONS[i-1]["id"] not in compact:
                raise ValueError(f"Missing section identity at {i+1}")
            for j, link in enumerate(links):
                for other in links[:j]:
                    if link["page"] != other["page"] and (link["from"] & other["from"]).get_area() > 5:
                        raise ValueError(f"Overlapping targets at {i+1}")
            if Counter(a["page"] for a in links) != Counter(expected):
                raise ValueError(f"Unexpected targets at {i+1}")
            for a in links:
                if a["kind"] != pdf.LINK_GOTO or not page.rect.contains(a["from"]) or a["from"].is_empty:
                    raise ValueError(f"Invalid link on {i+1}")
            total += len(links)
            pix = page.get_pixmap(matrix=pdf.Matrix(.15, .15))
            if pix.is_unicolor:
                raise ValueError(f"Blank page at {i+1}")
        print(path.name, len(doc), "pages", total, "internal links")


if __name__ == "__main__":
    verify(ROOT / "enterprise-ai-agent.pdf")
