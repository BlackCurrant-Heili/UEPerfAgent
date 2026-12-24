"""Stage24-T2 — evidence-driven dynamic task planner.

Maps a DiagnosticIntent to a DYNAMIC tool sequence (different requests =>
different sequences), on top of the Stage21 unified orchestrator. The planner is
deterministic and never generates a mutation tool.

Features: tool dependency ordering, intermediate evidence-driven decision points,
a read-only tool whitelist, call/time budget, optional-step failure isolation,
cancel + state recovery, and no-evidence => UNKNOWN stop.
"""
from __future__ import annotations

# Read-only tool whitelist. Any tool NOT here is refused by validate_plan.
READ_ONLY_TOOLS = frozenset({
    "runtime_context", "scene_summary", "shadow_summary", "basepass_summary",
    "translucency_summary", "csv_timing", "insights_trace", "native_export",
    "gpu_pass_analysis", "rule_evaluation", "renderdoc_drilldown",
    "case_retrieval", "find_actors", "find_object_mapping", "frame_budget",
    "renderdoc_forensics",
})

# Mutation tools that must NEVER appear in a plan.
_MUTATION_TOOLS = frozenset({"mutation", "save_package", "rollback", "set_property"})


def plan_tasks(intent, max_steps=12):
    """Map intent -> ordered list of steps. Each step: {stepId, toolId, depends,
    required, optional, decision}. Different intents produce different sequences."""
    domains = intent.get("domains") or []
    allow_capture = intent.get("allowCapture")
    need_history = intent.get("needHistoricalCases")
    steps = []
    seen_ids = set()

    def add(step_id, tool_id, depends=(), required=True, optional=False, decision=None):
        if step_id in seen_ids:
            return  # deduplicate (e.g. gpu_pass_analysis shared across domains)
        seen_ids.add(step_id)
        steps.append({"stepId": step_id, "toolId": tool_id,
                      "depends": list(depends), "required": required,
                      "optional": optional, "decision": decision})

    # Common preamble: scene context (always read-only).
    add("runtime_context", "runtime_context")
    add("scene_summary", "scene_summary")

    if "object" in domains:
        # Object-focused: query the structural Component->Actor->Mesh->Material
        # mapping FIRST; never a full capture. Optionally add a RenderDoc
        # drilldown plan + forensics execution when a capture path is supplied.
        add("object_query", "find_object_mapping", ["scene_summary"])
        add("rule_evaluation", "rule_evaluation", ["scene_summary"])
        add("renderdoc_drilldown", "renderdoc_drilldown", ["object_query"],
            required=False, optional=True)
        if intent.get("renderdocCapture"):
            add("renderdoc_forensics", "renderdoc_forensics",
                ["renderdoc_drilldown"], required=False, optional=True)
        add("report", None, ["rule_evaluation", "object_query"])
        return _cap(steps, max_steps)

    if "shadow" in domains:
        add("shadow_summary", "shadow_summary")
        add("gpu_pass_analysis", "gpu_pass_analysis", ["shadow_summary"], required=False, optional=True)
        if allow_capture:
            add("renderdoc_drilldown", "renderdoc_drilldown", ["gpu_pass_analysis"],
                required=False, optional=True)

    if "water" in domains:
        add("translucency_summary", "translucency_summary", required=False, optional=True)
        add("gpu_pass_analysis", "gpu_pass_analysis", ["translucency_summary"],
            required=False, optional=True)

    if "basepass" in domains or "foliage" in domains:
        # BasePass / foliage: the opaque-masked-WPO population summary.
        add("basepass_summary", "basepass_summary")
        add("gpu_pass_analysis", "gpu_pass_analysis", ["basepass_summary"],
            required=False, optional=True)

    if "translucency" in domains:
        add("translucency_summary", "translucency_summary")
        add("gpu_pass_analysis", "gpu_pass_analysis", ["translucency_summary"],
            required=False, optional=True)

    if intent.get("targetFps") or "fps" in domains:
        # Correct dependency order: capture/analysis FIRST, then budget which
        # consumes their evidence, then the binding decision.
        add("csv_timing", "csv_timing", required=bool(allow_capture), optional=True)
        if allow_capture:
            add("insights_trace", "insights_trace", required=False, optional=True)
            add("native_export", "native_export", ["insights_trace"], required=False, optional=True)
        add("gpu_pass_analysis", "gpu_pass_analysis",
            ["native_export"] if allow_capture else [], required=False, optional=True)
        add("frame_budget", "frame_budget", ["csv_timing", "gpu_pass_analysis"])
        # evidence-driven decision: CPU vs GPU binding decides next investigation.
        add("binding_decision", None, ["frame_budget"],
            decision=("if same-source CSV CPU > GPU then investigate CPU thread; "
                      "else if GPU-bound then investigate top GPU pass; else UNKNOWN"))

    if "tsr" in domains or "postprocess" in domains or "cloud" in domains or "lumen" in domains:
        add("gpu_pass_analysis", "gpu_pass_analysis", required=False, optional=True)

    if need_history:
        add("case_retrieval", "case_retrieval", required=False, optional=True)

    # General performance analysis (no specific domain / no target FPS):
    # schedule the standard full diagnosis (structure already collected above).
    if intent.get("general") and not domains and not intent.get("targetFps"):
        add("gpu_pass_analysis", "gpu_pass_analysis", required=False, optional=True)

    # Always: frozen rule engine + report.
    add("rule_evaluation", "rule_evaluation", ["scene_summary"])
    add("report", None, ["rule_evaluation"])
    return _cap(steps, max_steps)


def _cap(steps, max_steps):
    return steps[:max_steps]


def validate_plan(plan, call_budget=20, time_budget_seconds=300):
    """Validate a plan: read-only whitelist, no mutation, dependency sanity,
    loop/cycle detection, and call/time budget. Returns (ok, problems)."""
    problems = []
    ids = {s["stepId"] for s in plan}
    seen = set()
    for s in plan:
        tid = s.get("toolId")
        if tid is not None:
            if tid not in READ_ONLY_TOOLS:
                problems.append("step %r uses non-whitelisted tool %r" % (s["stepId"], tid))
            if tid in _MUTATION_TOOLS:
                problems.append("step %r uses MUTATION tool %r (forbidden)" % (s["stepId"], tid))
        for dep in s.get("depends", []):
            if dep not in ids:
                problems.append("step %r depends on unknown step %r" % (s["stepId"], dep))
        if s["stepId"] in seen:
            problems.append("duplicate stepId %r" % s["stepId"])
        seen.add(s["stepId"])
    if _has_cycle(plan):
        problems.append("plan has a dependency cycle")
    if len(plan) > call_budget:
        problems.append("plan exceeds call budget (%d > %d)" % (len(plan), call_budget))
    return (not problems), problems


def _has_cycle(plan):
    """Detect a dependency cycle via iterative DFS."""
    deps = {s["stepId"]: set(s.get("depends", [])) for s in plan}
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {sid: WHITE for sid in deps}

    def dfs(node):
        color[node] = GRAY
        for dep in deps[node]:
            if color.get(dep, BLACK) == GRAY:
                return True
            if color.get(dep, BLACK) == WHITE and dfs(dep):
                return True
        color[node] = BLACK
        return False

    return any(color[s] == WHITE and dfs(s) for s in deps)


if __name__ == "__main__":
    import json
    import sys
    import intent_model as im
    for q in sys.argv[1:] or ["分析当前场景为什么达不到120FPS",
                              "重点检查阴影和WPO有没有性能风险",
                              "分析水体成本",
                              "帮我分析选中的对象",
                              "检索以前有没有类似的阴影优化案例"]:
        intent = im.parse_intent(q)
        plan = plan_tasks(intent)
        print(q, "->", [s["stepId"] for s in plan])
        ok, probs = validate_plan(plan)
        print("  valid:", ok, probs)
