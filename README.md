# 企业级 AI Agent 架构与工程实践

**Enterprise AI Agent Engineering**　·　[工程验证](https://github.com/AudieAgentLab/enterprise-agent-architecture/actions/workflows/ci.yml)　·　[MIT](./LICENSE)

本项目分享企业级 AI Agent 在共享云端环境中的参考架构与工程实践。围绕长任务的执行过程，讨论模型推理、工具调用、隔离计算与持久化状态如何协同，以及多租户环境中的权限治理、资源调度与可靠交付。

**[35 页中文手册](./enterprise-ai-agent.pdf)**　·　[28 张架构与流程图](./docs/atlas.md)　·　[21 个示例与实验](./examples/README.md)　·　[5 组基准实验](./docs/benchmarks.md)

## 系统架构

**任务进度独立于模型窗口和沙箱寿命。** 历史收缩后，平台按版本回读原件。执行节点切换时，先查原命令是否仍在运行，再决定续接进程还是从已核验的中间文件继续。外部投递超时后，按原操作标识查回执，结果未知时不自动重发。

[架构导读](./docs/architecture.md#从开源组件到企业级-agent-系统) · [放大总图](./svg/1.1-runtime-overview.svg) · [决策与执行闭环](./svg/1.2-runtime-coordination.svg) · [技术讨论](./docs/discussions.md)

[![企业级 AI Agent 系统架构。任务按组织与空间授权，模型按需读取来源，运行时调度工具、沙箱与子智能体。回执进入任务记录与后续推理。](./svg/1.1-runtime-overview.svg)](./svg/1.1-runtime-overview.svg)

## 架构与专题

**Agent Harness** 组织模型可见的目标、证据、工具与反馈。**Agent Runtime** 依据当前权限和预算派发操作、分配资源并处理接管。两者通过调用记录衔接，文件服务与接收端分别提供版本和受理凭据。具体分工与适用条件见[架构决策索引](./docs/decisions.md)。

以一份反复核对的表格为例。将正文换成带版本的引用可以缩短输入。如果引用只指向沙箱里的临时路径，回收实例就会切断后续推理对原件的访问。把原件和已核验的产物保存在工作区之外，平台才能在释放算力后继续复核。由此增加的回读、授权与存储开销，也要计入整项任务的成本。

| 章节 | 核心取舍 | 设计与实现 |
| --- | --- | --- |
| 01　系统架构 | 从本地执行迁到共享资源池后，进程身份、数据读权和文件归属要分别管理 | [部署边界](./docs/architecture.md) · [决策与执行图](./svg/1.2-runtime-coordination.svg) |
| 02　上下文与缓存 | 应用侧按预算收缩历史，保留文件与图片版本。结合补读成本判断前缀复用的收益 | [单会话超限与压缩](./docs/model-requests.md) · [窗口对照](./labs/window_tradeoff.py) |
| 03　执行与调度 | 原进程存活时可以续接，实例更换后可从已保存的中间文件续做。预热和保留工作区都会占用共享资源 | [沙箱与存储](./docs/task-history.md) · [资源调度](./docs/scheduling.md) |
| 04　记忆、知识与能力 | 分离个人偏好、组织知识和真实调用资格，处理索引滞后、版本切换与职责交接 | [组织治理](./docs/decisions.md#adr-03-个人记忆与组织知识) · [授权检索](./labs/retrieval.py) |
| 05　可靠性与安全 | 多副本竞争执行权，接管时继承剩余预算，写入时拒绝过期持有者 | [协同恢复图](./svg/5.1-runtime-continuity.svg) · [租约与写入保护](./docs/replicas.md) |
| 06　数据与交付 | 从源记录核对到实际下载版本，把内容质量和外部受理分开判断 | [评测方法](./docs/evaluation.md) · [文件核验](./labs/delivery.py) |
| 07　观测与性能 | 沿关键路径解释耗时，比较每份合格交付的成本，计入失败和未完成任务 | [指标口径](./docs/measurements.md) · [五组基准](./docs/benchmarks.md) |
| 08　实验与决策 | 改变进程退出位置，观察接管者还能依据哪些记录继续操作 | [故障注入](./docs/fault-injection.md) · [架构决策](./docs/decisions.md) |

## 可运行的工程示例

在项目根目录使用 Python 3.11。示例采用标准库和合成数据，无需模型密钥、数据库服务或云账号。

**示例　报告已经保存，投递回执丢失。** 分别在允许查询和无法查询的条件下运行。两次实验使用相同的合成数据，各自初始化。

```bash
python -m labs --case reconciled --trace
python -m labs --case unknown --trace
```

两条路径都选中修订稿 `v2`，实验程序在接收端都只观察到一条记录。第一条通过查询确认受理，第二条停在 `unknown`。执行者看不到实验程序的计数，也不能把剩余的查询机会改成再次投递。可对照[两次中断的事件序列](./svg/flows/recovery-trace.svg)。

只想看最小实现，可以运行 `python examples/recovery.py`。

```text
before restart: unknown, writes=1
after restart: accepted, writes=1
```

## 如何解读实验

在[上下文实验](./docs/benchmarks.md)中，固定 30 组容量并追加 52 次，分批收缩让窗口起点只移动 2 次。反复核对同一份材料只需补读 2 次，改查倒数第 20 组却要补读 30 次。访问模式改变了策略的代价，起点移动次数本身无法说明模型费用或任务质量。

项目包含 **18 张架构图、10 张流程与实验图、7 个基础示例和 14 个进阶实验**。公开示例采用独立实现和合成数据。文件读写、进程退出和 SQLite 事务在本地执行，模型、云资源和授权变化由实验模拟。各组的输入、观察指标和适用范围见[验证矩阵](./docs/verification.md)。

运行 `python -m unittest -v` 检查示例，运行 `python -m benchmarks --check` 比对基线。[手册构建](./docs/build.md) · [贡献指南](./CONTRIBUTING.md)

## MIT 开源许可

原创代码、文档、SVG 与 PDF 统一采用 [MIT 许可](./LICENSE)。复制或分发全部或实质部分时请保留版权和许可声明。第三方工具与字体遵循各自的许可。
