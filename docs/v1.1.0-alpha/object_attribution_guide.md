# Object Attribution Guide (v1.1.0-alpha)

本文说明 UEPerfAgent v1.1.0-alpha 的对象级 GPU 归因能力、使用方法与边界。

## 能力概览

| 层级 | 说明 | 状态 |
|---|---|---|
| 结构身份 | Actor → Component → Mesh → Material + `PrimitiveComponentId`（唯一） | ✅ LIVE |
| 逐 Draw GPU Duration | renderdoc-mcp `GPU Duration` 计数器（REPLAY timing） | ✅ LIVE |
| 网格级 Draw→对象 | `r.ShowMaterialDrawEvents` 标记（材质 + 网格资源名） | ✅ LIVE |
| 唯一组件级 Draw→对象 | 共享 Mesh 的多 Actor 区分 | ❌ 需引擎补丁 |

## 使用方法

1. 采集：开启 `r.ShowMaterialDrawEvents 1`（编辑器 `-ExecCmds` 或取证范围），RenderDoc Capture。
2. 取证：`renderdoc_forensics_executor.py` 产出 markers / draws / GPU Duration。
3. 关联：`object_cost_analysis.build_mesh_level_association(draw_events, object_mapping)`。
4. 分类：`UNIQUE_MESH`（唯一对象）/ `SHARED_MESH`（共享 Mesh+材质）/ `UNKNOWN`。

## OceanPlane 真实诊断案例

真实场景 `/Game/Levels/0828` 中的 OceanPlane（`/Game/Ocean/FBX/OceanPlane.OceanPlane`）：

```
标记: UpdatreOceanMaterialDeep OceanPlane (1 instances)  -> Draw 0.63ms (2.36M indices)
标记: UpdatreOceanMaterialShallow OceanPlane (1 instances) -> Draw 1.45ms (5.11M indices)
```

- 两个 Draw 是**兄弟（sibling）Draw**（Deep/Shallow 两个材质 Section），**无父子重复计时**。
- OceanPlane 直接绘制成本 = Deep + Shallow = **2.08ms**（REPLAY timing，帧间有抖动）。
- 分类：`UNIQUE_MESH`（OceanPlane 网格在场景中唯一）。

## 边界（诚实声明）

- 网格级关联是**名称匹配**（标记的材质+资源名 ↔ 对象映射的材质+网格名），不是唯一组件身份。
- 共享相同 Mesh+Material 的两个 Actor 会产生**相同标记** → 分类 `SHARED_MESH`，不强行归属。
- `PrimitiveComponentId`（唯一）已可获取，但**无法写入 Draw 标记**（`FPrimitiveSceneProxy::ResourceName` 私有无 setter）——唯一组件级归因需引擎补丁。
