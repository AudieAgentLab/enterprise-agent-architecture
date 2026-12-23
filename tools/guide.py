"""从架构图和章节清单生成工程实践手册。"""
import json
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as pdf
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PARTS = json.loads((HERE / "chapters.json").read_text(encoding="utf8"))
ESSAYS = json.loads((HERE / "essays.json").read_text(encoding="utf8"))
STYLE = (HERE / "guide.css").read_text(encoding="utf8")
SECTIONS = [ch for part in PARTS for ch in part["sections"]]
HEADINGS = {ch["id"]: part["heading"] for part in PARTS for ch in part["sections"]}
PAGE = {ch["id"]: i for i, ch in enumerate(SECTIONS, 1)}
FIGURES = {i: ch for i, ch in enumerate(SECTIONS, 1) if "file" in ch}
SHORT = ["目录"] + [ch["short"] for ch in SECTIONS]
INTROS = {part["sections"][0]["id"]: (n, part["intro"])
          for n, part in enumerate(PARTS, 1) if "intro" in part}
REVIEW_LINKS = [("2.1", "2.6", "2.3"), ("1.3", "3.2", "5.1"), ("5.2", "6.2", "6.3"),
                ("3.1", "6.1", "8.1"), ("5.3", "8.2", "8.3")]


def outline():
    entries = [[1, SHORT[0], 1]]
    for n, part in enumerate(PARTS, 1):
        entries.append([1, f"{n}  {part['heading']}", PAGE[part["sections"][0]["id"]] + 1])
        for ch in part["sections"]:
            label = ch["id"] if ch["id"] == "导读" else ch["id"] + "  " + ch["short"]
            entries.append([2, label, PAGE[ch["id"]] + 1])
    return entries


def page_titles():
    return ["企业级 AI Agent 架构与工程实践"] + [ch["title"] for ch in SECTIONS]


def cover(titles):
    parts = ["<div class='index'>"]
    for n, part in enumerate(PARTS, 1):
        start = PAGE[part["sections"][0]["id"]]
        parts.append(f"<div><div class='section' data-page='{start}'><b>{n:02}</b>{escape(part['heading'])}</div>")
        for ch in part["sections"]:
            dest = PAGE[ch["id"]]
            parts.append(f"<div class='entry' data-page='{dest}'><b>{ch['id']}</b>"
                         f"<span>{escape(titles[dest])}</span><em>{dest+1:02}</em></div>")
        parts.append("</div>")
    return "".join(parts) + "</div>"


def bookend(sid):
    data = ESSAYS[sid]
    parts = [f"<div class='preface'><p>{escape(data['lead'])}</p>"]
    for heading, *paragraphs in data["sections"]:
        parts.append(f"<h2>{escape(heading)}</h2>")
        for text in paragraphs:
            if text.startswith("示例　"):
                parts.append(f"<p class='example'><strong>示例</strong>　{escape(text[3:])}</p>")
            else:
                parts.append(f"<p>{escape(text)}</p>")
    parts.append(f"<p class='closing'>{escape(data['closing'])}</p></div>")
    return "".join(parts)


def essay(sid):
    data = ESSAYS[sid]
    if "flows" in data:
        parts = []
        for label, name in data["flows"]:
            diagram = (ROOT / "svg" / "flows" / name).read_text(encoding="utf8")
            parts.append(f"<h2>{escape(label)}</h2>{diagram}")
        return "<div class='flows'>" + "".join(parts) + "</div>"
    out = [f"<p>{escape(data['lead'])}</p><div class='trace'>"]
    for n, (label, detail) in enumerate(data["steps"], 1):
        out.append(f"<section><b>{n:02}</b><div><h2>{escape(label)}</h2><p>{escape(detail)}</p></div></section>")
    out.append(f"</div><code>{escape(data['cmd'])}</code><p class='limit'>{escape(data['note'])}</p>")
    return "".join(out)


def labs():
    rows = [
        ("两个租户争用一个沙箱",
         "python -m labs.scheduler --steps 12",
         [("调度策略", "派发顺序", "A / B"),
          ("FIFO", "AAAAAAAAAAAA", "12 / 0"),
          ("权重 2:1", "ABAABAABAABA", "8 / 4"),
          ("A 成本乘四", "ABBABBABBABB", "4 / 8")],
         "每项实际占用一步。追加 --a-cost 4 后，A 的估计成本增加，启动次数从 8 降到 4。对照第 7.3 节，那里改变了实际占用时长。"),
        ("一份报告，三个退出位置",
         "python -m labs.faults",
         [("退出位置", "恢复动作", "接收端记录数"),
          ("intent", "查证后仍未确认", "0 → 0"),
          ("receiver", "查询原操作，确认受理", "1 → 1"),
          ("receipt", "用已有回执修复事件", "1 → 1")],
         "两个数据库独立提交。实验能看到 intent 组写入为零，调用方却只知道派发意图已登记。查询暂时无记录，原请求仍可能在途。")]
    parts = []
    for i, (title, cmd, table, note) in enumerate(rows, 1):
        parts.append(f"<article><h2>0{i}　{title}</h2><code>{cmd}</code><table>")
        for row in table:
            parts.append("<tr>" + "".join(f"<td>{s}</td>" for s in row) + "</tr>")
        parts.append(f"</table><p>{note}</p></article>")
    return "".join(parts)


def takeover():
    lead = "候选者在租约有效期内读取同一份快照。能否接管取决于写事务中的重读结果，能否确认投递还取决于原操作、权限与剩余预算。"
    steps = [
        ("32", "保留原操作",
         "第 1 代持有者沿用原操作与剩余一次查询机会。三个候选进程各自读取相同的租约快照。"),
        ("35", "续租分支",
         "若原持有者把期限从 36 延长至 39，三个候选者在时刻 36 重读时均放弃接管。"),
        ("36", "接管分支",
         "若没有续租，只有一个事务可以把代次从 1 改为 2。接管方仍要核对权限、原操作和预算。"),
        ("36+", "迟到的结果",
         "若原持有者已花掉查询机会，新持有者暂停。原持有者迟到的确认也会被拒绝，接收端仍只有一条记录。")]
    parts = [f"<p>{lead}</p><div class='trace'>"]
    for tick, header, note in steps:
        parts.append(f"<section><b>{tick}</b><div><h2>{header}</h2><p>{note}</p></div></section>")
    parts.append("</div><code>python -m labs.replicas --case paused --json</code>")
    parts.append("<p class='limit'>默认三个候选在同一台主机上竞争 SQLite 写锁。原持有者在 32 预扣最后一次查询，接管方在 36 取得第 2 代租约，余额仍为 0。第 8.2 节讨论独立文件服务的写入保护。</p>")
    return "".join(parts)


def review():
    steps = [
        ("恢复请求，保留原始选择", "模型窗口收缩，先找回选中第二份表的依据。前缀失效只影响计算复用。",
         "重新核权后回读 S2 的第 3 版。若读权已撤销，不能改用同名的 S1。"),
        ("定位在途命令，避免重复计算", "输出流中断时，沿工作区 W7、实例 I2 和命令 C9 查进程，不能只看进程号。",
         "仍在运行就续接，已退出就补收输出。无法核实归属时，保留资源占用。"),
        ("核对交付版本，分开处理资源回收", "脚本返回成功，文件也能打开。逐行回读却发现首稿把缺失值写成了零。",
         "保留首稿，独立核验修订稿 V2。保存版本后再释放工作区，投递单独记账。"),
        ("查证原操作，保留未知结果", "接收端已保存 V2，调用方在保存回执前退出。双方记录暂时不一致。",
         "按原操作、目标和版本查询。若查询被拒，只能确认文件已生成，不能补发。"),
        ("核对接管边界，解释最后一次查询", "旧持有者已查到结果，提交前失去租约。新持有者接管，却没有剩余次数。",
         "拒绝旧写入能防止错误确认，仍可能留下未决任务。复核证据还需独立授权。")]
    parts = ["<p>report-42 的前十条事件完全相同。响应丢失后，查询资格决定了能否追加第十一条确认事件。以下五项分别对应输入、计算、文件、投递与接管的独立故障样例。</p>"]
    for k, (title, observation, action) in enumerate(steps):
        targets = [PAGE[sid] for sid in REVIEW_LINKS[k]]
        links = "".join(f"<span data-page='{j}'>{SHORT[j]}</span>" for j in targets)
        parts.append(f"<article class='card'><h2><strong>0{k+1}</strong>{title}</h2>"
                     f"<p>{observation}</p><p>{action}</p>{links}</article>")
    return "".join(parts)


def body(i, titles):
    layout = "topic" if i else "front"
    if i == 0:
        caption = "Enterprise AI Agent Engineering"
        content = cover(titles)
    else:
        ch = SECTIONS[i-1]
        sid = ch["id"]
        opening = ""
        if sid in INTROS:
            n, intro = INTROS[sid]
            opening = (f"<aside><div><b>第 {n} 章　导读</b>{escape(HEADINGS[sid])}</div>"
                       f"<p>{escape(intro)}</p></aside>")
        if i in FIGURES:
            directory = ROOT / "svg"
            return opening + (directory / ch["file"]).read_text(encoding="utf8")
        caption = ("第一章导读" if sid == "导读" else sid) + "  /  " + HEADINGS[sid]
        special = {"5.3": takeover, "8.1": labs, "8.4": review}
        if sid in ("导读", "8.5"):
            content = bookend(sid)
        else:
            content = special[sid]() if sid in special else essay(sid)
        if "diagram" in ch:
            diagram = (ROOT / "svg" / "flows" / ch["diagram"]).read_text(encoding="utf8")
            layout += " illustrated"
            lead, _, rest = content.partition("</p>")
            content = f"{lead}</p><figure>{diagram}</figure>{rest}"
        if opening:
            layout += " chapter"
            content = opening + content
    return (f"<main class='{layout}'><header>企业级 AI Agent 工程实践<span>{escape(caption)}</span></header>"
            f"<h1>{escape(titles[i])}</h1>{content}</main>")


def footer(i):
    label = SHORT[0]
    refs = []
    if i:
        sid = SECTIONS[i-1]["id"]
        name = f"{sid}　{SHORT[i]}" if sid != "导读" else "第一章　导读"
        label = f"<span data-page='0'>{escape(name)}</span>"
        if i in FIGURES and sid != "1.1":
            # 1.2 的前三个专题可直接从图中的模块跳转。
            targets = FIGURES[i]["related"]
            for target in targets[-1:] if sid == "1.2" else targets:
                dest = PAGE[target]
                refs.append(f"<span data-page='{dest}'>{target} {escape(SHORT[dest])}</span>")
    return (f"<footer>{label}<div class='refs'>{''.join(refs)}</div>"
            f"<b>{i+1:02} / {len(SHORT)}</b></footer>")


# 图集保留独立图注，手册将交叉引用和页码合并排版。
MEASURE = """() => {
  const caption = document.querySelector('.standalone-footer .caption')
  if (caption) document.querySelector('footer .refs').textContent = caption.textContent
  document.querySelectorAll('.standalone-footer').forEach(e=>e.remove())
  const rect = el => {
    const b = el.getBoundingClientRect()
    return [b.left,b.top,b.right,b.bottom]
  }
  const links = [...document.querySelectorAll('[data-page]')].map(e=>[rect(e),+e.dataset.page])
  let errors = []
  for (const e of document.querySelectorAll('footer,main,.entry span,.card,.card p,h1')) {
    if (e.scrollWidth>e.clientWidth+1 || e.scrollHeight>e.clientHeight+1) errors.push(e.textContent.slice(0,50))
  }
  for(const svg of document.querySelectorAll('svg')){
    const [left,top,maxX,maxY] = rect(svg)
    const texts = [...svg.querySelectorAll('text')]
    for (const t of texts) {
      let [x,y,right,bottom]=rect(t)
      if(x < left-1 || right>maxX+1 || y<top-1 || bottom>maxY+1)errors.push(t.textContent)
    }
  }
  const topics = [...document.querySelectorAll('svg [data-topic]')].map(e=>[rect(e),e.dataset.topic])
  // Four CSS pixels map to three whole PDF points, including fractional line heights.
  const height = Math.ceil(document.body.getBoundingClientRect().height / 4) * 4
  return {links,topics,errors,height}
}"""


def cross_links(i, info):
    topics = info["topics"]
    if not topics:
        return []
    if [sid for _, sid in topics] != FIGURES[i]["related"][:len(topics)]:
        raise ValueError((i, "Diagram topics differ from chapter index"))
    return [(rect, PAGE[sid]) for rect, sid in topics]


def render(tab, path):
    titles = page_titles()
    title = titles[0]
    doc = pdf.open()
    links = []
    for i in range(len(titles)):
        main = body(i, titles)
        html = f"<!doctype html><html lang='zh-CN'><style>{STYLE}</style><body>{main}{footer(i)}</body></html>"
        tab.set_content(html)
        tab.evaluate("document.fonts.ready")
        info = tab.evaluate(MEASURE)
        if info["errors"]:
            raise ValueError((i,info["errors"]))
        height = info["height"]
        data = tab.pdf(width="1800px", height=f"{height}px",print_background=True)
        with pdf.open(stream=data,filetype="pdf") as source:
            if len(source)!=1:
                raise ValueError((i,"page overflow"))
            doc.insert_pdf(source,links=False)
        matrix = pdf.Rect(0,0,1800,height).torect(doc[i].rect)
        for rect,dest in info["links"] + cross_links(i,info):
            links.append((i,pdf.Rect(rect)*matrix,dest))
    for i,rect,dest in links:
        doc[i].insert_link({"kind":pdf.LINK_GOTO,"from":rect,"page":dest,"to":pdf.Point(0,0)})
    doc.set_toc(outline(), collapse=1)
    # XYZ 目标保留页面顶部，在支持文档初始视图的阅读器中以 70% 打开。
    first = doc[0]
    destination = f"[{first.xref} 0 R /XYZ 0 {first.rect.height:.3f} 0.7]"
    doc.xref_set_key(doc.pdf_catalog(), "OpenAction", destination)
    doc.set_metadata({"title":title,"subject":"企业级 Agent 的上下文工程、隔离执行、故障接管与可核验交付"})
    doc.save(path,garbage=4,deflate=True)
    doc.close()
    with pdf.open(path) as book:
        for i,page in enumerate(book):
            text = "".join(page.get_text().split())
            if "".join(titles[i].split()) not in text or f"{i+1:02}/{len(titles)}" not in text:
                raise ValueError((i,text[:110]))
            actual = sorted(a["page"] for a in page.get_links())
            if actual != sorted(j for source,_,j in links if source==i):
                raise ValueError((i,"broken link"))
            page.get_pixmap(matrix=pdf.Matrix(.1,.1))
    print(len(titles), "pages", len(links), "links", flush=True)


def main():
    with TemporaryDirectory(dir=ROOT) as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        tab = browser.new_page(viewport={"width":1800,"height":3800})
        tab.route("**/*",lambda route:route.abort())
        tab.emulate_media(media="print")
        output = Path(tmp) / "enterprise-ai-agent.pdf"
        render(tab, output)
        browser.close()
        output.replace(ROOT / output.name)


if __name__ == "__main__":
    main()
