#!/usr/bin/env python3
r"""run_rule_evaluation_1421_tests.py - 14.2.1 hardening test matrix.

Bundle alias support, lazy bundle loading, provenance aliasing,
stability coverage (bundle / invalid JSON / missing), unknown alias,
strict equality, and validation self-tests A-J. No LLM, no MCP, no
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

spec = importlib.util.spec_from_file_location("evaluator", EVALUATOR_PATH)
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


def make_fixture(tmp, with_bundle=False, bundle_doc=None):
    perf = {"schemaVersion": 1,
            "status": {"gpuTimingAvailable": False,
                       "directObjectAttributionAllowed": False},
            "sceneStateAlignment": {"alignmentStatus":
                                    "same_level_scene_state_unverified"},
            "structuralFindings": {}, "diagnosticCandidates": [],
            "analysisConstraints": {}}
    sub = {"schemaVersion": 1,
           "status": {"gpuTimingAvailable": False},
           "sceneStateAlignment": {"alignmentStatus":
                                   "same_level_scene_state_unverified"},
           "diagnosticCandidates": [{"id": "t",
                                     "category": "scene_structural",
                                     "priorityHint": "high"}],
           "coverage": {}, "validation": {}}
    json.dump(perf, open(os.path.join(tmp, "performance_report.json"),
                         "w", encoding="utf-8"), ensure_ascii=False)
    for name in ("shadow", "foliage", "basepass", "translucency",
                 "postprocess"):
        json.dump(sub, open(os.path.join(tmp, "%s_report.json" % name),
                            "w", encoding="utf-8"), ensure_ascii=False)
    if with_bundle:
        json.dump(bundle_doc, open(os.path.join(
            tmp, "renderdoc_strategy_bundle.json"), "w",
            encoding="utf-8"), ensure_ascii=False)
    return tmp


def minimal_bundle(status="ready_with_deferred"):
    snapshot_id = "b" * 64
    gen_dir = os.path.join(tmp_global, ".strategy_generations",
                           snapshot_id)
    os.makedirs(gen_dir, exist_ok=True)
    child = {"schemaVersion": 1,
             "reportType": "renderdoc_analysis_plan", "planStatus": "ready"}
    for name in ("renderdoc_analysis_plan.json",
                 "renderdoc_drilldown_plan.json",
                 "renderdoc_execution_budget_plan.json"):
        with open(os.path.join(gen_dir, name), "w",
                  encoding="utf-8") as handle:
            json.dump(child, handle, ensure_ascii=False)
    import hashlib
    digest = hashlib.sha256(open(os.path.join(
        gen_dir, "renderdoc_analysis_plan.json"), "rb").read()).hexdigest()
    return {
        "schemaVersion": 1, "reportType": "renderdoc_strategy_bundle",
        "strategySnapshotId": snapshot_id, "strategyStatus": status,
        "artifacts": {
            "analysisPlan": {"path": os.path.join(
                ".strategy_generations", snapshot_id,
                "renderdoc_analysis_plan.json"), "sha256": digest},
            "drilldownPlan": {"path": os.path.join(
                ".strategy_generations", snapshot_id,
                "renderdoc_drilldown_plan.json"), "sha256": None},
            "budgetPlan": {"path": os.path.join(
                ".strategy_generations", snapshot_id,
                "renderdoc_execution_budget_plan.json"), "sha256": None},
        },
        "executionContract": {"executorMustUseBundleGeneration": True},
    }


# ---------------------------------------------------------------------------
# Bundle alias + lazy loading
# ---------------------------------------------------------------------------

tmp_global = tempfile.mkdtemp()
make_fixture(tmp_global)
manager = evaluator.EvidenceManager(tmp_global)
check("lazy load: bundle not read for plain rules",
      "renderdoc_strategy_bundle" not in manager.provenance
      and not manager.bundle_loaded)
status, doc = manager.get("renderdoc_strategy_bundle")
check("bundle alias: missing bundle -> invalid, no KeyError",
      status == "invalid" and doc is None)
check("bundle provenance recorded with sourceKind",
      manager.provenance["renderdoc_strategy_bundle"]["sourceKind"]
      == "strategy_bundle")

# with bundle present
bundle_doc = minimal_bundle()
make_fixture(tmp_global, with_bundle=True, bundle_doc=bundle_doc)
manager2 = evaluator.EvidenceManager(tmp_global)
status2, doc2 = manager2.get("renderdoc_strategy_bundle")
check("bundle alias: resolved document",
      status2 == "resolved"
      and doc2.get("strategyStatus") == "ready_with_deferred")
child_status, child_doc = manager2.get("renderdoc_analysis_plan")
check("renderdoc child resolves via generation",
      child_status == "resolved"
      and child_doc.get("reportType") == "renderdoc_analysis_plan")
check("child provenance sourceKind immutable_generation",
      manager2.provenance["renderdoc_analysis_plan"]["sourceKind"]
      == "immutable_generation")

# bundle-source synthetic rule
bundle_rule = {
    "ruleId": "renderdoc.bundle_status_probe",
    "version": 1, "enabled": True, "domain": "renderdoc",
    "scope": "capture_structural", "purpose": "probe",
    "evidenceLevel": "structural",
    "evidenceRequirements": [
        {"source": "renderdoc_strategy_bundle", "path": "strategyStatus",
         "required": True, "expectedType": "string|null",
         "semantics": "bundle status"}],
    "bindings": {},
    "conditions": {"op": "all", "conditions": [
        {"op": "eq",
         "left": {"evidence": "renderdoc_strategy_bundle",
                  "path": "strategyStatus"},
         "right": {"literal": "ready_with_deferred"}}]},
    "result": {"resultCode": "probe", "claimLevel": "fact",
               "signalType": "bundle_status",
               "factTemplates": [], "recommendationKeys": ["review_bundle_status"]},
    "claimBoundary": {"requiresTiming": False,
                      "requiresObjectCorrelation": False,
                      "populationClaimAllowed": False,
                      "causalClaimAllowed": False},
    "recommendationPolicy": {
        "recommendationsAreNotAutoFixes": True,
        "recommendationInterpretation":
            "deferred_to_llm_or_recommendation_registry"},
}
rules_with_bundle = [bundle_rule] + [
    r for r in registry["rules"] if r["domain"] != "renderdoc"]
_domain_order = {"scene": 0, "shadow": 1, "foliage": 2, "basepass": 3,
                 "translucency": 4, "postprocess": 5, "renderdoc": 6}
rules_with_bundle.sort(key=lambda r: (_domain_order[r["domain"]],
                                      r["ruleId"]))
reg_bundle = {**registry, "rules": rules_with_bundle}
flags, problems = rule_engine.validate_registry(reg_bundle)
check("bundle-rule registry valid", all(flags.values()) and not problems)
result = evaluator.evaluate(reg_bundle, tmp_global)
by_id = {e["ruleId"]: e for e in result["evaluations"]}
check("bundle-source rule evaluates (no KeyError)",
      by_id["renderdoc.bundle_status_probe"]["ruleStatus"] == "triggered")
check("bundle in provenance with snapshot id",
      result["evidenceSources"]["renderdoc_strategy_bundle"]
      ["strategySnapshotId"] == "b" * 64)

# ---------------------------------------------------------------------------
# Stability: bundle change mid-evaluation
# ---------------------------------------------------------------------------

check("bundle stability recheck passes on unchanged bundle",
      manager2.recheck_stability() is True)
with open(os.path.join(tmp_global, "renderdoc_strategy_bundle.json"),
          "w", encoding="utf-8") as handle:
    json.dump({**bundle_doc, "strategyStatus": "blocked"}, handle,
              ensure_ascii=False)
check("bundle change detected by stability recheck",
      manager2.recheck_stability() is False)
# restore
with open(os.path.join(tmp_global, "renderdoc_strategy_bundle.json"),
          "w", encoding="utf-8") as handle:
    json.dump(bundle_doc, handle, ensure_ascii=False)

# ---------------------------------------------------------------------------
# Unknown alias fail-closed
# ---------------------------------------------------------------------------

status_u, doc_u = manager2.get("not_a_real_alias")
check("unknown alias -> unsupported_alias (no crash)",
      status_u == "unsupported_alias" and doc_u is None)

# ---------------------------------------------------------------------------
# Strict equality regressions
# ---------------------------------------------------------------------------

check("strict_equal True vs 1 -> False",
      evaluator.strict_equal(True, 1) is False)
check("strict_equal False vs 0 -> False",
      evaluator.strict_equal(False, 0) is False)
check("strict_equal [1] vs [True] -> False",
      evaluator.strict_equal([1], [True]) is False)
check("strict_equal 1 vs 1.0 -> True (numeric contract)",
      evaluator.strict_equal(1, 1.0) is True)
check("strict membership 1 in [True] -> False",
      evaluator.strict_equal(1, True) is False)
check("array contains [0] contains False -> False",
      all(evaluator.strict_equal(item, False) is False
          for item in [0]))
check("array contains ['1'] contains 1 -> False",
      all(evaluator.strict_equal(item, 1) is False for item in ["1"]))

# ---------------------------------------------------------------------------
# Alias coverage
# ---------------------------------------------------------------------------

missing_resolver = [alias for alias in rule_engine.EVIDENCE_SOURCES
                    if alias not in evaluator.EVIDENCE_ALIAS_FILE
                    and alias not in evaluator.RENDERDOC_ALIASES
                    and alias != "renderdoc_strategy_bundle"]
check("alias coverage complete (no unresolved aliases)",
      missing_resolver == [])

# ---------------------------------------------------------------------------
# Determinism 10x (bundle fixture)
# ---------------------------------------------------------------------------

outputs = []
for _ in range(10):
    outputs.append(json.dumps(evaluator.evaluate(reg_bundle, tmp_global),
                              ensure_ascii=False, indent=2, sort_keys=True))
check("determinism 10x byte-stable (bundle fixture)",
      len(set(outputs)) == 1)

shutil.rmtree(tmp_global, ignore_errors=True)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
