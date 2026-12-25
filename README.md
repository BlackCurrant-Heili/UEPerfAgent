# UEPerfAgent — Read-Only Unreal Performance Diagnosis

[English](README.md) · [中文](README_CN.md)

UEPerfAgent is a **read-only** Unreal Engine performance-diagnosis toolchain + a
deterministic analysis agent. It collects scene structure, CSV/Insights timing,
and GPU pass cost, runs a frozen rule engine and a rule-based knowledge base,
and produces quantitative diagnosis + optimization suggestions. It is **not a
trained ML model** — the rule engine is deterministic three-valued logic and
the knowledge base is an evidence-driven rule table.

> **Read-only only.** This release does NOT include the mutation / rollback /
> write paths. It never modifies your level, saves packages, or changes frozen
> policy.

### What's new in v1.1.0-alpha

- **Draw-level GPU Duration** via renderdoc-mcp GPU counters (real per-draw replay timing).
- **RenderDoc auto forensics** (`renderdoc_mcp_client` + `renderdoc_forensics_executor`).
- **Mesh/material-level draw attribution** via the engine's existing `r.ShowMaterialDrawEvents` (no engine-core change).
- **C++ object identity SchemaVersion=2** (`PrimitiveComponentId`, material override vs default, Section/LOD).
- **Object cost classification** (Direct / Shared / Estimated / Unknown; never fabricates a unique attribution).

See [docs/v1.1.0-alpha](docs/v1.1.0-alpha) for the object-attribution guide, timing/cost scopes, capability matrix, and acceptance report.

---

## 1. What's inside

| Component | Path | Role |
|---|---|---|
| UE plugin | `plugins/TAAgentTools` | Read-only toolsets: scene render, timing capture, benchmark camera, profiling, object attribution, runtime context |
| Python toolchain | `ueperfagent` | MCP HTTP bridge, orchestrator, providers, frozen rule engine, knowledge base, agent |
| MCP client template | `mcp/mcp_config_template.json` | Client config for the Unreal MCP + RenderDoc MCP servers |
| Config | `configs/taagent_config.json` | Default paths (engine root, MCP, output) |
| Scripts | `install.ps1`, `check_environment.ps1` | Install + environment check |

## 2. Prerequisites

- **Windows 10/11** + **PowerShell 5.1+**.
- **Python 3.10+** (stdlib-only; no third-party packages).
- **Unreal Engine 5.8.1** (the only version validated). Requires the MCP engine
  plugins: `ModelContextProtocol`, `AllToolsets`, `ToolsetRegistry`,
  `RenderDocPlugin`, `PCG`. Cross-version compatibility is NOT guaranteed —
  `ModelContextProtocol`/`ToolsetRegistry` belong to the MCP ecosystem and may
  be absent from other engine versions.
  > **A complete engine source build is required** to compile the plugin from
  > source: the engine must contain `Engine/Restricted/NotForLicensees`
  > (AutoRTFM/ClangRTFM toolchain). A partial source build that is missing this
  > restricted content cannot compile any C++ plugin.
- **Visual Studio 2022** with the **C++ game development** workload (to compile
  the plugin). **.NET SDK** (`dotnet`) for UnrealBuildTool.
- **RenderDoc**: the `RenderDocPlugin` engine plugin is a **compile-time
  dependency** of `TAAgentTools` (it is always required to build). The external
  **`renderdoc-mcp`** stdio server is **optional** (runtime-only, for RenderDoc
  forensics) and is a separate tool you install yourself.

## 3. Install

Two install modes (auto-detected, or choose with `-Mode`):

```powershell
# Source install (needs C++ toolchain: VS 2022 + Windows SDK + .NET)
cd UEPerfAgent
.\install.ps1 -ProjectPath "G:\MyProjects\MyGame"

# Precompiled install (no compile; BuildId is checked against the engine)
.\install.ps1 -ProjectPath "G:\MyProjects\MyGame" -Mode precompiled
# Engine is auto-detected (EngineAssociation > env > registry > common paths);
# override with:  .\install.ps1 -ProjectPath "..." -EnginePath "D:\Epic Games\UE_5.8"
```

The install copies `plugins/TAAgentTools` → `<Project>/plugins/TAAgentTools` and
`ueperfagent` → `<Project>/ueperfagent`, enables the required engine plugins,
and writes a project-local `taagent_config.json`. Existing files are **backed up**
(never deleted); a failed install restores them.

Then **open the project in the Unreal Editor** — source mode compiles the plugin;
precompiled mode loads the DLL directly. The editor hosts the MCP HTTP server on
`http://127.0.0.1:8000/mcp`. Keep the editor open while you run diagnoses.

## 4. MCP server configuration

The **Unreal MCP server is hosted by the editor** (the `ModelContextProtocol`
plugin); there is no separate process to start. Point your MCP client at it:

```json
{ "mcpServers": { "unreal-mcp": { "type": "http", "url": "http://127.0.0.1:8000/mcp" } } }
```

The **RenderDoc MCP server** (`renderdoc-mcp`) is a separate stdio executable
that you build/install yourself (third-party; see §8 License). It is optional
and only used by the RenderDoc forensics path.

```json
{ "mcpServers": { "renderdoc-mcp": { "type": "stdio", "command": "<path>/renderdoc-mcp.exe", "args": [] } } }
```

A combined template is at `mcp/mcp_config_template.json`.

## 5. Check the environment

```powershell
.\check_environment.ps1 -ProjectPath "G:\MyProjects\MyGame"
```

## 6. Usage

### 6.1 One-command live diagnosis

```powershell
cd G:\MyProjects\MyGame\ueperfagent\stage21_2
python run_taagent_diagnostic.py --task full_diagnosis --mode live `
  --csv-seconds 3 --insights-seconds 6 --target-fps 60 `
  --output-base "G:\MyProjects\MyGame\Saved\UEPerfAgent\runs"
```

One command runs: scene-structure capture → CSV profiling → Insights trace →
native export → GPU pass analysis → frozen rule engine → frame-budget
diagnosis → recommendations → unified report.

### 6.2 Natural-language diagnosis (agent CLI)

```powershell
cd G:\MyProjects\MyGame\ueperfagent
python run_agent.py --query "为什么 BasePass 比较重？" --mode live
```

### 6.3 Historical replay (SHA-verified, no stale conclusions)

```powershell
python run_taagent_diagnostic.py --task full_diagnosis --mode replay `
  --manifest "<run_dir>" --target-fps 120
```

### 6.4 Path configuration

`ueperfagent/taagent_config.py` reads, in priority order: environment
variables → `taagent_config.json` → derived defaults. Environment variables:
`TAAGENT_UNREALINSIGHTS_EXE`, `TAAGENT_UE_ENGINE_ROOT`, `TAAGENT_MCP_BASE_URL`,
`TAAGENT_MCP_PORT`, `TAAGENT_MCP_URL_PATH`, `TAAGENT_OUTPUT_BASE`.

## 7. Examples

See `examples/` for ready-to-run PowerShell / Python snippets.

## 8. License & third-party dependencies

UEPerfAgent is provided as-is for performance diagnosis. Third-party dependencies
you must install/verify yourself:

- **Unreal Engine** (Epic) — engine + UnrealInsights.exe.
- **RenderDoc** (compile-time plugin) + **renderdoc-mcp** (optional runtime
  server) — not distributed here.
- No third-party Python packages are bundled.

## 9. Known limitations

- **Object-level GPU attribution is mesh-level**: via the engine's existing
  `r.ShowMaterialDrawEvents`, the toolset maps draws to objects at the *mesh +
  material* level (Direct / Shared / Unknown). **Unique per-component attribution
  (distinguishing actors that share a mesh) is NOT implemented** — shared meshes
  are reported SHARED/UNKNOWN, never forced to a single actor.
- **Measured GPU bottleneck is not auto-verified** without a controlled A/B
  experiment.
- **Read-only boundary**: the UEPerfAgent *Python toolchain* is read-only (no
  mutation/rollback/SavePackage). **This does NOT mean the Unreal MCP server is
  read-only** — once installed, the editor's MCP endpoint exposes the full
  toolset registry (including writable `editor_toolset.*` tools). The read-only
  guarantee applies to the Python agent's own call whitelist, not to the MCP
  server's entire toolset surface.
- **Engine detection**: `install.ps1` auto-detects the engine (priority:
  target `.uproject` EngineAssociation > `TAAGENT_UE_ENGINE_ROOT` > registry >
  common paths) and allows `-EnginePath` to override. A **precompiled** install
  is gated on the plugin BuildId matching the target engine's
  CompatibleChangelist.

See `Saved/UEPerfAgent`-style acceptance docs in the source repo for the full
acceptance matrix.
