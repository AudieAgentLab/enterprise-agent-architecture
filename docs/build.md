# 手册构建与持续集成

[首页](../README.md) · [工作流](../.github/workflows/ci.yml) · [构建脚本](../tools/guide.py)

## 本地复现

手册共八章。第 1 页为目录，第 2 页为第一章导读，第 3 页为系统总图，随后是决策与执行闭环。第二至第八章在章首页加入短导读，8.4 复盘故障，8.5 以结束语回应第一章。章标题和一级书签指向各章首页。

运行实验和 Benchmark 只需 Python 3.11 标准库。构建 PDF 另需 Chromium 和字体。建议在独立 Python 3.11 虚拟环境安装[构建依赖](../tools/requirements.txt)。Windows 使用微软雅黑和 Arial，Ubuntu 安装 fonts-noto-cjk 和 fonts-liberation。命令从项目根目录执行。

```bash
python -m pip install -r tools/requirements.txt
python -m playwright install chromium --only-shell
python tools/guide.py
python tools/check_guides.py
python -m unittest -v
python -m benchmarks --check
```

首次安装依赖需要联网。构建阶段只使用本地资料，浏览器拒绝外部请求。构建器在临时目录中生成手册，核对页面与跳转后替换根目录的 `enterprise-ai-agent.pdf`。若阅读器锁定了文件，请关闭对应文件后再构建。

## 编辑和验收

1. [章节清单](../tools/chapters.json)定义标题、书签、章导读 `intro` 及关联专题 `related`。页码由清单顺序决定，正文页脚的节名可返回目录。
2. README 与手册 1.1 共用系统总图。1.1 和 1.2 用 `data-topic` 标记图内跳转区域，其他关联专题按清单生成页脚链接。独立图的 `standalone-footer` 仅在图集中显示，手册将其中的 `caption` 并入页脚。
3. [正文清单](../tools/essays.json)保存第一章导读、结束语、文字专题和 1.4 的双图。租约接管、实验表与故障复盘由[构建脚本](../tools/guide.py)排版。复盘中的跳转目标与 `REVIEW_LINKS` 顺序一致。
4. 图文页依次展示标题、阅读提示、`diagram` 指定的流程图和分析。手册与图集共用 `svg/flows` 下的源文件。[样式表](../tools/guide.css)控制正文和页脚。
5. [校验脚本](../tools/check_guides.py)检查目录、标题、书签、图中文字、关联跳转和渲染，并复核 PDF 的初始视图。构建器把首页缩放设为 70%，阅读器若恢复上次阅读状态，实际显示比例可能不同。
6. 导读使用正文清单中的 `lead`、`sections` 与 `closing`。修改后同步[第一章](./architecture.md#从开源组件到企业级-agent-系统)，复核目录、章书签与连续翻页的落点。技术专题和实验入口见[实验目录](../examples/README.md)。

## 复核随实验变化的图表

在调整窗口参数后，运行 `python -m labs.window_tradeoff` 和 `python -m unittest tests.test_window_tradeoff`。核对第 2.4 节的两段阴影、固定材料的实际回读位置及[实验表](./benchmarks.md)。图以组数表示容量。若改用真实字节或 Token，需要重新定义横轴与样本。

[图集](./atlas.md)的小节顺序来自章节清单，架构图标题取自 SVG 的 `title`，其他小节采用清单标题。每张源图只嵌入一次。`python -m unittest tests.test_handbook` 对照小节标题、嵌图顺序、导读全文与架构决策索引。阅读入口统一指向根目录中的 `enterprise-ai-agent.pdf`。

## CI 范围

推送、拉取请求和手动触发均使用只读仓库权限。测试作业运行离线回归和五组基准。手册作业先核对已有 PDF，再从项目源文件重建并复核，保留重建产物供审阅。工作流不提交文件，不创建 Release，不部署服务。
