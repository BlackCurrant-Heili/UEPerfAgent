# -*- coding: utf-8 -*-
"""Stage 21.2 unified read-only diagnostic CLI.

  python run_taagent_diagnostic.py --task scene_diagnosis --mode live
  python run_taagent_diagnostic.py --task shadow_diagnosis --mode live
  python run_taagent_diagnostic.py --task evidence_analysis --mode replay --manifest PATH

Exit codes: 0 = complete success; 1 = partial (optional steps failed);
2 = failure (required step failed / unknown task).
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
import taagent_diagnostic_orchestrator as o


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_task(task_type, mode, manifest_path=None, output_base=None):
    spec = o.TASK_SPECS.get(task_type)
    if spec is None:
        return 2, {"error": "unknown task %r" % task_type}, None

    run_id = "run_" + _now().replace(":", "").replace("-", "").replace("T", "_").replace("Z", "") + "_" + __import__("uuid").uuid4().hex[:8]
    if output_base is None:
        import taagent_config as _cfg
        output_base = _cfg.OUTPUT_BASE
    store = o.EvidenceStore(run_id, output_base)

    evidence = {}
    traces = {}
    for step in spec:
        traces[step["stepId"]] = o.StepTrace(step["stepId"])
    failures = []

    for step in spec:
        tr = traces[step["stepId"]]
        tr.executionStatus = "RUNNING"
        tr.startedAt = _now()
        # dependency gate
        missing_dep = [d for d in step["depends"]
                       if traces[d].executionStatus not in ("COMPLETED",)]
        if missing_dep:
            tr.executionStatus = "BLOCKED"
            tr.reasonCodes = ["DEPENDENCY_UNMET:%s" % ",".join(missing_dep)]
            tr.completedAt = _now()
            continue

        if step["toolId"] is not None:
            # live tool call
            if mode == "replay":
                # evidence_analysis only; live tools not called in replay
                tr.executionStatus = "BLOCKED"
                tr.reasonCodes = ["LIVE_TOOL_NOT_IN_REPLAY"]
                tr.completedAt = _now()
                continue
            try:
                result = o.call_tool(step["toolId"])
            except Exception as exc:
                tr.executionStatus = "FAILED"
                tr.reasonCodes = [type(exc).__name__ + ":" + str(exc)[:120]]
                tr.completedAt = _now()
                if step["required"]:
                    failures.append(step["stepId"])
                continue
            # validation: dict + strict bSuccess (not isinstance-only)
            if not isinstance(result, dict):
                tr.executionStatus = "FAILED"
                tr.reasonCodes = ["RESULT_NOT_OBJECT"]
                tr.completedAt = _now()
                if step["required"]:
                    failures.append(step["stepId"])
                continue
            if "bSuccess" in result and result["bSuccess"] is not True:
                tr.executionStatus = "FAILED"
                tr.reasonCodes = ["TOOL_BSUCCESS_FALSE", result.get("reasonCode", "")]
                tr.completedAt = _now()
                if step["required"]:
                    failures.append(step["stepId"])
                continue
            rec = store.register(step["stepId"], result, step["toolId"])
            rec["validationStatus"] = "valid"
            evidence[step["stepId"]] = result
            tr.toolId = step["toolId"]
            tr.outputReferences = [rec["rawSha256"]]
            tr.validationResult = "valid"
            tr.executionStatus = "COMPLETED"
            tr.completedAt = _now()
        else:
            # local step
            if step["stepId"] == "rule_evaluation":
                findings = o.evaluate_rules(evidence)
                evidence["_findings"] = findings
                tr.outputReferences = [f["ruleId"] for f in findings]
                tr.executionStatus = "COMPLETED"
            elif step["stepId"] == "recommendation":
                recs = o.generate_recommendations(
                    evidence.get("_findings", []), evidence)
                evidence["_recommendations"] = recs
                tr.outputReferences = [r["recommendationId"] for r in recs]
                tr.executionStatus = "COMPLETED"
            elif step["stepId"] == "report":
                tr.executionStatus = "COMPLETED"
            tr.validationResult = "n/a"
            tr.completedAt = _now()

    # finalize store manifest
    manifest = {"runId": run_id, "taskType": task_type, "mode": mode,
                "records": store.records}
    mpath = os.path.join(store.run_dir, "evidence_manifest.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    summary = {
        "runId": run_id, "taskType": task_type, "mode": mode,
        "steps": {sid: t.to_dict() for sid, t in traces.items()},
        "failedRequired": failures,
        "evidenceManifest": mpath,
    }
    if failures:
        exit_code = 2
    elif any(t.executionStatus in ("FAILED", "BLOCKED", "PARTIALLY_COMPLETED")
             for t in traces.values()):
        exit_code = 1
    else:
        exit_code = 0
    return exit_code, summary, {"evidence": evidence, "store": store, "traces": traces}


def build_report(summary, ctx, findings, recs):
    lines = ["# TAAgent 统一诊断报告（Stage21.2）", ""]
    lines.append("Run: %s | Task: %s | Mode: %s" % (
        summary["runId"], summary["taskType"], summary["mode"]))
    lines.append("")
    lines.append("## 场景与运行上下文")
    scene = ctx.get("scene_summary") or {}
    lines.append("- Level: %s" % scene.get("levelPackage", "UNKNOWN"))
    lines.append("- RHI: %s | Shader: %s" % (scene.get("rHI", "UNKNOWN"),
                                             scene.get("shaderPlatform", "UNKNOWN")))
    lines.append("")
    lines.append("## 证据覆盖")
    for sid in ("runtime_context", "scene_summary", "shadow_summary",
                "basepass_summary", "translucency_summary"):
        ok = sid in ctx and ctx.get(sid) is not None
        lines.append("- %s: %s" % (sid, "已采集" if ok else "未采集"))
    lines.append("")
    lines.append("## 实测 GPU Timing")
    lines.append("- 未采集（本 run 无 GPU timing，保持 UNKNOWN）")
    lines.append("")
    lines.append("## 结构与配置风险（OBSERVED，非瓶颈）")
    for f in findings:
        lines.append("- [%s] %s: %s" % (f["signal"], f["ruleId"], f["detail"]))
    lines.append("")
    lines.append("## 优化/调查建议")
    for r in recs:
        lines.append("- %s (%s): %s" % (r["recommendationId"], r["confidence"],
                                         r["recommendedInvestigation"]))
    lines.append("")
    lines.append("## 已知限制")
    lines.append("- 无 GPU timing：不将缺失解释为无瓶颈；不虚构收益")
    lines.append("- 规则命中为结构/配置信号，非实测瓶颈")
    lines.append("- actionAuthorized=False")
    lines.append("")
    return "\n".join(lines)


def main(argv):
    p = argparse.ArgumentParser(prog="run_taagent_diagnostic")
    p.add_argument("--task", required=True)
    p.add_argument("--mode", required=True, choices=["live", "replay"])
    p.add_argument("--manifest")
    p.add_argument("--output-base")
    args = p.parse_args(argv)

    code, summary, bundle = run_task(args.task, args.mode, args.manifest,
                                     args.output_base)
    if bundle is None:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return code

    evidence = bundle["evidence"]
    report = build_report(summary, evidence, evidence.get("_findings", []),
                          evidence.get("_recommendations", []))
    out = os.path.join(bundle["store"].run_dir, "diagnostic_report.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report)
    summary["reportPath"] = out
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\n--- diagnostic report ---\n")
    print(report)
    return code


# ---------------------------------------------------------------------------
# Stage21.5: unified report + replay
# ---------------------------------------------------------------------------

_RULE_STATUS_TO_CLASS = {
    "triggered": "OBSERVED",
    "not_triggered": "OBSERVED",
    "unknown": "UNKNOWN",
    "invalid": "UNKNOWN",
}


def build_unified_report(summary, evidence):
    """Unified diagnostic report distinguishing OBSERVED / MEASURED /
    HYPOTHESIS / UNKNOWN. Never fakes a conclusion."""
    lines = ["# TAAgent 统一只读诊断报告（Stage21.5）", ""]
    lines.append("Run: %s | Mode: %s | Status: %s" % (
        summary["runId"], summary["mode"], summary["overallStatus"]))
    lines.append("")

    # Scene context (OBSERVED)
    scene = evidence.get("scene_summary") or {}
    shadow_ctx = (evidence.get("shadow_summary") or {}).get("context") or {}
    lines.append("## 场景上下文（OBSERVED）")
    lines.append("- Level: %s" % (scene.get("levelPackage") or shadow_ctx.get("levelPackage") or "UNKNOWN"))
    lines.append("- RHI: %s" % (scene.get("rHI", "UNKNOWN")))
    lines.append("- Shader Platform / Feature: %s / %s" % (
        scene.get("shaderPlatform") or shadow_ctx.get("shaderPlatform") or "UNKNOWN",
        shadow_ctx.get("featureLevel", "UNKNOWN")))
    lines.append("")

    # Structure (OBSERVED)
    shadow = evidence.get("shadow_summary") or {}
    shadow_sum = shadow.get("summary") or {}
    basepass = evidence.get("basepass_summary") or {}
    basepass_sum = basepass.get("summary") or {}
    lines.append("## 结构事实（OBSERVED，非瓶颈）")
    lines.append("- 阴影投射体: total=%s WPO=%s Masked=%s" % (
        shadow_sum.get("shadowCasterComponentCount", "UNKNOWN"),
        shadow_sum.get("wpoCasterCount", "UNKNOWN"),
        shadow_sum.get("maskedCasterCount", "UNKNOWN")))
    lines.append("- BasePass 组件: mesh=%s nonNanite=%s visible=%s" % (
        basepass_sum.get("meshComponentCount", "UNKNOWN"),
        basepass_sum.get("nonNaniteConfiguredComponentCount", "UNKNOWN"),
        basepass_sum.get("visibleComponentCount", "UNKNOWN")))
    lines.append("")

    # GPU timing (MEASURED)
    gpu = evidence.get("gpu_pass_analysis")
    if gpu:
        q = gpu.get("quality") or {}
        lines.append("## GPU Timing（MEASURED）")
        lines.append("- 代表性: %s | 帧数 %s | GPU帧中位 %s ms | FPS %s" % (
            q.get("representative"), q.get("frameCount"),
            q.get("gpuFrameTimeMedianMs"), q.get("derivedFps")))
        lines.append("- 主要 Pass（峰值每帧 inclusive，近似排名）:")
        for fam in (gpu.get("keyPassFamilies") or [])[:8]:
            lines.append("  - %s: %.3f ms" % (fam["family"], fam["peakPerFrameInclMs"]))
    else:
        lines.append("## GPU Timing（UNKNOWN——无 pass 分析证据）")
    lines.append("")

    # Rule evaluation (OBSERVED / UNKNOWN)
    rule = evidence.get("rule_evaluation") or {}
    lines.append("## 冻结规则引擎输出")
    for ev in (rule.get("evaluations") or []):
        klass = _RULE_STATUS_TO_CLASS.get(ev.get("ruleStatus"), "UNKNOWN")
        lines.append("- [%s] %s: %s" % (klass, ev.get("ruleId"), ev.get("ruleStatus")))
    lines.append("")

    # Quantitative diagnosis (T2)
    qd = evidence.get("quantitative_diagnosis")
    if qd:
        b = qd.get("budget") or {}
        lines.append("## 定量诊断（目标帧预算，MEASURED）")
        lines.append("- 目标 FPS %s → 预算 %s ms | 帧口径 %s | 达标 %s（可信 %s）" % (
            b.get("targetFps"), b.get("budgetMs"), b.get("frameScope"),
            b.get("complianceStatus"), b.get("complianceCredible")))
        if b.get("measuredFrameMs") is not None:
            lines.append("- 实测整帧 %s ms | GPU 帧 %s ms | 差距 %s ms" % (
                b.get("measuredFrameMs"), b.get("gpuFrameMedianMs"), b.get("gapMs")))
        elif b.get("gpuFrameMedianMs") is not None:
            lines.append("- GPU 帧 %s ms（无整帧 FrameTime，整帧达标 UNKNOWN）" % b.get("gpuFrameMedianMs"))
        if b.get("threadTimingMedianMs"):
            tt = b["threadTimingMedianMs"]
            lines.append("- 线程中位: GameThread %s ms / RenderThread %s ms / GPU %s ms" % (
                tt.get("GameThreadTime", "UNKNOWN"), tt.get("RenderThreadTime", "UNKNOWN"),
                tt.get("GPUTime", "UNKNOWN")))
        cats = b.get("categories") or {}
        hc = cats.get("highCost") or []
        lines.append("- 高成本模块(≥10%%预算): %s" % (
            ", ".join("%s(%.2fms)" % (h["family"], h["perFrameMs"]) for h in hc) or "无"))
        bh = cats.get("bottleneckHypothesis") or []
        if bh:
            lines.append("- 瓶颈假设: %s" % ", ".join(h["family"] for h in bh))
        elif b.get("bottleneckReason"):
            lines.append("- 瓶颈判断: %s" % b["bottleneckReason"])
        else:
            lines.append("- 瓶颈假设: 无（高 FPS/达标不等于无瓶颈）")
        lines.append("")
    else:
        lines.append("## 定量诊断（UNKNOWN——未指定目标 FPS / 无帧预算）")
        lines.append("")

    # Recommendations (T3)
    recs = (qd or {}).get("recommendations") or []
    lines.append("## 优化建议（优先级排序，HYPOTHESIS，非对象级归因）")
    if recs:
        for r in recs:
            lines.append("- [%s] %s" % (r["classification"], r["investigationTarget"]))
            lines.append("  - 原理: %s" % r["principle"])
            lines.append("  - 候选措施: %s" % "；".join(r["candidateMeasures"]))
            lines.append("  - 视觉风险: %s" % r["visualQualityRisk"])
            lines.append("  - 缺证据: %s" % r["missingEvidence"])
            lines.append("  - 验证实验: %s" % r["recommendedExperiment"])
    else:
        lines.append("- 无（无实测 Pass 成本）")
    lines.append("")

    # Limits (UNKNOWN)
    lines.append("## 已知限制（UNKNOWN）")
    lines.append("- 对象级 GPU 归因未实现；OceanPlane 结构风险 ≠ 已证明瓶颈")
    lines.append("- 优化收益主张均为未验证假设")
    lines.append("")
    return "\n".join(lines)


def replay_full_diagnosis(run_dir, target_fps=None):
    """Regenerate conclusions from SHA-verified evidence; does NOT read and
    re-state a prior report. Re-runs the frozen rule engine + report builder."""
    mpath = os.path.join(run_dir, "evidence_manifest.json")
    if not os.path.isfile(mpath):
        return {"exitCode": 2, "summary": {"overallStatus": "failed",
                                           "reason": "manifest missing"}}
    with open(mpath, encoding="utf-8") as f:
        manifest = json.load(f)
    records = manifest.get("records", [])

    # 1. SHA verification of every registered evidence file (resolved against
    #    run_dir so a relocated/copied directory verifies its own files).
    ok, mismatches = o.verify_evidence_shas(records, run_dir)
    if not ok:
        return {"exitCode": 2, "summary": {"overallStatus": "failed",
                                           "shaMismatches": mismatches}}

    # 1b. A run with no structure evidence can never yield a trusted
    #     conclusion (missing evidence must not masquerade as a complete
    #     diagnosis).
    _structure_ids = ("runtime_context", "scene_summary", "shadow_summary",
                      "basepass_summary", "translucency_summary")
    if not any(r.get("evidenceId") in _structure_ids for r in records):
        return {"exitCode": 2, "summary": {"overallStatus": "failed",
                                           "reason": "no_structure_evidence"}}

    # 2. Load EVIDENCE only (structure + timing), NOT the old rule_evaluation
    #    (which is a derived conclusion, not a source of truth).
    evidence = {}
    for rec in records:
        eid = rec.get("evidenceId")
        if eid == "rule_evaluation":
            continue  # re-evaluate below, never re-state the old result
        path = rec.get("rawPath")
        if path:
            path = os.path.join(run_dir, os.path.basename(path))
        if path and path.endswith(".json") and os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                evidence[eid] = json.load(f)

    # 3. Regenerate the frozen rule engine over the VERIFIED evidence. The
    #    derived report artifacts (shadow_report.json / basepass_report.json /
    #    performance_report.json) are already present and SHA-verified by step 1.
    #    Do NOT overwrite them here: build_evidence_artifacts would rewrite those
    #    files, clobbering historical evidence. The rule engine reads the
    #    original SHA-verified files directly.
    rule_trace = o.evaluate_rules_frozen(run_dir)
    evidence["rule_evaluation"] = rule_trace

    # 4. Stage21.6 quantitative diagnosis (regenerated from evidence, not
    #    re-stated from a prior report).
    if target_fps:
        _add_quantitative_diagnosis(evidence, target_fps)

    summary = {"runId": manifest.get("runId"), "taskType": "full_diagnosis",
               "mode": "replay", "overallStatus": "complete"}
    report = build_unified_report(summary, evidence)
    out = os.path.join(run_dir, "diagnostic_report_replay.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report)
    return {"exitCode": 0, "summary": summary, "evidence": evidence,
            "reportPath": out, "report": report}


def _add_quantitative_diagnosis(evidence, target_fps):
    """Run the Stage21.6 advisor over the evidence (CSV + pass analysis)."""
    import performance_advisor as pa
    csv_path = None
    ct = evidence.get("csv_timing")
    if isinstance(ct, dict):
        csv_path = ct.get("csvPath")
    evidence["quantitative_diagnosis"] = pa.build_quantitative_diagnosis(
        csv_path, evidence.get("gpu_pass_analysis"), evidence, target_fps)


def _run_full(args):
    if args.mode == "replay":
        if not args.manifest:
            return 2, {"error": "full_diagnosis replay requires --manifest (run dir)"}, None
        result = replay_full_diagnosis(args.manifest, args.target_fps)
        return result["exitCode"], result["summary"], result

    result = o.run_full_diagnosis(
        "live", args.output_base, trace_path=args.trace,
        trace_sha256=args.trace_sha256, capture_csv_seconds=args.csv_seconds,
        capture_insights_seconds=args.insights_seconds)
    if args.target_fps:
        _add_quantitative_diagnosis(result["evidence"], args.target_fps)
    report = build_unified_report(result["summary"], result["evidence"])
    out = os.path.join(result["store"].run_dir, "diagnostic_report.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report)
    result["summary"]["reportPath"] = out
    return result["exitCode"], result["summary"], result


def main(argv):
    p = argparse.ArgumentParser(prog="run_taagent_diagnostic")
    p.add_argument("--task", required=True)
    p.add_argument("--mode", required=True, choices=["live", "replay"])
    p.add_argument("--manifest")
    p.add_argument("--output-base")
    p.add_argument("--trace")          # full_diagnosis: source .utrace
    p.add_argument("--trace-sha256")   # full_diagnosis: expected SHA
    p.add_argument("--csv-seconds", type=float, default=None)
    p.add_argument("--insights-seconds", type=float, default=None)  # Stage21.6 fresh trace capture
    p.add_argument("--target-fps", type=float, default=None)  # Stage21.6 frame budget
    args = p.parse_args(argv)

    if args.task == "full_diagnosis":
        code, summary, bundle = _run_full(args)
        if bundle and bundle.get("report"):
            print("\n--- unified diagnostic report ---\n")
            print(bundle["report"])
        else:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        return code

    # legacy 21.2 tasks
    code, summary, bundle = run_task(args.task, args.mode, args.manifest,
                                     args.output_base)
    if bundle is None:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return code
    evidence = bundle["evidence"]
    report = build_report(summary, evidence, evidence.get("_findings", []),
                          evidence.get("_recommendations", []))
    out = os.path.join(bundle["store"].run_dir, "diagnostic_report.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report)
    summary["reportPath"] = out
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\n--- diagnostic report ---\n")
    print(report)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
