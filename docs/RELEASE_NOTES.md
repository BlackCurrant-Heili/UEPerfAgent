# UEPerfAgent Release Notes

## v1.2.1-alpha — Deployment Reliability Patch

部署脚本与文档缺陷修复（无新功能）：

1. **安装异常处理与回滚**：安装失败时先执行受控恢复（区分本次新建文件与用户已有文件、恢复失败明确报告），再输出错误；不再因 `Write-Error` 提前终止回滚。
2. **区分源码/预编译安装模式**：`install.ps1` / `check_environment.ps1` 增加 `-Mode source|precompiled|auto`；预编译模式不检查 VS/dotnet。
3. **引擎自动检测优先匹配 EngineAssociation**：检测优先级 = 目标 .uproject 的 EngineAssociation > 环境变量 > 注册表 > 常见路径。
4. **预编译 BuildId 严格匹配门禁**：预编译插件的 `UnrealEditor.modules` BuildId 必须匹配目标引擎 CompatibleChangelist，否则拒绝安装。
5. **统一配置来源**：`check_environment.ps1` 读取项目 `taagent_config.json`（MCP 端口/URL/引擎/Insights/renderdoc），移除端口 8000 硬编码，并做真实 MCP 工具调用核实目标项目。

## v1.2.0-alpha — Easy Installation & Deployment

主要变更（降低安装与使用门槛，无新诊断功能）：

1. **官方引擎适配**：仅支持 UE 5.8.1（官方安装版已通过真实验证，Changelist 56057345 / CompatibleChangelist 55116800）。
2. **预编译插件包**：`UEPerfAgent-v1.2.0-alpha-UE5.8.1-Win64.zip`（BuildId 55116800），普通用户免编译插件（免 VS 全链路未独立验证）。
3. **安装流程优化**：`install.ps1`（引擎自动检测、备份不删除、失败回滚）、`uninstall.ps1`、`check_environment.ps1`（引擎版本 + renderdoc 检测）。
4. **Category 元数据修复**：1037 处 `UPROPERTY` 补齐 `Category`，解决 BuildPlugin 的 UHT Engine-module 检查。

**明确说明**：

- 官方 UE 5.8.1 已通过真实验证；后续 UE 版本尚未验证，不保证直接兼容。
- 预编译插件已验证 BuildId 55116800；**完全无 VS 环境尚未独立验证**。
- 官方安装版不需要完整引擎源码或 Restricted/NotForLicensees 内容。
- 源码安装需要 C++ 工具链（VS 2022）。
- 唯一组件级对象归因仍未实现（共享 Mesh 报告 SHARED/UNKNOWN）。
- 公开版仅提供只读性能诊断能力。

## v1.1.0-alpha — Draw-Level GPU Profiling & Mesh-Level Attribution

主要新增：

1. **Draw Call 级 GPU Duration**：通过 renderdoc-mcp `GPU Duration` 计数器获取逐 Draw 真实回放耗时（非 CPU 时间）。
2. **RenderDoc MCP 自动深入取证**：`renderdoc_mcp_client.py`（stdio JSON-RPC 客户端）+ `renderdoc_forensics_executor.py`（open→markers→draws→counters→pipeline 取证链）。
3. **网格/材质级绘制关联**：基于引擎既有 `r.ShowMaterialDrawEvents`（无需修改引擎核心）的 `MaterialRenderProxyName + ResourceName` 标记，建立 Draw→对象关联。
4. **C++ 对象身份 SchemaVersion=2**：新增 `PrimitiveComponentId`、`ActorLabel`、`ComponentPath`、材质覆盖 vs 默认区分、Section/LOD、实例区间。
5. **对象成本分类**：`object_cost_analysis.py` 区分 Direct / Shared / Estimated / Indirect / Unknown，禁止把 Pass 总耗时赋给单对象、禁止共享 Draw 重复累计。
6. **自然语言对象诊断集成**：`run_agent.py` 支持「分析选中的 Actor」等对象域查询。
7. **修复**：动态调查执行链（CPU 重复采集 / GPU 旧证据）、Evidence Manifest 回放（派生产物未登记）。

**明确边界**：

- 不需要修改 UE 引擎核心（本轮补丁已回退）。
- **唯一组件级精确归因仍未实现**（`ResourceName` 无 setter、无既有标记携带 PrimitiveComponentId；需引擎补丁）。
- 共享 Mesh 不得强行归属到具体 Actor（分类 SHARED_MESH / UNKNOWN）。
- Nanite、Lumen、VSM 的完整对象级成本仍不可用。
- RenderDoc Replay Timing ≠ 原始 Insights Timing，禁止混加。
- 当前没有证据证明具体量化优化收益。
- 公开版本不提供生产 Mutation / Rollback。

## 版本兼容性

| 组件 | 要求 | 说明 |
|---|---|---|
| UE 引擎 | 5.x（开发/验证于 5.8.1） | 需含 `ModelContextProtocol` + `ToolsetRegistry` + `AllToolsets` + `RenderDocPlugin` + `PCG` 引擎插件 |
| Python | 3.10+（验证于 3.14） | 仅标准库，无第三方包 |
| Windows | 10/11 | PowerShell 5.1+ |
| 编译工具链 | VS 2022（C++ 游戏开发）+ .NET SDK | 编译 TAAgentTools 插件 |

> 注意：`ModelContextProtocol` / `ToolsetRegistry` / `AllToolsets` 属于 MCP 生态，
> 部分 UE 引擎版本可能未内置。若目标引擎缺这些插件，需先自行准备兼容的 MCP 服务，
> 或改用相同 MCP 生态的引擎版本。

## 已知限制

1. **对象级 GPU 归因 UNKNOWN**：工具产出结构级（Pass/类级）候选，不是已验证的逐对象
   GPU 归因；不伪造对象结论。
2. **GPU 瓶颈不自动验证**：需受控 A/B 实验；`verifiedBottleneck` 恒为空。
3. **量化收益不伪造**：诊断给出成本排名与假设，不杜撰收益数值。
4. **仅只读**：无 Mutation / Rollback / SavePackage；冻结规则引擎与 Policy 不因诊断放宽。
5. **UnrealInsights 路径**：需经 `TAAGENT_UNREALINSIGHTS_EXE` 或 `--exe` 指定；未指定时
   无默认引擎路径（不猜测安装位置）。

## 第三方依赖与分发许可

| 依赖 | 类型 | 分发 |
|---|---|---|
| Unreal Engine（Epic） | 引擎 + UnrealInsights.exe | 不随包分发（用户按 Epic 许可自备） |
| RenderDoc + renderdoc-mcp | 取证工具（可选） | 不随包分发（用户自行安装；renderdoc-mcp 为独立项目，许可由其仓库决定） |
| Python 标准库 | 运行时 | 系统自带，无捆绑 |

本仓库**不分发**：游戏资产、第三方专有源码、大型历史捕获文件、真实 Mutation 实验驱动、
授权密钥、敏感会话数据、无关构建产物。不确定的第三方依赖由用户自行安装并核验许可。
