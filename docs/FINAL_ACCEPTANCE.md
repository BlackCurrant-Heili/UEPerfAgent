# UEPerfAgent 独立发布 — 最终部署验收报告

> **v1.1.0-alpha（2026-12-24）**：本报告为 v1.0.0-alpha 部署验收历史记录。v1.1.0-alpha 的新增能力（Draw 级 GPU 时序、网格级对象归因、C++ SchemaVersion=2、对象成本分类）验收详见 [docs/v1.1.0-alpha/final_acceptance.md](v1.1.0-alpha/final_acceptance.md) 与 [docs/v1.1.0-alpha/capability_matrix.md](v1.1.0-alpha/capability_matrix.md)。


**日期：2026-12-20**
**结论：空白项目现场验收 8/8 通过（live，非 0828 历史证据）；源码编译受引擎环境阻塞，如实标注。**

---

## 一、任务一：MCP 连接问题（已解决）

| 项 | 结论 |
|---|---|
| 根因 | `ModelContextProtocolSettings.bAutoStartServer` 默认 `false`。Srpg 的 `Saved/Config/WindowsEditor/EditorPerProjectUserSettings.ini` 有 `bAutoStartServer=True`（per-project 用户设置），空白项目没有 → MCP HTTP 服务不自动启动 |
| 修复 | 安装脚本 `install.ps1` 现写入 `Config/DefaultEditorPerProjectUserSettings.ini`：`ServerPortNumber=8000` + `bAutoStartServer=True` |
| 验证 | 空白项目编辑器重启后 `:8000` 开放，`GetRuntimeCaptureContext` 返回 `projectName=<TEST_PROJECT>`、`projectPath=...<TEST_PROJECT>.uproject`（**非 Srpg**） |

## 二、任务二：源码编译阻塞（如实标注）

| 项 | 结论 |
|---|---|
| 现象 | 空白项目首次打开时编译 `TAAgentTools` 失败：`DirectoryNotFoundException` → `BuildException: ClangRTFM x64 must be installed` |
| 根因 | 引擎 `<UE_ENGINE_ROOT>` **缺失 `Engine\Restricted\NotForLicensees\Binaries\Win64\AutoRTFM`**（整个 `Restricted` 目录不存在）；UBT `FindToolChainInstallations` 无条件枚举该目录（AutoRTFM/ClangRTFM 编译器），目录缺失即抛异常 |
| 判定 | **引擎文件缺失**（受限内容被裁剪），非 UEPerfAgent 配置不一致、非新项目特有构建条件 |
| 历史对照 | Stage19.3 曾在同引擎成功编译（UBT 命令见 memory），说明当时 `Restricted` 内容存在；当前引擎为不完整源码构建 |
| 处置 | 遵守「不下载受限内容、不修改引擎核心、不绕过编译验证」——**编译验收保持 BLOCKED**，运行时验收改用兼容预编译 DLL（`UnrealEditor-TAAgentTools.dll`，BuildId 与当前引擎一致） |

## 三、任务三：空白项目现场验收（8/8 通过）

空白项目 `<TEST_PROJECT>`（空关卡 `/Temp/Untitled_1`，现场放置立方体+方向光）。**全部使用新项目现场数据，未用 0828 历史证据。**

| # | 验收项 | 结果 |
|---|---|---|
| 1 | MCP 工具发现与调用 | ✅ `list_toolsets` 返回全部 8 个 TAAgentTools 工具集；`GetRuntimeCaptureContext`/`get_current_level` 正常 |
| 2 | Runtime Context 读取 | ✅ 返回 D3D12、PC D3D SM5、projectPath=<TEST_PROJECT> |
| 3 | 场景结构诊断 | ✅ 报告：2 阴影投射体、66 mesh 组件、2 visible |
| 4 | CSV Profiling | ✅ `csv_timing.json`（3s 采集） |
| 5 | Unreal Insights GPU Trace 采集+导出 | ✅ `insights_trace.json` + `export/` + `native_export_manifest.json`（6s trace） |
| 6 | GPU Pass 成本分析 | ✅ `gpu_pass_analysis.json`：PostProcessing 1.883ms > TSR 1.380 > BasePass 0.374 > Lighting 0.345 > ShadowDepths 0.284 |
| 7 | 自然语言诊断 | ✅ `run_agent.py` 状态 COMPLETED（runtime→scene→gpu_pass→rule→report） |
| 8 | 案例检索 + 报告生成 | ✅ `retrieve_cases` 正常；`diagnostic_report.md` 生成（规则引擎 + 帧预算 + 建议全输出） |

现场诊断 run：`Saved/UEPerfAgent/runs/run_20261220_110424_d9cb9fc0`（exit 0，9 步全 COMPLETED）。

## 四、任务四：发布准备

- `install.ps1` 现含 MCP 自动启动配置（`bAutoStartServer=True`）。
- `check_environment.ps1` 7 项检查（Python/UnrealInsights/插件/入口/MCP/dotnet/VS）。
- `requirements.txt`（纯标准库）、`README.md`/`README_CN.md`、`docs/RELEASE_NOTES.md`（版本兼容 + 已知限制 + 第三方许可）。
- 已知限制补充：**源码编译需完整引擎（含 `Restricted/NotForLicensees`）；当前验证引擎为不完整构建，编译阻塞，运行时经兼容 DLL 验收。**

## 五、安全边界

- 未执行真实 Mutation / Rollback / SavePackage。
- 未修改 Srpg 冻结工程、未覆盖历史证据。
- 未 push GitHub（等待仓库名 + 上传授权）。

---

**最终结论：UEPerfAgent 只读发布包可安装、可复现、可现场验收（8/8）；源码编译受当前引擎缺失受限内容阻塞，已如实标注。提交发布验收，等待 GitHub 仓库名与上传授权。**
