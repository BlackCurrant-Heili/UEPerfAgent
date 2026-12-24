# GPU Timing 与成本口径说明 (v1.1.0-alpha)

本文说明 UEPerfAgent 使用的各类 GPU 时序与成本口径，**禁止混算**。

## 时序口径

| 口径 | 含义 | 来源 | 性质 |
|---|---|---|---|
| RenderDoc Replay GPU Duration | 逐 Draw 回放耗时 | renderdoc-mcp `fetch_counters`（GPU timestamp delta） | **REPLAY**，非原始运行 |
| Insights Original GPU Timing | 原始运行 Pass 耗时 | Unreal Insights（timer） | **原始运行** |

> **RenderDoc Replay Timing 不等于原始 Insights Timing**，二者是不同采集、不同口径，禁止直接相加或互相替代。

## 成本口径（`object_cost_analysis.py`）

| 口径 | 含义 | 何时可用 |
|---|---|---|
| Direct Draw Cost | 唯一对象的独占 Draw 之和 | `UNIQUE_MESH`（唯一网格）或已验证唯一组件 |
| Shared Draw Cost | 多对象共享的 Draw | `SHARED_MESH` / 合并 Draw / Instancing |
| Estimated Contribution | 结构/计数器估算（**无数值**） | 结构候选 |
| Measured Marginal Cost | A/B 实验增量 | 只读诊断**不可得**，恒 UNKNOWN |

## 纪律（已用测试锁死）

- 禁止把 Pass 总耗时赋给单个对象（如 SingleLayerWater 总成本 ≠ OceanPlane 成本）。
- 禁止共享 Draw 重复累计进每个候选对象。
- 无法确定唯一对象身份的 Draw **不计入独占对象成本**（归 SHARED 或 UNKNOWN）。
- 排名仅对同口径、可信、可比较的测量值进行；无对象级测量值时排名为空。

## OceanPlane 2.08ms 的口径

`2.08ms = Deep(0.63ms) + Shallow(1.45ms)`，是两个**兄弟（sibling）Draw** 的逐 Draw REPLAY GPU 时长之和（两个材质 Section），**无父子重复计时**；它是 REPLAY 口径，不是原始运行 timing、不是 Pass 成本。
