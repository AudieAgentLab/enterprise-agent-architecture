# 离线实验目录

[返回首页](../README.md) · [架构图解](../docs/atlas.md) · [故障验证矩阵](../docs/verification.md)

在仓库根目录运行 `python -m labs --trace`，可查看从来源选择到投递确认的事件序列。报告任务复用授权、聚合、文件选择与 SQLite 回执逻辑。下列专项实验可独立启动，分别控制一个或一组条件，全部使用合成数据。

**选择一组对照。** 查看上下文管理时，比较固定来源与移动目标的补读次数。查看恢复机制时，分别运行 `python -m labs --case reconciled` 和 `python -m labs --case unknown`，对照相同投递结果下调用方能取得的不同证据。其余实验独立初始化，版本号只在各自轨迹内有效。

## 进阶实验

| 命令 | 观察点 | 说明 |
| --- | --- | --- |
| `python -m labs.window_tradeoff` | 比较两种策略和两种容量，分别核对固定第 12 组、倒数第 5 组与倒数第 20 组。`shifts` 统计起点移动，`readbacks` 统计补读 | [窗口与证据](../docs/benchmarks.md) |
| `python -m labs.placement` | 选定同名原件。用 `--revoked` 或 `--changed` 检查派发条件，用 `--handoff ready`、`--handoff expired` 或 `--handoff revoked` 验证临时稿能否跨工作区使用 | [工作区与输入](../docs/architecture.md) · [临时稿续做](../docs/task-history.md) |
| `python -m labs.capacity` | 对比平稳与突发到达，加 `--hold 8` 延长占用 | [容量与成本](../docs/measurements.md) |
| `python -m labs.fencing` | 交换旧写入、资源端屏障与接管通知的顺序 | [写入窗口](../docs/replicas.md) |
| `python -m labs.scheduler --weight 2 --a-cost 4` | 改变估计成本，区分派发次数与服务量 | [多租户调度](../docs/scheduling.md) |
| `python -m labs.faults` | 对照九种路径的接管动作与写入数。加 `--case damaged --json` 可区分字段偏差和整行丢失 | [端到端故障注入](../docs/fault-injection.md) |
| `python -m labs.replicas --case paused --replicas 5 --json` | 比较当选数、迟到写入和剩余预算 | [多副本接管](../docs/replicas.md) |
| `python -m labs.events` | 从事件流重建进度，核对历史检查点 | [执行轨迹](../docs/task-history.md) |
| `python -m labs.resume` | 原命令查询、进程续接与预算耗尽 | [恢复边界](../docs/task-history.md) |
| `python -m labs.request_diff` | 仅追加、工具变化和键顺序变化 | [协议对比](../docs/model-requests.md) |
| `python -m labs.adapters` | 两类消息结构的调用身份与计量映射 | [适配原则](../docs/model-requests.md) |
| `python -m labs.loading` | 调整工具数量和选择次数，观察加载开销 | [对照实验](../docs/model-requests.md) |
| `python -m labs.retrieval` | 授权、旧版本、重复命中与空目标 | [检索评测](../docs/evaluation.md) |
| `python -m labs.delivery` | 实际生成并回读两份同名 CSV 文件 | [交付评测](../docs/evaluation.md) |

## 基础示例

每条命令都能直接运行。除回执实验通过参数切换查询资格外，其余示例一次输出多组结果。

| 实验 | 命令 | 对照条件 | 观察结果 |
| --- | --- | --- | --- |
| [上下文投影](./context_window.py) | `python examples/context_window.py` | 单份大回执、连续小回执、原图换版 | 两组回执分别压到 64、96。表格与图片引用占 68，补读原图后占 112 |
| [调用配对与版本](./runtime_trace.py) | `python examples/runtime_trace.py` | 两次响应都使用槽位 1，先乱序到达，再移除 A 的回执 | A 留空，B 的结果不会被归入 A |
| [能力与授权](./capabilities.py) | `python examples/capabilities.py` | 固定发现时的定义，分别换版、撤权和停用 | 换版要求重新加载，撤权和停用返回不可用 |
| [丢失回执](./recovery.py) | `python examples/recovery.py` 和 `python examples/recovery.py --no-query` | 接收端都已写入一次，仅改变调用方查询资格 | 可查询时确认受理，禁止查询时保留 `unknown`。`writes` 由实验程序独立清点 |
| [并发只读分支](./parallel_tools.py) | `python examples/parallel_tools.py` | 中间分支分别返回权限错误与空列表 | 两个同名分支始终保留各自位置，末项数值 0 也被保留 |
| [跨源聚合](./aggregation.py) | `python examples/aggregation.py` | 末条事件从区间右端点 6 移至 5 | X 的计数从 3 增至 4，时长保持 5。Y 的时长始终缺失 |
| [计量与耗时](./measurements.py) | `python examples/measurements.py` | 分别缩短 B 与 A 的执行时间 | B 耗时减半，端到端仍为 8,000 ms。A 缩短 1,500 ms 后，C 决定汇总起点，端到端降至 7,100 ms |

## 从输出回到工程判断

- **输入与权限**　窗口实验使用抽象预算单位。只有来源标记完整时，撤权才能正确排除派生内容。遇到不可见分组就停止回溯是一种保守的示例策略。真实系统还要对回读入口重新鉴权。共同前缀中的块数不能代替模型服务返回的 Token 计量。
- **工具与并发**　目录示例在同一进程中检查当前定义。真实派发还应由目标服务核对操作资格。并发实验只调度相互独立的只读函数。回执示例中的乱序表示归档读取顺序，不改变有依赖调用的因果顺序。
- **执行与交付**　文件名相同的两个版本按标识选择。接收端的记录只说明受理情况，不能证明内容正确或目标已读。详见[丢失回执实验](../docs/fault-injection.md)。
- **跨源聚合**　示例假设事件已去重、区间互不重叠且单位统一。若源接口只按创建时间筛选，可能漏掉跨越统计起点的区间。见[跨系统取数图](../svg/6.1-enterprise-delivery.svg)。

## 测试入口

```bash
python -m unittest -v
```

[调用与计量](../tests/test_examples.py) · [故障恢复](../tests/test_recovery.py) · [窗口、权限、并发与聚合](../tests/test_boundaries.py)
