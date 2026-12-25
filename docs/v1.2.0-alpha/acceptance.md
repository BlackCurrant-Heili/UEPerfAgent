# v1.2.0-alpha 验收报告（脱敏）

**日期：2026-12-25**
**结论：官方 UE 5.8.1 源码编译 + 预编译插件加载 + 安装/卸载安全流程均真实验证通过。**

## 验证结果（区分验证状态）

| 验证项 | 状态 |
|---|---|
| 官方 UE 5.8.1 源码插件编译 | ✅ BUILD_VERIFIED + LIVE_VERIFIED（空白项目 `Result: Succeeded`） |
| 预编译插件直接加载 | ✅ LIVE_VERIFIED（无 Intermediate 生成，免重新编译） |
| 8 工具集 + MCP + SchemaVersion=2 | ✅ LIVE_VERIFIED |
| 安装/卸载安全流程 | ✅ LIVE_VERIFIED（备份不删除、引擎自动检测、空格及中文路径） |
| 用户配置/历史证据保全 | ✅ LIVE_VERIFIED（备份保留自定义文件） |
| Python 回归测试 | ✅ 176 项全绿 |
| 完全无 VS 工具链安装 | ⚠️ 未独立验证（本机有 VS；预编译包免编译插件已证） |
| 唯一组件级对象归因 | ❌ 未实现（需引擎补丁，非本轮范围） |

## 引擎兼容性

- 仅验证官方安装版 UE 5.8.1（BuildId / CompatibleChangelist 55116800）。
- 后续 UE 版本尚未验证，不保证直接兼容。
- 官方安装版不需要完整引擎源码或 Restricted/NotForLicensees 内容。

## 发布产物

- `UEPerfAgent-v1.2.0-alpha-Source.zip`（源码包）
- `UEPerfAgent-v1.2.0-alpha-UE5.8.1-Win64.zip`（预编译插件包）
- `release_manifest.json`（SHA256 + Build ID + 验证状态）

详细 SHA256 见 release_manifest.json。
