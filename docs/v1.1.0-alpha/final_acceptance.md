# v1.1.0-alpha 最终测试及验收报告

**日期：2026-12-24**

## 测试

| 项 | 结果 |
|---|---|
| Python 回归测试 | **176 tests 全绿**（13 模块） |
| 新增 Stage27.0（T0.1 分派 + T0.2 Manifest） | 14 tests |
| 新增 Stage27-29（成本分析 + 取证 + 网格级关联） | 15 tests |
| 导入冒烟 | 11/11 生产模块 clean |

## 现场验证（LIVE）

| 项 | 结果 |
|---|---|
| C++ 插件 SchemaVersion=2 | ✅ 真实 UBT 编译 + 重启 + MCP 验证（35 primitive，PrimitiveComponentId 唯一） |
| RenderDoc GPU Counter | ✅ `GPU Duration` 计数器，61/64 draws 逐 Draw 计时 |
| 网格级 Draw→对象 | ✅ `r.ShowMaterialDrawEvents` 独立提供标记（无补丁构建 `objdraw_003` 复验） |
| OceanPlane 成本 | ✅ Deep 0.63ms + Shallow 1.45ms（sibling Draw，无重复计时） |
| 统一 Agent 端到端 | ✅ `run_agent.py --mode live` COMPLETED（6 步） |
| 引擎核心 | ✅ 无残留修改（补丁已回退） |

## 未验证 / 未复验（如实标注）

| 项 | 说明 |
|---|---|
| 空白项目安装/编译 | 本轮未复验；v1.0.0-alpha 已 8/8 通过运行时验收，编译阻塞与引擎 `Restricted` 内容相关 |
| 真实共享 Mesh/Material 反例 | 逻辑+单测通过；真实隔离场景反例未跑（当前场景无受控共享对象） |
| Nanite/Lumen/VSM 对象级成本 | 未实现，如实标注 UNKNOWN |

## 结论

v1.1.0-alpha 实现 Draw 级 GPU 时序 + 网格级对象归因，核心能力均真实验证；唯一组件级归因受引擎限制，如实标注。不把单测/历史测试冒充现场验收。
