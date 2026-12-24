# 支持能力矩阵 & Known Limitations (v1.1.0-alpha)

## 能力矩阵

| 能力 | 状态 | 验证方式 |
|---|---|---|
| 场景结构诊断（Pass/类级） | ✅ | LIVE |
| GPU Pass 成本排名 | ✅ | Insights |
| 逐 Draw GPU Duration | ✅ LIVE | renderdoc-mcp GPU Duration 计数器 |
| RenderDoc 自动取证 | ✅ LIVE | 真实 D3D12 capture |
| 对象结构身份（PrimitiveComponentId 唯一） | ✅ LIVE | C++ SchemaVersion=2 |
| 网格级 Draw→对象 | ✅ LIVE | `r.ShowMaterialDrawEvents` |
| 网格级对象直接成本 | ✅ LIVE | OceanPlane 1.79–2.08ms |
| 自然语言对象诊断 | ✅ LIVE | run_agent COMPLETED |
| 动态调查执行链 / Manifest 回放 | ✅ | 修复 + 单测 |

## 未实现 / BLOCKED

| 能力 | 状态 | 原因 |
|---|---|---|
| 唯一组件级 Draw→对象（共享 Mesh 区分） | ❌ | `ResourceName` 无 setter、无既有标记携带 PrimitiveComponentId；需引擎补丁 |
| Nanite Cluster / Material Bin 精确对象级成本 | ❌ | 渲染路径不逐 Primitive |
| Lumen / VSM 完整对象级成本 | ❌ | 无逐对象归属 |
| HISM / PCG 每实例独立 GPU 耗时 | ❌ | 共享/合并 Draw |
| 全部 GPU Pass 对象级无重叠求和 | ❌ | 跨 Pass 重叠无法归并 |
| 生产 Mutation / Rollback | ❌ 不提供 | 只读设计 |

## Known Limitations

1. 网格级关联是**名称匹配**（材质+网格资源名），非唯一组件身份；共享 Mesh+Material 会碰撞（归 SHARED_MESH）。
2. RenderDoc Replay Timing ≠ 原始 Insights Timing，禁止混加。
3. 无证据证明具体量化优化收益（`verifiedBottleneck` 恒空）。
4. 公开版本只读，无 Mutation / Rollback / SavePackage。
5. 源码编译需完整引擎；本版本在 Srpg 工程编译验证通过（`Result: Succeeded`），空白项目编译未本轮复验（v1.0.0-alpha 记录的 `ClangRTFM x64 must be installed` 阻塞与引擎 `Restricted` 内容相关）。
6. renderdoc-mcp 的 draw 与 marker 事件 ID 空间可能不一致，跨工具关联需谨慎。
