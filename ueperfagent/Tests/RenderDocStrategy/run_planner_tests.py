#!/usr/bin/env python3
r"""run_planner_tests.py - 13.1 Planner test matrix.

Covers: partial-path scenarios A-F, mixed-family synthetic passes,
timing synthetic, candidate-limit synthetic, no-threshold code scan,
no-MCP contract, and 10x byte-stable determinism. Never calls MCP,
never touches the UE scene; it only runs the deterministic planner
over synthetic artifact copies in a temp directory.
"""

import copy
import importlib.util
import json
import os
import shutil
import sys
import tempfile

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
PLANNER_PATH = os.path.join(TOOLS, "build_renderdoc_analysis_plan.py")

spec = importlib.util.spec_from_file_location("planner", PLANNER_PATH)
planner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(planner)

failures = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-55s %s" % (label, "PASS" if ok else "FAIL" + (" " + detail if detail else "")))


def build_in_temp(files):
    """Writes the given artifact files into a temp Saved dir and runs
    the planner section builders directly (no MCP, no scene)."""
    tmp = tempfile.mkdtemp()
    for name, data in files.items():
        if data is not None:
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
    return tmp


def run_plan(tmp, warnings=None):
    perf = planner.load_optional(os.path.join(tmp, "performance_report.json"))
    snapshot = planner.load_optional(os.path.join(tmp, "performance_snapshot.json"))
    reports = {
        key: planner.load_optional(os.path.join(tmp, filename))
        for key, filename in planner.SUBSYSTEM_REPORT_FILES.items()
    }
    warnings = warnings if warnings is not None else []
    availability = planner.build_input_evidence(perf, snapshot, reports,
                                                warnings)
    inventory = planner.build_pass_inventory(perf)
    has_planning = availability["renderDocPlanningEvidenceAvailable"]
    perf_schema_valid = perf is None or isinstance(
        perf.get("structuralFindings"), dict)
    if not perf_schema_valid:
        status = "invalid"
    elif not has_planning:
        status = "insufficient_evidence"
    elif availability["performanceReportStructuralEvidenceAvailable"]:
        status = "ready"
    else:
        status = "partial"
    candidates, deferred = planner.build_investigation_candidates(
        perf, inventory, reports, availability) if has_planning else ([], [])
    deferred_evidence = planner.build_deferred_evidence() + [
        {"evidenceType": "candidate.%s" % c["candidateId"],
         "reason": "candidate-limit deferral",
         "deferredTo": "later_screening_round"} for c in deferred]
    if availability.get("gpuTimingAvailable") is None:
        deferred_evidence.append({
            "evidenceType": "gpu_timing_unknown",
            "reason": "unknown timing availability",
            "deferredTo": "timing_evidence_acquisition"})
    if availability.get("directObjectAttributionAllowed") is None:
        deferred_evidence.append({
            "evidenceType": "object_attribution_unknown",
            "reason": "unknown attribution availability",
            "deferredTo": "attribution_evidence_acquisition"})
    plan = {
        "schemaVersion": 1,
        "reportType": "renderdoc_analysis_plan",
        "planStatus": status,
        "inputEvidence": availability,
        "analysisConstraints": planner.build_analysis_constraints(availability),
        "passInventory": inventory,
        "subsystemContext": planner.build_subsystem_context(reports),
        "investigationCandidates": candidates,
        "deferredEvidence": deferred_evidence,
        "plannerWarnings": warnings,
        "validation": {},
    }
    plan["validation"] = planner.build_validation(perf, plan)
    return plan


# ---------------------------------------------------------------------------
# Synthetic fixtures
# ---------------------------------------------------------------------------

PERF_BASE = {
    "schemaVersion": 1,
    "status": {"gpuTimingAvailable": False,
               "directObjectAttributionAllowed": False},
    "sceneOverview": {"levelPackage": "/Game/Levels/Test"},
    "sceneStateAlignment": {"alignmentStatus":
                            "same_level_scene_state_unverified"},
    "structuralFindings": {
        "draw": [{"pass": "basePass", "metricFamily": "draw",
                  "drawCount": 10, "dispatchCount": None,
                  "sumNumIndicesRaw": 1000, "rawElementInstanceWork": 5000,
                  "executionEventId": 1, "timingAvailable": False,
                  "gpuTimeMs": None}],
        "compute": [{"pass": "vsmNanite", "metricFamily": "compute",
                     "drawCount": None, "dispatchCount": 8,
                     "rawElementInstanceWork": None,
                     "executionEventId": 2, "timingAvailable": False,
                     "gpuTimeMs": None}],
        "mixed": [{"pass": "translucency", "metricFamily": "mixed",
                   "drawCount": 4, "dispatchCount": 3,
                   "rawElementInstanceWork": 900, "executionEventId": 3,
                   "timingAvailable": False, "gpuTimeMs": None}],
    },
    "diagnosticCandidates": [],
    "semantics": {},
    "analysisConstraints": {},
}

SUB_BASE = {
    "schemaVersion": 1,
    "status": {"gpuTimingAvailable": False},
    "sceneStateAlignment": {"alignmentStatus":
                            "same_level_scene_state_unverified"},
    "diagnosticCandidates": [
        {"id": "test_structural", "category": "scene_structural",
         "priorityHint": "high"},
    ],
    "coverage": {},
    "validation": {},
}


def sub_report(category="scene_structural", hint="high",
               coverage=None):
    report = copy.deepcopy(SUB_BASE)
    report["diagnosticCandidates"][0]["category"] = category
    report["diagnosticCandidates"][0]["priorityHint"] = hint
    if coverage is not None:
        report["coverage"] = coverage
    return report


ALL_SUBS = {planner.SUBSYSTEM_REPORT_FILES[k]: sub_report()
            for k in planner.SUBSYSTEM_ORDER}

# ---------------------------------------------------------------------------
# Partial path tests A-F
# ---------------------------------------------------------------------------

def run_files(files):
    tmp = build_in_temp(files)
    return run_plan(tmp)


# A: everything available
plan = run_files({"performance_report.json": PERF_BASE,
                  "performance_snapshot.json": {"schemaVersion": 1},
                  **ALL_SUBS})
check("A all artifacts -> ready",
      plan["planStatus"] == "ready" and len(plan["passInventory"]) == 3)

# B: only performance report
plan = run_files({"performance_report.json": PERF_BASE})
check("B only perf -> ready (subsystem context empty)",
      plan["planStatus"] == "ready"
      and all(not s["reportAvailable"]
              for s in plan["subsystemContext"]))

# C: perf + partial subsystem reports
plan = run_files({"performance_report.json": PERF_BASE,
                  "shadow_report.json": sub_report(),
                  "basepass_report.json": sub_report()})
check("C perf + partial subsys -> ready, 2 available",
      plan["planStatus"] == "ready"
      and sum(1 for s in plan["subsystemContext"]
              if s["reportAvailable"]) == 2)

# D: perf missing, subsystem structural evidence available. The plan
# must be partial with a non-empty subsystem-only candidate pool and
# no pass.* candidates (pass inventory is empty).
plan = run_files({"shadow_report.json": sub_report()})
candidate_ids = [c["candidateId"] for c in plan["investigationCandidates"]]
check("D no perf + subsys -> partial with subsystem candidates",
      plan["planStatus"] == "partial"
      and plan["passInventory"] == []
      and "subsystem.shadow" in candidate_ids
      and not any(cid.startswith("pass.") for cid in candidate_ids))

# E: no structural evidence at all
plan = run_files({"performance_report.json": {
    "schemaVersion": 1,
    "status": {"gpuTimingAvailable": False},
    "sceneStateAlignment": {},
    "structuralFindings": {},
    "diagnosticCandidates": [],
    "analysisConstraints": {},
}})
check("E no structural anywhere -> insufficient_evidence",
      plan["planStatus"] == "insufficient_evidence")

# F: one subsystem report schema invalid
bad_sub = copy.deepcopy(SUB_BASE)
bad_sub["diagnosticCandidates"] = "corrupt"
plan = run_files({"performance_report.json": PERF_BASE,
                  **ALL_SUBS, "translucency_report.json": bad_sub})
check("F invalid subsys schema -> planner not crash, perf still ready",
      plan["planStatus"] == "ready")

# ---------------------------------------------------------------------------
# Mixed family tests
# ---------------------------------------------------------------------------

plan = run_files({"performance_report.json": PERF_BASE})
text = json.dumps(plan, ensure_ascii=False).lower()
mixed_entries = [e for e in plan["passInventory"]
                 if e["metricFamily"] == "mixed"]
check("mixed family draw/dispatch preserved separately",
      all(e.get("drawCount") is not None and e.get("dispatchCount")
          is not None for e in mixed_entries))
check("mixed no combined keys",
      not any(k in text for k in ("combinedscore", "combinedwork",
                                  "drawdispatchtotal", "totaloperations")))

# ---------------------------------------------------------------------------
# Timing synthetic tests
# ---------------------------------------------------------------------------

# timingAvailable=false: no bottleneck claim allowed in the
# user-consumable sections (analysisConstraints' guardrail field name
# gpuTimingRequiredForBottleneckClaim is contract text, not a claim).
plan = run_files({"performance_report.json": PERF_BASE})
claim_text = json.dumps(
    {"investigationCandidates": plan["investigationCandidates"],
     "passInventory": plan["passInventory"],
     "deferredEvidence": plan["deferredEvidence"],
     "subsystemContext": plan["subsystemContext"]},
    ensure_ascii=False).lower()
check("timing=false -> no bottleneck claim",
      "bottleneck" not in claim_text
      and plan["validation"]["noTimingBottleneckClaim"])

# timingAvailable=true + finite ms: measured timing allowed, still
# plan-only (no root-cause verdict)
timed_perf = copy.deepcopy(PERF_BASE)
timed_perf["status"]["gpuTimingAvailable"] = True
timed_perf["structuralFindings"]["draw"][0]["timingAvailable"] = True
timed_perf["structuralFindings"]["draw"][0]["gpuTimeMs"] = 1.5
plan = run_files({"performance_report.json": timed_perf})
entry = next(e for e in plan["passInventory"] if e["passId"] == "basePass")
check("timing=true finite ms carried as measured fact",
      entry["gpuTimingAvailable"] is True and entry["gpuTimeMs"] == 1.5
      and plan["planStatus"] == "ready")

# ---------------------------------------------------------------------------
# Candidate limit test: synthetic >5 subsystem candidates
# ---------------------------------------------------------------------------

many_perf = copy.deepcopy(PERF_BASE)
many_perf["structuralFindings"]["draw"].extend([
    {"pass": "prePass", "metricFamily": "draw", "drawCount": 3,
     "dispatchCount": None, "sumNumIndicesRaw": 100,
     "rawElementInstanceWork": 200, "executionEventId": 10,
     "timingAvailable": False, "gpuTimeMs": None},
    {"pass": "velocity", "metricFamily": "draw", "drawCount": 2,
     "dispatchCount": None, "sumNumIndicesRaw": 80,
     "rawElementInstanceWork": 150, "executionEventId": 11,
     "timingAvailable": False, "gpuTimeMs": None},
    {"pass": "singleLayerWater", "metricFamily": "draw", "drawCount": 1,
     "dispatchCount": None, "sumNumIndicesRaw": 60,
     "rawElementInstanceWork": 120, "executionEventId": 12,
     "timingAvailable": False, "gpuTimeMs": None},
])
plan = run_files({"performance_report.json": many_perf, **ALL_SUBS})
check("candidate limit <= 5",
      len(plan["investigationCandidates"]) <= 5
      and plan["validation"]["candidateLimitRespected"])
ranks = [planner.PRIORITY_RANK[c["investigationPriority"]]
         for c in plan["investigationCandidates"]]
check("candidate ordering stable by priority",
      ranks == sorted(ranks)
      and plan["validation"]["stableOrdering"])

# ---------------------------------------------------------------------------
# Aggregation tests
# ---------------------------------------------------------------------------

# Real current artifacts: alignment must aggregate from subsystem
# reports (no longer null).
real_tmp = tempfile.mkdtemp()
for name in os.listdir(os.path.join(os.environ.get("UEPERFAGENT_PROJECT_ROOT", ""), "Saved", "TAAgent")):
    if name.endswith(".json") and os.path.isfile(
            os.path.join(os.path.join(os.environ.get("UEPERFAGENT_PROJECT_ROOT", ""), "Saved", "TAAgent"), name)):
        shutil.copy(os.path.join(os.path.join(os.environ.get("UEPERFAGENT_PROJECT_ROOT", ""), "Saved", "TAAgent"), name),
                    os.path.join(real_tmp, name))
real_plan = run_plan(real_tmp)
shutil.rmtree(real_tmp, ignore_errors=True)
check("real artifact alignment aggregated (not null)",
      real_plan["inputEvidence"]["sceneStateAlignmentStatus"]
      == "same_level_scene_state_unverified"
      and real_plan["inputEvidence"]["sceneStateAlignmentSources"])

# Missing alignment everywhere -> null (never defaulted).
no_align_sub = copy.deepcopy(SUB_BASE)
no_align_sub.pop("sceneStateAlignment")
no_align_perf = copy.deepcopy(PERF_BASE)
no_align_perf.pop("sceneStateAlignment")
plan = run_files({"performance_report.json": no_align_perf,
                  "shadow_report.json": no_align_sub})
check("missing alignment -> null (no default)",
      plan["inputEvidence"]["sceneStateAlignmentStatus"] is None)

# Conflicting alignment -> deterministic conflict code + warning.
conf_sub_a = copy.deepcopy(SUB_BASE)
conf_sub_a["sceneStateAlignment"]["alignmentStatus"] = \
    "same_level_scene_state_unverified"
conf_sub_b = copy.deepcopy(SUB_BASE)
conf_sub_b["sceneStateAlignment"]["alignmentStatus"] = \
    "verified_same_scene_state"
warn_list = []
tmp = build_in_temp({"foliage_report.json": conf_sub_a,
                     "basepass_report.json": conf_sub_b})
plan = run_plan(tmp, warnings=warn_list)
shutil.rmtree(tmp, ignore_errors=True)
check("conflicting alignment -> deterministic conflict + warning",
      plan["inputEvidence"]["sceneStateAlignmentStatus"]
      == "conflicting_subsystem_alignment"
      and any(w["code"] == "ALIGNMENT_STATUS_CONFLICT" for w in warn_list))

# Unknown timing: perf has no status field, subsystem none -> null,
# never false; no evidence_gap.gpu_timing candidate.
no_status_perf = copy.deepcopy(PERF_BASE)
no_status_perf.pop("status")
no_status_sub = copy.deepcopy(SUB_BASE)
no_status_sub.pop("status")
plan = run_files({"performance_report.json": no_status_perf,
                  "shadow_report.json": no_status_sub})
gap_ids = [c["candidateId"] for c in plan["investigationCandidates"]]
check("unknown timing -> null, no gpu_timing gap",
      plan["inputEvidence"]["gpuTimingAvailable"] is None
      and "evidence_gap.gpu_timing" not in gap_ids)

# Known false timing -> explicit false + gap candidate allowed.
plan = run_files({"performance_report.json": PERF_BASE})
gap_ids = [c["candidateId"] for c in plan["investigationCandidates"]]
check("known false timing -> false + gap candidate",
      plan["inputEvidence"]["gpuTimingAvailable"] is False
      and "evidence_gap.gpu_timing" in gap_ids)

# ---------------------------------------------------------------------------
# Stable-order negative + validation self-tests
# ---------------------------------------------------------------------------

plan = run_files({"performance_report.json": PERF_BASE, **ALL_SUBS})
broken = copy.deepcopy(plan)
broken["investigationCandidates"].reverse()
broken["validation"] = planner.build_validation(PERF_BASE, broken)
check("stable-order negative: reversed candidates detected",
      broken["validation"]["stableOrdering"] is False)

# B: attribution guardrail - inject a causal field.
broken = copy.deepcopy(plan)
broken["investigationCandidates"][0]["causalActor"] = "TestActor"
broken["validation"] = planner.build_validation(PERF_BASE, broken)
check("self-test B attribution: causalActor detected",
      broken["validation"]["objectAttributionGuardrail"] is False)

# C: alignment constraint - object-level causal conclusions allowed.
broken = copy.deepcopy(plan)
broken["analysisConstraints"]["objectLevelCausalConclusionAllowed"] = True
broken["validation"] = planner.build_validation(PERF_BASE, broken)
check("self-test C alignment constraint violation detected",
      broken["validation"]["sceneAlignmentGuardrail"] is False)

# D: MCP constraint - non-zero renderDocMcpCalls.
broken = copy.deepcopy(plan)
broken["analysisConstraints"]["renderDocMcpCalls"] = 1
broken["validation"] = planner.build_validation(PERF_BASE, broken)
check("self-test D mcp constraint violation detected",
      broken["validation"]["noMcpCalls"] is False)

# ---------------------------------------------------------------------------
# No-threshold code scan
# ---------------------------------------------------------------------------

with open(PLANNER_PATH, "r", encoding="utf-8-sig") as handle:
    planner_src = handle.read()
threshold_tokens = ["drawCount >", "dispatchCount >", "indices >",
                    "indexCount >", "rawElementInstanceWork >"]
check("no absolute thresholds in planner code",
      not any(token in planner_src for token in threshold_tokens))

# No MCP contract: the planner must not import/invoke any MCP client
# or network mechanism (only local JSON reads).
mcp_tokens = ["tools/call", "import mcp", "from mcp", "subprocess",
              "requests", "urllib", "websocket"]
check("planner code contains no MCP invocation paths",
      not any(token in planner_src.lower() for token in mcp_tokens))

# ---------------------------------------------------------------------------
# Determinism 10x byte-stable
# ---------------------------------------------------------------------------

tmp = build_in_temp({"performance_report.json": PERF_BASE, **ALL_SUBS})
serialized = []
for _ in range(10):
    plan = run_plan(tmp)
    serialized.append(json.dumps(plan, ensure_ascii=False, indent=2,
                                 sort_keys=False))
shutil.rmtree(tmp, ignore_errors=True)
check("determinism 10x byte-stable", len(set(serialized)) == 1)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
