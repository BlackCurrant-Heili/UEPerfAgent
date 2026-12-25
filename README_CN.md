# UEPerfAgent — 只读 Unreal 性能诊断工具

[English](README.md) · [中文](README_CN.md)

UEPerfAgent 是一套**只读**的 Unreal Engine 性能诊断工具链 + 确定性分析 Agent。
它采集场景结构、CSV/Insights 时序、GPU Pass 成本，运行冻结规则引擎与规则式
知识库，产出定量诊断与优化建议。**它不是训练出的 AI 模型**——规则引擎是确定性
三值逻辑，知识库是证据驱动的映射表。

> **仅只读。** 本发布**不含** Mutation / Rollback / 写入路径，绝不修改关卡、
> 不 SavePackage、不修改冻结 Policy。

### v1.1.0-alpha 新增

- **Draw 级 GPU Duration**：renderdoc-mcp GPU 计数器获取逐 Draw 真实回放耗时。
- **RenderDoc 自动取证**（`renderdoc_mcp_client` + `renderdoc_forensics_executor`）。
- **网格/材质级绘制关联**：基于引擎既有 `r.ShowMaterialDrawEvents`（无需修改引擎核心）。
- **C++ 对象身份 SchemaVersion=2**（`PrimitiveComponentId`、材质覆盖 vs 默认、Section/LOD）。
- **对象成本分类**（Direct / Shared / Estimated / Unknown，不伪造唯一归属）。

详见 [docs/v1.1.0-alpha](docs/v1.1.0-alpha)（对象归因指南、时序/成本口径、能力矩阵、验收报告）。

---

## 1. 组件

| 组件 | 路径 | 说明 |
|---|---|---|
| UE 插件 | `plugins/TAAgentTools` | 只读工具集：场景渲染、时序采集、基准相机、Profiling、对象归属、运行时上下文 |
| Python 工具链 | `ueperfagent` | MCP HTTP 桥、编排器、Provider、冻结规则引擎、知识库、Agent |
| MCP 客户端模板 | `mcp/mcp_config_template.json` | Unreal MCP + RenderDoc MCP 客户端配置 |
| 配置 | `configs/taagent_config.json` | 默认路径（引擎根、MCP、输出） |
| 脚本 | `install.ps1`、`check_environment.ps1` | 安装 + 环境检查 |

## 2. 前置环境

- **Windows 10/11** + **PowerShell 5.1+**。
- **Python 3.10+**（仅标准库，无第三方包）。
- **Unreal Engine 5.8.1**（唯一实测版本），需可用/启用 MCP 引擎插件：
  `ModelContextProtocol`、`AllToolsets`、`ToolsetRegistry`、`RenderDocPlugin`、`PCG`。
  跨版本兼容**不保证**——`ModelContextProtocol`/`ToolsetRegistry` 属 MCP 生态，其他
  引擎版本可能缺失。
  > **从源码编译插件需要完整引擎构建**：引擎须含 `Engine/Restricted/NotForLicensees`
  >（AutoRTFM/ClangRTFM 工具链）。缺失该受限内容的不完整源码构建无法编译任何 C++ 插件。
- **Visual Studio 2022**（C++ 游戏开发工作负载，用于编译插件）+ **.NET SDK**。
- **RenderDoc**：`RenderDocPlugin` 引擎插件是 **TAAgentTools 的编译期依赖**（编译总是需要）；
  外部 **`renderdoc-mcp`** stdio 服务是**可选**（仅运行时、RenderDoc 取证），由你自行安装。

## 3. 安装

两种安装模式（自动检测，或用 `-Mode` 指定）：

```powershell
# 源码安装（需 C++ 工具链：VS 2022 + Windows SDK + .NET）
cd UEPerfAgent
.\install.ps1 -ProjectPath "G:\MyProjects\MyGame"

# 预编译安装（免编译；BuildId 会与目标引擎校验）
.\install.ps1 -ProjectPath "G:\MyProjects\MyGame" -Mode precompiled
# 引擎自动检测（EngineAssociation > 环境变量 > 注册表 > 常见路径）；可显式指定：
#   .\install.ps1 -ProjectPath "..." -EnginePath "D:\Epic Games\UE_5.8"
```

安装会：复制 `plugins/TAAgentTools` → `<Project>/plugins/TAAgentTools`、复制
`ueperfagent` → `<Project>/ueperfagent`、在 `<Project>.uproject` 启用所需引擎
插件、并写入含引擎路径的 `taagent_config.json`。已有文件**备份**（不删除），
安装失败自动恢复。

然后**用 Unreal 编辑器打开项目**——源码模式会编译插件；预编译模式直接加载
DLL。编辑器在 `http://127.0.0.1:8000/mcp` 启动 MCP HTTP 服务。诊断期间保持编辑器打开。

## 4. MCP 服务配置

**Unreal MCP 由编辑器承载**（`ModelContextProtocol` 插件），无需单独启动进程：

```json
{ "mcpServers": { "unreal-mcp": { "type": "http", "url": "http://127.0.0.1:8000/mcp" } } }
```

**RenderDoc MCP**（`renderdoc-mcp`）是独立的 stdio 可执行程序，由你自行构建/安装
（第三方，见 §8），仅 RenderDoc 取证路径使用（可选）。

```json
{ "mcpServers": { "renderdoc-mcp": { "type": "stdio", "command": "<path>/renderdoc-mcp.exe", "args": [] } } }
```

合并模板见 `mcp/mcp_config_template.json`。

## 5. 环境检查

```powershell
.\check_environment.ps1 -ProjectPath "G:\MyProjects\MyGame"
```

## 6. 使用

### 6.1 一键现场诊断

```powershell
cd G:\MyProjects\MyGame\ueperfagent\stage21_2
python run_taagent_diagnostic.py --task full_diagnosis --mode live `
  --csv-seconds 3 --insights-seconds 6 --target-fps 60 `
  --output-base "G:\MyProjects\MyGame\Saved\UEPerfAgent\runs"
```

### 6.2 自然语言诊断（Agent CLI）

```powershell
cd G:\MyProjects\MyGame\ueperfagent
python run_agent.py --query "为什么 BasePass 比较重？" --mode live
```

### 6.3 历史回放（SHA 校验，不搬旧结论）

```powershell
python run_taagent_diagnostic.py --task full_diagnosis --mode replay `
  --manifest "<run_dir>" --target-fps 120
```

### 6.4 路径配置

`ueperfagent/taagent_config.py` 读取优先级：环境变量 → `taagent_config.json` →
派生默认。环境变量：`TAAGENT_UNREALINSIGHTS_EXE`、`TAAGENT_UE_ENGINE_ROOT`、
`TAAGENT_MCP_BASE_URL`、`TAAGENT_MCP_PORT`、`TAAGENT_MCP_URL_PATH`、
`TAAGENT_OUTPUT_BASE`。

## 7. 示例

见 `examples/`。

## 8. 许可与第三方依赖

UEPerfAgent 按现状提供，用于性能诊断。需你自行安装/核验的第三方依赖：

- **Unreal Engine**（Epic）——引擎 + UnrealInsights.exe。
- **RenderDoc**（编译期插件）+ **renderdoc-mcp**（可选运行时服务）——本仓库不分发。
- 不捆绑任何第三方 Python 包。

## 9. 已知限制

- **对象级 GPU 归因为网格级**：基于引擎既有 `r.ShowMaterialDrawEvents`，工具在
  *网格+材质* 层将 Draw 关联到对象（Direct / Shared / Unknown）。**唯一组件级归因
  （区分共享网格的多个 Actor）未实现**——共享网格如实报告 SHARED/UNKNOWN，不强行
  归属到单个 Actor。
- **GPU 瓶颈不自动验证**（需受控 A/B 实验）。
- **只读边界**：UEPerfAgent 的 *Python 工具链*是只读的（无 Mutation/Rollback/SavePackage），
  **但这不代表 Unreal MCP Server 整体只读**——安装后编辑器 MCP 端点暴露完整工具集注册表
  （含可写的 `editor_toolset.*`）。只读保证仅适用于 Python Agent 自身的调用白名单。
- **引擎检测**：`install.ps1` 自动检测引擎（优先级：目标 `.uproject` EngineAssociation
  > `TAAGENT_UE_ENGINE_ROOT` > 注册表 > 常见路径），并可用 `-EnginePath` 覆盖。**预编译**
  安装要求插件 BuildId 匹配目标引擎 CompatibleChangelist。
