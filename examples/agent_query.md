# Example — natural-language diagnosis (agent CLI)

The read-only agent CLI (`run_agent.py`) turns a natural-language request into a
deterministic evidence-driven plan and executes it with real tool calls.

```powershell
cd G:\MyProjects\MyGame\ueperfagent
python run_agent.py --query "分析一下当前场景的阴影性能" --mode live
```

Typical supported queries:

| Query (CN) | Meaning |
|---|---|
| `分析当前场景性能` | full scene performance diagnosis |
| `为什么 BasePass 比较重` | BasePass / Opaque / Masked / WPO drill-down |
| `分析一下阴影` | Shadow / VSM diagnosis |
| `当前后处理有什么性能风险` | PostProcess diagnosis |
| `透明相关渲染为什么复杂` | Translucency diagnosis |

The agent produces a diagnostic report (`agent_diagnostic_report`) with
compliance status, CPU/GPU binding, GPU pass ranking, rule-engine summary and
case-library references — all derived from real collected evidence, never
fabricated object attribution or quantified benefit.

> Requires the Unreal editor to be running (MCP on `:8000`) and the UEPerfAgent
> plugin installed.
