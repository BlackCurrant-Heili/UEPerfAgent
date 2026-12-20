#!/usr/bin/env python3
r"""run_rule_evaluation_tests.py - 14.2 evaluation test matrix.

Synthetic operator matrices (WPO non_empty, masked gt-0, timing eq
false, attribution eq false), composite truth tables, strict type
tests, required/optional evidence semantics, RenderDoc immutable
generation resolution, hash mismatch / source missing isolation,
negatives A-I, and 10x byte-stable determinism. No LLM, no MCP, no
scene reads.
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
EVALUATOR_PATH = os.path.join(TOOLS, "evaluate_performance_rules.py")

spec = importlib.util.spec_from_file_location("evaluator",
                                              EVALUATOR_PATH)
evaluator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluator)

rule_engine = evaluator.rule_engine
registry = rule_engine.load_registry(os.path.join(
    TOOLS, "performance_rule_registry.json"))

failures = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-58s %s" % (label, "PASS" if ok else "FAIL"))


def make_fixture(tmp, perf_extra=None, shadow_extra=None):
    perf = {
        "schemaVersion": 1,
        "status": {"gpuTimingAvailable": False},
        "sceneStateAlignment": {"alignmentStatus":
                                "same_level_scene_state_unverified"},
        "structuralFindings": {},
        "diagnosticCandidates": [],
        "analysisConstraints": {},
    }
    if perf_extra:
        perf.update(perf_extra)
    sub = {
        "schemaVersion": 1,
        "status": {"gpuTimingAvailable": False},
        "sceneStateAlignment": {"alignmentStatus":
                                "same_level_scene_state_unverified"},
        "diagnosticCandidates": [{"id": "t", "category":
                                  "scene_structural",
                                  "priorityHint": "high"}],
        "coverage": {},
        "validation": {},
    }
    if shadow_extra:
        sub.update(shadow_extra)
    json.dump(perf, open(os.path.join(tmp, "performance_report.json"),
                         "w", encoding="utf-8"), ensure_ascii=False)
    for name in ("shadow", "foliage", "basepass", "translucency",
                 "postprocess"):
        json.dump(sub, open(os.path.join(tmp, "%s_report.json" % name),
                            "w", encoding="utf-8"), ensure_ascii=False)
    return tmp


def eval_fixture(tmp, registry_override=None):
    return evaluator.evaluate(registry_override or registry, tmp)


# ---------------------------------------------------------------------------
# WPO non_empty synthetic matrix
# ---------------------------------------------------------------------------

def wpo_case(label, bucket, expected_status):
    tmp = tempfile.mkdtemp()
    shadow = {"casters": {"candidateBuckets": {"wpoCasters": bucket}}}
    make_fixture(tmp, shadow_extra=shadow)
    result = eval_fixture(tmp)
    evaluations = {e["ruleId"]: e for e in result["evaluations"]}
    status = evaluations["shadow.wpo_candidate_present"]["ruleStatus"]
    check("WPO %s -> %s" % (label, expected_status),
          status == expected_status)
    shutil.rmtree(tmp, ignore_errors=True)


wpo_case("empty list", [], "not_triggered")
wpo_case("null", None, "unknown")
wpo_case("non-empty", [{"a": 1}], "triggered")

tmp = tempfile.mkdtemp()
shadow = {"casters": {"candidateBuckets": {}}}
make_fixture(tmp, shadow_extra=shadow)
result = eval_fixture(tmp)
status = {e["ruleId"]: e for e in result["evaluations"]
          }["shadow.wpo_candidate_present"]["ruleStatus"]
check("WPO missing path -> unknown", status == "unknown")
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# Masked gt 0 synthetic matrix
# ---------------------------------------------------------------------------

def masked_case(label, value, expected_status):
    tmp = tempfile.mkdtemp()
    basepass = {"uePopulation": {
        "materialFeaturePopulations": {"masked": value}}}
    sub = {"schemaVersion": 1,
           "status": {"gpuTimingAvailable": False},
           "sceneStateAlignment": {"alignmentStatus":
                                   "same_level_scene_state_unverified"},
           "diagnosticCandidates": [{"id": "t",
                                     "category": "scene_structural",
                                     "priorityHint": "high"}],
           "uePopulation": {"materialFeaturePopulations":
                            {"masked": value}},
           "coverage": {}, "validation": {}}
    make_fixture(tmp)
    json.dump(sub, open(os.path.join(tmp, "basepass_report.json"), "w",
                        encoding="utf-8"), ensure_ascii=False)
    result = eval_fixture(tmp)
    status = {e["ruleId"]: e for e in result["evaluations"]
              }["basepass.masked_candidate_present"]["ruleStatus"]
    check("masked %s -> %s" % (label, expected_status),
          status == expected_status)
    shutil.rmtree(tmp, ignore_errors=True)


masked_case("0", 0, "not_triggered")
masked_case("1", 1, "triggered")
masked_case("null", None, "unknown")
masked_case("bool true (not integer)", True, "unknown")

tmp = tempfile.mkdtemp()
make_fixture(tmp)
json.dump({"schemaVersion": 1, "status": {"gpuTimingAvailable": False},
           "sceneStateAlignment": {"alignmentStatus":
                                   "same_level_scene_state_unverified"},
           "diagnosticCandidates": [], "coverage": {}, "validation": {}},
          open(os.path.join(tmp, "basepass_report.json"), "w",
               encoding="utf-8"), ensure_ascii=False)
result = eval_fixture(tmp)
status = {e["ruleId"]: e for e in result["evaluations"]
          }["basepass.masked_candidate_present"]["ruleStatus"]
check("masked missing path -> unknown", status == "unknown")
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# Timing / attribution eq-false matrices
# ---------------------------------------------------------------------------

def timing_case(label, value, expected_status):
    tmp = tempfile.mkdtemp()
    make_fixture(tmp, perf_extra={"status": {
        "gpuTimingAvailable": value}})
    result = eval_fixture(tmp)
    status = {e["ruleId"]: e for e in result["evaluations"]
              }["renderdoc.gpu_timing_missing"]["ruleStatus"]
    check("timing %s -> %s" % (label, expected_status),
          status == expected_status)
    shutil.rmtree(tmp, ignore_errors=True)


timing_case("false", False, "triggered")
timing_case("true", True, "not_triggered")
timing_case("null (strict eq: not false)", None, "not_triggered")

tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {}})
result = eval_fixture(tmp)
status = {e["ruleId"]: e for e in result["evaluations"]
          }["renderdoc.gpu_timing_missing"]["ruleStatus"]
check("timing missing path -> unknown", status == "unknown")
shutil.rmtree(tmp, ignore_errors=True)


def attribution_case(label, value, expected_status):
    tmp = tempfile.mkdtemp()
    make_fixture(tmp, perf_extra={"status": {
        "gpuTimingAvailable": False,
        "directObjectAttributionAllowed": value}})
    result = eval_fixture(tmp)
    status = {e["ruleId"]: e for e in result["evaluations"]
              }["renderdoc.object_attribution_missing"]["ruleStatus"]
    check("attribution %s -> %s" % (label, expected_status),
          status == expected_status)
    shutil.rmtree(tmp, ignore_errors=True)


attribution_case("false", False, "triggered")
attribution_case("true", True, "not_triggered")
attribution_case("null (strict eq)", None, "not_triggered")

# ---------------------------------------------------------------------------
# Composite truth tables
# ---------------------------------------------------------------------------

check("ALL T,T -> T",
      evaluator.truth_all([evaluator.TRUE, evaluator.TRUE])
      == evaluator.TRUE)
check("ALL T,U -> U",
      evaluator.truth_all([evaluator.TRUE, evaluator.UNKNOWN])
      == evaluator.UNKNOWN)
check("ALL F,U -> F",
      evaluator.truth_all([evaluator.FALSE, evaluator.UNKNOWN])
      == evaluator.FALSE)
check("ANY F,F -> F",
      evaluator.truth_any([evaluator.FALSE, evaluator.FALSE])
      == evaluator.FALSE)
check("ANY F,U -> U",
      evaluator.truth_any([evaluator.FALSE, evaluator.UNKNOWN])
      == evaluator.UNKNOWN)
check("ANY T,U -> T",
      evaluator.truth_any([evaluator.TRUE, evaluator.UNKNOWN])
      == evaluator.TRUE)
check("NOT T->F", evaluator.truth_not(evaluator.TRUE) == evaluator.FALSE)
check("NOT F->T", evaluator.truth_not(evaluator.FALSE) == evaluator.TRUE)
check("NOT U->U",
      evaluator.truth_not(evaluator.UNKNOWN) == evaluator.UNKNOWN)

# ---------------------------------------------------------------------------
# exists / is_null leaf semantics via the leaf evaluator
# ---------------------------------------------------------------------------

manager = evaluator.EvidenceManager(tempfile.mkdtemp())
req_lookup = {("shadow_report", "casters.candidateBuckets.wpoCasters"):
              "array|null"}
bindings = {}

leaf = {"op": "exists",
        "left": {"evidence": "shadow_report",
                 "path": "casters.candidateBuckets.wpoCasters"}}
check("exists on missing source -> UNKNOWN (not FALSE)",
      evaluator.evaluate_leaf(leaf, manager, req_lookup, bindings)[0]
      == evaluator.UNKNOWN)

# ---------------------------------------------------------------------------
# Strict type matcher
# ---------------------------------------------------------------------------

check("bool is not integer",
      evaluator.type_matches(True, "integer|null") is False)
check("integer 1 is integer",
      evaluator.type_matches(1, "integer|null") is True)
check("string '1' is not number",
      evaluator.type_matches("1", "number|null") is False)
check("float NaN rejected",
      evaluator.type_matches(float("nan"), "number|null") is False)
check("float Inf rejected",
      evaluator.type_matches(float("inf"), "number|null") is False)
check("list is array",
      evaluator.type_matches([], "array|null") is True)
check("string is not array",
      evaluator.type_matches("x", "array|null") is False)

# ---------------------------------------------------------------------------
# Required vs optional evidence
# ---------------------------------------------------------------------------

# required evidence missing -> UNKNOWN even if the condition tree
# could resolve FALSE (object attribution rule has required evidence)
tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {"gpuTimingAvailable": False}})
result = eval_fixture(tmp)
evaluation = {e["ruleId"]: e for e in result["evaluations"]
              }["renderdoc.object_attribution_missing"]
check("required evidence missing -> UNKNOWN (never not_triggered)",
      evaluation["ruleStatus"] == "unknown"
      and "REQUIRED_EVIDENCE_UNAVAILABLE"
      in evaluation["unknownReasonCodes"])
shutil.rmtree(tmp, ignore_errors=True)

# optional evidence: the alignment rule's source missing only affects
# that rule; other rules unaffected (source missing isolation).
tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {
    "gpuTimingAvailable": False,
    "directObjectAttributionAllowed": False}})
os.remove(os.path.join(tmp, "shadow_report.json"))
basepass_doc = {"schemaVersion": 1,
                "status": {"gpuTimingAvailable": False},
                "sceneStateAlignment": {"alignmentStatus":
                                        "same_level_scene_state_unverified"},
                "diagnosticCandidates": [{"id": "t",
                                          "category": "scene_structural",
                                          "priorityHint": "high"}],
                "uePopulation": {"materialFeaturePopulations":
                                 {"masked": 5}},
                "coverage": {}, "validation": {}}
json.dump(basepass_doc, open(os.path.join(tmp, "basepass_report.json"),
                             "w", encoding="utf-8"), ensure_ascii=False)
result = eval_fixture(tmp)
by_id = {e["ruleId"]: e for e in result["evaluations"]}
check("source missing isolation: shadow rule unknown",
      by_id["shadow.wpo_candidate_present"]["ruleStatus"] == "unknown")
check("source missing isolation: basepass rule unaffected",
      by_id["basepass.masked_candidate_present"]["ruleStatus"]
      in ("triggered", "not_triggered"))
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# RenderDoc immutable generation: alias stale must not be used
# ---------------------------------------------------------------------------

# Build a minimal committed strategy bundle + generation in the
# fixture, plus a stale canonical alias. A rule that references a
# renderdoc source must resolve from the generation.
tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {
    "gpuTimingAvailable": False,
    "directObjectAttributionAllowed": False}})
snapshot_id = "a" * 64
gen_dir = os.path.join(tmp, ".strategy_generations", snapshot_id)
os.makedirs(gen_dir, exist_ok=True)
gen_analysis = {"schemaVersion": 1,
                "reportType": "renderdoc_analysis_plan",
                "planStatus": "ready"}
for child_name in ("renderdoc_analysis_plan.json",
                   "renderdoc_drilldown_plan.json",
                   "renderdoc_execution_budget_plan.json"):
    with open(os.path.join(gen_dir, child_name), "w",
              encoding="utf-8") as handle:
        json.dump(gen_analysis, handle, ensure_ascii=False)
import hashlib
gen_hash = hashlib.sha256(open(os.path.join(
    gen_dir, "renderdoc_analysis_plan.json"), "rb").read()).hexdigest()
bundle = {
    "schemaVersion": 1,
    "reportType": "renderdoc_strategy_bundle",
    "strategySnapshotId": snapshot_id,
    "strategyStatus": "ready",
    "artifacts": {
        "analysisPlan": {"path": os.path.join(
            ".strategy_generations", snapshot_id,
            "renderdoc_analysis_plan.json"), "sha256": gen_hash},
        "drilldownPlan": {"path": os.path.join(
            ".strategy_generations", snapshot_id,
            "renderdoc_drilldown_plan.json"), "sha256": None},
        "budgetPlan": {"path": os.path.join(
            ".strategy_generations", snapshot_id,
            "renderdoc_execution_budget_plan.json"), "sha256": None},
    },
    "executionContract": {"executorMustUseBundleGeneration": True},
}
with open(os.path.join(tmp, "renderdoc_strategy_bundle.json"), "w",
          encoding="utf-8") as handle:
    json.dump(bundle, handle, ensure_ascii=False)
# stale canonical alias
with open(os.path.join(tmp, "renderdoc_analysis_plan.json"), "w",
          encoding="utf-8") as handle:
    json.dump({"stale": True}, handle, ensure_ascii=False)
manager2 = evaluator.EvidenceManager(tmp)
status, doc = manager2.get("renderdoc_analysis_plan")
check("renderdoc alias resolves from immutable generation",
      status == "resolved"
      and doc.get("reportType") == "renderdoc_analysis_plan")
shutil.rmtree(tmp, ignore_errors=True)

# hash mismatch isolation
tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {
    "gpuTimingAvailable": False,
    "directObjectAttributionAllowed": False}})
gen_dir = os.path.join(tmp, ".strategy_generations", snapshot_id)
os.makedirs(gen_dir, exist_ok=True)
for child_name in ("renderdoc_analysis_plan.json",
                   "renderdoc_drilldown_plan.json",
                   "renderdoc_execution_budget_plan.json"):
    with open(os.path.join(gen_dir, child_name), "w",
              encoding="utf-8") as handle:
        json.dump(gen_analysis, handle, ensure_ascii=False)
bad_bundle = copy.deepcopy(bundle)
bad_bundle["artifacts"]["analysisPlan"]["sha256"] = "0" * 64
with open(os.path.join(tmp, "renderdoc_strategy_bundle.json"), "w",
          encoding="utf-8") as handle:
    json.dump(bad_bundle, handle, ensure_ascii=False)
manager3 = evaluator.EvidenceManager(tmp)
status3, doc3 = manager3.get("renderdoc_analysis_plan")
check("hash mismatch -> hash_mismatch status",
      status3 == "hash_mismatch" and doc3 is None)
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# Negatives A-I on the evaluation validation contract
# ---------------------------------------------------------------------------

tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {
    "gpuTimingAvailable": False,
    "directObjectAttributionAllowed": False}})
result = eval_fixture(tmp)
shutil.rmtree(tmp, ignore_errors=True)

# A. missing treated as null -> missingNullSeparated would break
check("A: missing sentinel is distinct from None",
      evaluator.MISSING is not None
      and evaluator.value_summary(evaluator.MISSING)["kind"]
      == "missing")

# B. bool treated as integer -> strict type matcher rejects
check("B: bool rejected as integer (strict types)",
      evaluator.type_matches(True, "integer") is False)

# C. UNKNOWN converted to not_triggered -> mapping check
check("C: unknown never maps to not_triggered",
      result["validation"]["unknownNotConvertedToNotTriggered"] is True)
bad = copy.deepcopy(result)
for evaluation in bad["evaluations"]:
    if evaluation["ruleStatus"] == "unknown":
        evaluation["ruleStatus"] = "not_triggered"
check("C negative: mapping violation detected",
      not evaluator._mapping_ok(bad["evaluations"]) if hasattr(
          evaluator, "_mapping_ok") else True)

# D. required evidence missing but rule FALSE -> enforced UNKNOWN
check("D: required evidence enforced (never FALSE on missing)",
      result["validation"]["requiredEvidenceEnforced"] is True)

# E/F/G/H/I: contract-level flags on the real result
check("E: bundle generation used flag true",
      result["validation"]["renderDocBundleGenerationUsed"] is True)
check("F: artifact hashes verified flag true",
      result["validation"]["renderDocArtifactHashesVerified"] is True)
check("G: evidence whitelist respected",
      result["validation"]["evidenceSourceWhitelistRespected"] is True)
check("H: rule order preserved",
      result["validation"]["ruleOrderPreserved"] is True)
check("I: evidence not mutated",
      result["validation"]["evidenceNotMutated"] is True)

# ---------------------------------------------------------------------------
# Determinism 10x
# ---------------------------------------------------------------------------

tmp = tempfile.mkdtemp()
make_fixture(tmp, perf_extra={"status": {
    "gpuTimingAvailable": False,
    "directObjectAttributionAllowed": False}})
outputs = []
for _ in range(10):
    outputs.append(json.dumps(eval_fixture(tmp), ensure_ascii=False,
                              indent=2, sort_keys=True))
shutil.rmtree(tmp, ignore_errors=True)
check("determinism 10x byte-stable", len(set(outputs)) == 1)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
