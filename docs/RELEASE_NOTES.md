# UEPerfAgent Release Notes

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
