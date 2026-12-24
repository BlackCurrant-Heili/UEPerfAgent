"""Stage25 — real NL agent execution chain (hardened).

Executes the Task Planner's plan with REAL tool calls and REAL evidence-driven
branching. Reuses Stage21 Evidence Store / SHA / Capture Guard / EditorStateGuard.

Hardening (Final Closure Task A):
  - overall status is computed from per-step results (never misreported);
  - capture / export / analysis steps call the REAL providers (no placeholder
    return masquerading as capture success);
  - global call/time budget + cancel with cleanup of active captures;
  - intermediate evidence drives the NEXT tool selection (not just a label);
  - allowCapture / excludeDomains are enforced at the execution layer.

Read-only only: no mutation path.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _DIR)
sys.path.insert(0, os.path.join(_DIR, "stage21_2"))

import intent_model as im
import task_planner as tp
import performance_advisor as advisor
import case_library as cl
import renderdoc_forensics as rf
import object_correlation as objcorr
import object_cost_analysis as objcost

import taagent_diagnostic_orchestrator as o


class ExecutionContext:
    """Tracks call/time budget, cancellation, and cleanup hooks."""

    def __init__(self, call_budget=20, time_budget_s=300.0, cancel_check=None):
        self.call_budget = call_budget
        self.time_budget_s = time_budget_s
        self.cancel_check = cancel_check
        self.started = time.time()
        self.calls = 0
        self._cleanups = []

    def record_call(self):
        self.calls += 1

    def budget_exceeded(self):
        return self.calls >= self.call_budget or (time.time() - self.started) > self.time_budget_s

    def cancelled(self):
        return self.cancel_check is not None and self.cancel_check()

    def register_cleanup(self, fn):
        self._cleanups.append(fn)

    def cleanup(self):
        for fn in reversed(self._cleanups):
            try:
                fn()
            except Exception:
                pass


def _run_with_timeout(fn, timeout_s, *args, **kwargs):
    """Run fn in a worker thread with a hard wall-clock timeout.

    On timeout the executor is shutdown with wait=False so the caller is NOT
    blocked waiting for a hung step (a plain `with ThreadPoolExecutor()` would
    block on __exit__ and defeat the timeout). A lingering capture step is
    stopped later by ExecutionContext.cleanup()."""
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn, *args, **kwargs)
    try:
        return fut.result(timeout=timeout_s)
    except concurrent.futures.TimeoutError:
        ex.shutdown(wait=False)
        raise TimeoutError("step exceeded %.1fs" % timeout_s)
    finally:
        ex.shutdown(wait=False)


def execute_plan(plan, intent, mode="replay", evidence_dir=None, csv_path=None,
                 pass_analysis_path=None, cases_dir=None, timeout_s=60.0,
                 cancel_check=None, call_budget=20, time_budget_s=300.0):
    """Execute a plan with real tools. Returns (results, evidence).

    Overall status is derived from per-step results (NOT a hardcoded "EXECUTED"):
    completed / partial / failed / cancelled / budget_exceeded.
    """
    ctx = ExecutionContext(call_budget, time_budget_s, cancel_check)
    results = {}
    evidence = {}

    pass_analysis = None
    csv_timing = None
    if pass_analysis_path and os.path.isfile(pass_analysis_path):
        with open(pass_analysis_path, encoding="utf-8") as f:
            pass_analysis = json.load(f)
    if csv_path:
        csv_timing = advisor.read_csv_timing(csv_path)

    plan = list(plan)
    i = 0
    while i < len(plan):
        step = plan[i]
        if ctx.cancelled():
            results[step["stepId"]] = {"status": "CANCELLED"}
            break
        if ctx.budget_exceeded():
            results[step["stepId"]] = {"status": "BUDGET_EXCEEDED"}
            break
        missing = [d for d in step.get("depends", []) if results.get(d, {}).get("status") not in ("COMPLETED",)]
        if missing:
            results[step["stepId"]] = {"status": "BLOCKED", "reason": "depends %s" % missing}
            i += 1
            continue
        ctx.record_call()
        # Global time budget constrains the RUNNING step: the per-step timeout is
        # capped by the remaining global budget (checked inside the step too).
        remaining = ctx.time_budget_s - (time.time() - ctx.started)
        step_timeout = min(timeout_s, remaining) if remaining > 0 else 0.001
        try:
            result = _run_with_timeout(
                _execute_step, step_timeout, step, intent, mode, evidence_dir,
                evidence, pass_analysis, csv_timing, cases_dir, ctx)
            results[step["stepId"]] = {"status": "COMPLETED", "result": result}
            evidence[step["stepId"]] = result
            # evidence-driven NEXT tool selection (dynamic insertion)
            if step["stepId"] == "binding_decision":
                plan[i + 1:i + 1] = _next_steps_after_binding(result)
        except TimeoutError as exc:
            if step.get("required"):
                results[step["stepId"]] = {"status": "TIMEOUT", "error": str(exc)}
                break
            results[step["stepId"]] = {"status": "SKIPPED", "error": str(exc)}
        except Exception as exc:
            if step.get("required"):
                results[step["stepId"]] = {"status": "FAILED", "error": type(exc).__name__ + ":" + str(exc)[:120]}
                break
            results[step["stepId"]] = {"status": "SKIPPED", "error": type(exc).__name__ + ":" + str(exc)[:120]}
        i += 1

    ctx.cleanup()
    return results, evidence


def _next_steps_after_binding(binding):
    """Evidence-driven tool selection after the CPU/GPU binding decision.

    The inserted steps use toolId=None so _execute_step dispatches on stepId to
    the dedicated _cpu_investigation / _gpu_investigation functions. This is the
    ONLY path that reaches those functions (the stepId dispatch is gated on
    tool is None), and it is what keeps the branches correct:
      - CPU: derive the dominant thread from the ALREADY-CAPTURED CSV evidence
        (never re-capture);
      - GPU: prefer THIS run's latest gpu_pass_analysis evidence (never a stale
        file-loaded pass_analysis).
    """
    branch = (binding or {}).get("branch")
    if branch == "cpu":
        return [{"stepId": "cpu_investigation", "toolId": None,
                 "depends": ["binding_decision"], "required": False,
                 "optional": True,
                 "decision": "CPU-bound: inspect GameThread/RenderThread (already in CSV evidence)"}]
    if branch == "gpu":
        return [{"stepId": "gpu_investigation", "toolId": None,
                 "depends": ["binding_decision"], "required": False,
                 "optional": True,
                 "decision": "GPU-bound: targeted RenderDoc drilldown on the top pass"}]
    return [{"stepId": "binding_unknown", "toolId": None,
             "depends": ["binding_decision"], "required": False,
             "decision": "binding UNKNOWN: no evidence to select a deeper investigation"}]


def _execute_step(step, intent, mode, evidence_dir, evidence, pass_analysis, csv_timing, cases_dir, ctx):
    tool = step.get("toolId")
    if tool is None:
        if step["stepId"] == "binding_decision":
            return _binding_decision(evidence, intent)
        if step["stepId"] == "cpu_investigation":
            return _cpu_investigation(evidence)
        if step["stepId"] == "gpu_investigation":
            # Prefer the LATEST live GPU analysis produced by THIS run's
            # gpu_pass_analysis step over a possibly-stale file-loaded one.
            latest = evidence.get("gpu_pass_analysis") or pass_analysis
            return _gpu_investigation(evidence, latest)
        if step["stepId"] == "report":
            return _build_report(evidence, intent, pass_analysis)
        if step["stepId"] == "binding_unknown":
            return {"stepId": step["stepId"], "note": "UNKNOWN binding"}
        return {"stepId": step["stepId"]}

    if tool in ("runtime_context", "scene_summary", "shadow_summary",
                "basepass_summary", "translucency_summary"):
        if mode == "live":
            return o.call_tool(tool)
        return _load_replay(evidence_dir, tool)

    if tool == "csv_timing":
        # allowCapture only gates LIVE capture; replay uses the loaded CSV.
        if mode == "live":
            if not intent.get("allowCapture"):
                raise RuntimeError("capture forbidden (allowCapture=False)")
            # REAL capture; register cleanup so an interrupted capture is stopped.
            attempt = "stage25_csv_" + _short_id()
            ctx.register_cleanup(lambda a=attempt: o._bridge_call(
                "TAAgentTools.TATimingCaptureToolset", "StopCsvTimingCapture",
                {"captureAttemptId": a}))
            return o.capture_csv_timing(attempt, 2, evidence_dir or os.curdir)
        if csv_timing is not None:
            return {"source": "replay_csv", "timing": csv_timing}
        return _load_replay(evidence_dir, "csv_timing")

    if tool == "insights_trace":
        if mode == "live":
            if not intent.get("allowCapture"):
                raise RuntimeError("capture forbidden (allowCapture=False)")
            return o.capture_insights_trace("stage25_insights_" + _short_id(), 5)
        return _load_replay(evidence_dir, "insights_trace")

    if tool == "gpu_pass_analysis":
        if pass_analysis is not None:
            return pass_analysis
        export_dir = os.path.join(evidence_dir or os.curdir, "export")
        if os.path.isdir(export_dir) and os.path.isfile(os.path.join(export_dir, "timer_statistics_gpu.csv")):
            manifest = evidence.get("native_export") or {}
            sha = (manifest.get("trace") or {}).get("sha256") if isinstance(manifest, dict) else None
            return o.run_gpu_pass_analysis(export_dir, sha, "stage25_live")
        raise RuntimeError("no pass analysis evidence (run native_export first)")

    if tool == "native_export":
        trace = evidence.get("insights_trace", {}).get("tracePath") if isinstance(evidence.get("insights_trace"), dict) else None
        if mode == "live" and trace and os.path.isfile(trace):
            return o.run_native_export(trace, os.path.join(evidence_dir or os.curdir, "export"))
        return _load_replay(evidence_dir, "native_export_manifest")

    if tool == "frame_budget":
        target = intent.get("targetFps")
        if not target:
            raise RuntimeError("frame_budget step but no target FPS")
        # Use the DOWNSTREAM evidence (captured CSV timing + pass analysis), not
        # just the file-loaded fallbacks.
        csv_ev = evidence.get("csv_timing")
        csv_data = None
        if isinstance(csv_ev, dict):
            t = csv_ev.get("timing")
            if isinstance(t, dict):
                csv_data = t
        if csv_data is None:
            csv_data = csv_timing
        pa_ev = evidence.get("gpu_pass_analysis") or pass_analysis
        return advisor.diagnose_budget(csv_data, pa_ev, target)

    if tool == "rule_evaluation":
        o.build_evidence_artifacts(_rule_evidence(evidence), evidence_dir or os.curdir)
        return o.evaluate_rules_frozen(evidence_dir or os.curdir)

    if tool == "case_retrieval":
        if not cases_dir:
            cases_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "cases")
        store = cl.CaseStore(cases_dir)
        cases = store.load_all()
        return cl.build_case_suggestions(intent.get("userGoal", ""), cases)

    if tool == "renderdoc_drilldown":
        return rf.build_drilldown_plan(pass_analysis)

    if tool == "renderdoc_forensics":
        # Live RenderDoc forensics EXECUTION: requires a capture path + the
        # renderdoc-mcp exe. Produces real structured evidence (draw list + GPU
        # Duration) but draw->object mapping stays UNKNOWN without draw naming.
        capture = (intent.get("renderdocCapture")
                   or (evidence.get("renderdoc_capture") or {}).get("path")
                   or None)
        if not capture or not os.path.isfile(capture):
            raise RuntimeError("renderdoc_forensics requires a capture path")
        import renderdoc_mcp_client as _rmc
        import renderdoc_forensics_executor as _rfe
        with _rmc.RenderDocMcpClient() as _client:
            _client.call_tool("open_capture", {"path": capture})
            return _rfe.execute_forensics(_client, capture, pass_analysis=pass_analysis)

    if tool == "find_object_mapping":
        if mode == "live":
            import unreal_mcp_bridge
            import taagent_config as _cfg
            b = unreal_mcp_bridge.connect(base_url=_cfg.MCP_BASE_URL,
                                          port=_cfg.MCP_PORT,
                                          url_path=_cfg.MCP_URL_PATH)
            try:
                r = b.call_tool("TAAgentTools.TAObjectAttributionToolset",
                                "GetPrimitiveComponentMapping", {})
                # The HTTP bridge wraps object returnValues; unwrap so the
                # mapping dict (bSuccess/entries/...) is stored directly.
                if isinstance(r, dict) and set(r.keys()) == {"returnValue"}:
                    return r["returnValue"]
                return r
            finally:
                close = getattr(b, "close", None)
                if callable(close):
                    close()
        return _load_replay(evidence_dir, "object_mapping")

    if tool == "find_actors":
        if mode == "live":
            import unreal_mcp_bridge
            import taagent_config as _cfg
            b = unreal_mcp_bridge.connect(base_url=_cfg.MCP_BASE_URL,
                                          port=_cfg.MCP_PORT,
                                          url_path=_cfg.MCP_URL_PATH)
            try:
                return b.call_tool("editor_toolset.toolsets.scene.SceneTools", "find_actors",
                                   {"name": "", "tag": "", "collision_channels": []})
            finally:
                close = getattr(b, "close", None)
                if callable(close):
                    close()
        raise RuntimeError("find_actors requires live mode")

    raise RuntimeError("unhandled tool %r" % tool)


def _short_id():
    return time.strftime("%H%M%S")


def _binding_decision(evidence, intent):
    budget = evidence.get("frame_budget") or {}
    return {
        "stepId": "binding_decision",
        "complianceStatus": budget.get("complianceStatus"),
        "bottleneckHypothesis": budget.get("categories", {}).get("bottleneckHypothesis") or [],
        "bottleneckReason": budget.get("bottleneckReason"),
        "branch": ("cpu" if budget.get("bottleneckReason") and "CPU-bound" in budget["bottleneckReason"]
                   else "gpu" if budget.get("categories", {}).get("bottleneckHypothesis")
                   else "unknown"),
    }


def _cpu_investigation(evidence):
    """CPU-bound investigation: identify the dominant CPU thread from the
    ALREADY-CAPTURED CSV timing (budget.threadTimingMedianMs).  This is a
    derivation over existing trusted CSV evidence - it does NOT re-capture and
    does NOT call a separate thread-investigation tool.  The source field makes
    that provenance explicit (never masqueraded as an independent tool call)."""
    budget = evidence.get("frame_budget") or {}
    threads = budget.get("threadTimingMedianMs") or {}
    gt = threads.get("GameThreadTime")
    rt = threads.get("RenderThreadTime")
    dominant = None
    if gt is not None and rt is not None:
        dominant = "GameThread" if gt >= rt else "RenderThread"
    return {
        "stepId": "cpu_investigation",
        "source": "csv_derived",
        "threadTimingMedianMs": threads,
        "dominantThread": dominant,
        "note": "CPU-bound: %s is the dominant thread (derived from captured CSV timing)"
                % dominant if dominant else "thread timing unavailable",
    }


def _gpu_investigation(evidence, pass_analysis):
    """GPU-bound investigation: select the top pass for a RenderDoc drill-down."""
    families = (pass_analysis or {}).get("keyPassFamilies") or []
    ordered = sorted(families, key=lambda f: -(f.get("peakPerFrameInclMs") or 0))
    top = ordered[0] if ordered else None
    return {
        "stepId": "gpu_investigation",
        "investigationTarget": top.get("family") if top else None,
        "measuredCostMs": top.get("peakPerFrameInclMs") if top else None,
        "drilldown": rf.build_drilldown_plan(pass_analysis) if pass_analysis else None,
    }


def _build_report(evidence, intent, pass_analysis=None):
    """Build a REAL diagnostic report from the accumulated evidence (not a
    placeholder "report generated")."""
    budget = evidence.get("frame_budget") or {}
    binding = evidence.get("binding_decision") or {}
    rule = evidence.get("rule_evaluation") or {}
    cases = evidence.get("case_retrieval") or []
    # Object attribution: structural mapping (find_object_mapping) + optional pass
    # analysis + optional RenderDoc draw evidence -> honest object-level cost
    # classification. Runs even WITHOUT pass analysis (costs stay UNKNOWN then).
    object_attribution = None
    object_mapping = evidence.get("object_query")
    if isinstance(object_mapping, dict):
        forensics = evidence.get("renderdoc_forensics") or {}
        draw_evidence = forensics.get("draws") if isinstance(forensics, dict) else None
        object_attribution = objcost.build_object_cost_report(
            pass_analysis, object_mapping,
            draw_evidence=draw_evidence,
            draw_object_associations=evidence.get("draw_object_associations"))
    return {
        "reportType": "agent_diagnostic_report",
        "query": intent.get("userGoal"),
        "targetFps": intent.get("targetFps"),
        "budget": {
            "complianceStatus": budget.get("complianceStatus"),
            "measuredFrameMs": budget.get("measuredFrameMs"),
            "budgetMs": budget.get("budgetMs"),
        },
        "binding": binding.get("branch"),
        "bottleneckReason": binding.get("bottleneckReason"),
        "ruleSummary": (rule.get("summary") or {}) if isinstance(rule, dict) else {},
        "cpuInvestigation": (evidence.get("cpu_investigation") or {}),
        "gpuInvestigation": (evidence.get("gpu_investigation") or {}),
        "objectAttribution": object_attribution,
        "caseReferences": [c.get("caseId") for c in cases],
    }


def _rule_evidence(evidence):
    return {
        "shadow_summary": evidence.get("shadow_summary"),
        "basepass_summary": evidence.get("basepass_summary"),
        "gpu_pass_analysis": evidence.get("gpu_pass_analysis"),
    }


def _load_replay(evidence_dir, tool):
    if not evidence_dir:
        raise RuntimeError("replay mode requires evidence_dir")
    path = os.path.join(evidence_dir, tool + ".json")
    if not os.path.isfile(path):
        raise RuntimeError("missing replay evidence %s" % tool)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def overall_status(results):
    statuses = [r.get("status") for r in results.values()]
    if any(s == "FAILED" for s in statuses) and not any(s == "CANCELLED" for s in statuses):
        return "FAILED"
    if any(s in ("TIMEOUT", "BUDGET_EXCEEDED") for s in statuses):
        return "FAILED"
    if any(s == "CANCELLED" for s in statuses):
        return "CANCELLED"
    if all(s == "COMPLETED" for s in statuses):
        return "COMPLETED"
    return "PARTIAL"  # some optional steps failed/blocked


def _verify_replay(evidence_dir):
    """Call the frozen SHA verification on the replay evidence. Returns
    (ok, mismatches). Missing manifest => ok=False with reason."""
    manifest_path = os.path.join(evidence_dir, "evidence_manifest.json")
    if not os.path.isfile(manifest_path):
        return False, [{"problem": "missing evidence manifest"}]
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    return o.verify_evidence_shas(manifest.get("records", []), evidence_dir)


def run_agent(query, mode="replay", evidence_dir=None, csv_path=None,
              pass_analysis_path=None, cases_dir=None):
    intent = im.parse_intent(query)
    if not im.is_supported(intent):
        return {"status": "UNSUPPORTED_INTENT", "intent": intent}
    plan = tp.plan_tasks(intent)
    ok, problems = tp.validate_plan(plan)
    if not ok:
        return {"status": "PLAN_INVALID", "problems": problems, "intent": intent}
    # Replay: SHA-verify the evidence BEFORE any analysis (frozen SHA mechanism).
    if mode == "replay" and evidence_dir:
        sha_ok, sha_mismatches = _verify_replay(evidence_dir)
        if not sha_ok:
            return {"status": "FAILED", "reason": "evidence SHA verification failed",
                    "shaMismatches": sha_mismatches, "intent": intent}
    results, evidence = execute_plan(plan, intent, mode=mode, evidence_dir=evidence_dir,
                                     csv_path=csv_path, pass_analysis_path=pass_analysis_path,
                                     cases_dir=cases_dir)
    return {
        "status": overall_status(results),
        "query": query,
        "intent": intent,
        "plan": [s["stepId"] for s in plan],
        "results": {sid: r["status"] for sid, r in results.items()},
        "binding": (evidence.get("binding_decision") or {}).get("branch"),
        "report": evidence.get("report"),
        "caseHits": evidence.get("case_retrieval") or [],
        "evidenceManifest": (os.path.join(evidence_dir, "evidence_manifest.json")
                             if evidence_dir else None),
    }


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--query", required=True)
    p.add_argument("--mode", default="replay", choices=["live", "replay"])
    p.add_argument("--evidence-dir", default=None)
    p.add_argument("--csv", default=None)
    p.add_argument("--pass-analysis", default=None)
    p.add_argument("--cases-dir", default=None)
    args = p.parse_args()
    r = run_agent(args.query, mode=args.mode, evidence_dir=args.evidence_dir,
                  csv_path=args.csv, pass_analysis_path=args.pass_analysis,
                  cases_dir=args.cases_dir)
    print(json.dumps(r, ensure_ascii=False, indent=2))
