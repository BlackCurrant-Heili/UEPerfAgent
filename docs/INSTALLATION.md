# Installation Guide (v1.2.0-alpha)

UEPerfAgent 安装指南。目标：让普通用户无需了解引擎内部细节即可安装使用。

## 前置要求

| 项 | 要求 |
|---|---|
| UE 引擎 | **仅验证 UE 5.8.1**（官方安装版或源码构建） |
| 引擎 MCP 插件 | `ModelContextProtocol` / `ToolsetRegistry` / `AllToolsets` / `RenderDocPlugin` / `PCG`（UE 5.8.1 官方引擎已内置） |
| Python | 3.10+（仅标准库） |
| 可选 | renderdoc-mcp（启用 Draw 级 GPU 时序与取证；缺失时 Pass 级诊断仍可用） |

> 编译插件需要 VS 2022 + Windows SDK；使用预编译包则**不需要**。

## 安装方式

`install.ps1` 支持 `-Mode source|precompiled|auto`（默认 auto 自动检测）。

### 方式 A：源码安装（Git Clone + install.ps1）

```powershell
git clone https://github.com/BlackCurrant-Heili/UEPerfAgent.git
cd UEPerfAgent
.\install.ps1 -ProjectPath "G:\MyProjects\MyGame" -Mode source
```

需 C++ 工具链（VS 2022 + Windows SDK + .NET）。引擎自动检测
（EngineAssociation > 环境变量 > 注册表 > 常见路径），也可 `-EnginePath` 指定。

### 方式 B：预编译包（GitHub Release ZIP）

1. 下载 `UEPerfAgent-v1.2.0-alpha-UE5.8.1-Win64.zip`。
2. 解压。
3. 运行 `install.ps1 -ProjectPath "G:\MyProjects\MyGame" -Mode precompiled`。
4. 打开编辑器（预编译 DLL 直接加载，无需编译；插件 BuildId 会与引擎校验，
   不匹配则拒绝安装）。

## 安装行为（安全）

- 已存在的 `plugins/TAAgentTools` 与 `ueperfagent` 目录**备份**（重命名 `.bak.<时间戳>`）而非删除。
- 安装失败自动回滚，恢复修改前状态。
- 不修改关卡、不修改资产、不触发 SavePackage。

## 环境检查

```powershell
.\check_environment.ps1 -ProjectPath "G:\MyProjects\MyGame"
```

检查：Python、UnrealInsights、引擎版本（5.8.1）、插件、MCP 端口、dotnet、VS、可选 renderdoc-mcp。

## 卸载

```powershell
.\uninstall.ps1 -ProjectPath "G:\MyProjects\MyGame"
```

安全卸载：备份而非删除，保留用户配置与历史诊断证据。

## 已知边界

- 唯一组件级对象归因未实现（共享网格报告 SHARED/UNKNOWN）。
- RenderDoc Replay Timing ≠ 原始 Insights Timing。
- 公开版只读，无 Mutation/Rollback。
