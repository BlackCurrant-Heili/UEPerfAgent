# Compatibility Matrix (v1.2.0-alpha)

## 已验证版本

| 项 | 已验证构建 | 状态 |
|---|---|---|
| UE 引擎 | **5.8.1**（Changelist 56057345，CompatibleChangelist 55116800，IsPromotedBuild=1） | ✅ BUILD_VERIFIED + LIVE_VERIFIED |
| 平台 | Windows 10/11 x64 | ✅ |
| Python | 3.10 / 3.12 / 3.14 | ✅ UNIT_TESTED |
| 编译工具链 | MSVC 14.44.35207 + Windows SDK 10.0.22621.0 | ✅ |

## 兼容策略

- **仅支持 UE 5.8.1**，不开展 UE 5.5–5.7 向下兼容。
- 后续 UE 版本纳入**逐版本验证计划**（每个版本独立编译 + 运行验证，不声明跨版本兼容）。
- 预编译插件 DLL 的兼容性由 **Engine Build ID / CompatibleChangelist** 决定，不同构建版本不通用。

## 引擎插件依赖

| 插件 | 位置 | 官方 5.8.1 |
|---|---|---|
| ModelContextProtocol | `Engine/Plugins/Experimental/ModelContextProtocol` | ✅ |
| ToolsetRegistry | `Engine/Plugins/Experimental/ToolsetRegistry` | ✅ |
| AllToolsets | `Engine/Plugins/Experimental/Toolsets/AllToolsets` | ✅ |
| RenderDocPlugin | `Engine/Plugins/Developer/RenderDocPlugin` | ✅ |
| PCG | `Engine/Plugins/PCG` | ✅ |

## AutoRTFM / ClangRTFM 说明

- 此前空白项目编译报 `ClangRTFM x64 must be installed`，根因是**特定不完整源码构建**缺失 `Restricted/NotForLicensees`（被裁剪）。
- **官方安装版（promoted）无此问题**，正常编译（Stage30 T2 已验证）。
- `Restricted/NotForLicensees` 不是所有用户的必备依赖。

## 能力边界

| 能力 | 状态 |
|---|---|
| 场景结构 / Pass 级诊断 | ✅ |
| Draw 级 GPU Duration | ✅（需 renderdoc-mcp） |
| 网格级 Draw→对象 | ✅（`r.ShowMaterialDrawEvents`） |
| 唯一组件级归因 | ❌（需引擎补丁，未实现） |
| Mutation / Rollback | ❌ 不提供 |
