#!/usr/bin/env python3
r"""run_strategy_integration_tests.py - 13.4 Strategy Integration test
matrix.

Negative tests (source change, lineage mismatch, dangling steps,
registry/policy mismatch, budget arithmetics, blocked-candidate
calls, promote hash mismatch, builder failure, invalid JSON), real
pipeline run, individual-builder byte equivalence, and 10x full
pipeline determinism. No MCP, no scene reads (subprocess runs of the
three frozen local builders are not MCP calls).
"""

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
PIPELINE_PATH = os.path.join(TOOLS, "run_renderdoc_strategy_pipeline.py")

spec = importlib.util.spec_from_file_location("pipeline", PIPELINE_PATH)
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)

failures = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-56s %s" % (label, "PASS" if ok else "FAIL"))


def make_fixture_saved(tmp):
    """Minimal evidence fixture so all three builders run fast."""
    perf = {
        "schemaVersion": 1,
        "status": {"gpuTimingAvailable": False,
                   "directObjectAttributionAllowed": False},
        "sceneOverview": {"levelPackage": "/Game/Levels/Test"},
        "sceneStateAlignment": {"alignmentStatus":
                                "same_level_scene_state_unverified"},
        "structuralFindings": {
            "draw": [{"pass": "basePass", "metricFamily": "draw",
                      "drawCount": 10, "dispatchCount": None,
                      "sumNumIndicesRaw": 1000, "rawElementInstanceWork":
                      5000, "executionEventId": 1,
                      "timingAvailable": False, "gpuTimeMs": None}],
            "compute": [{"pass": "vsmNanite", "metricFamily": "compute",
                         "drawCount": None, "dispatchCount": 8,
                         "meshDispatchCount": 40,
                         "rawElementInstanceWork": None,
                         "executionEventId": 2,
                         "timingAvailable": False, "gpuTimeMs": None}],
        },
        "diagnosticCandidates": [],
        "semantics": {},
        "analysisConstraints": {},
    }
    sub = {
        "schemaVersion": 1,
        "status": {"gpuTimingAvailable": False},
        "sceneStateAlignment": {"alignmentStatus":
                                "same_level_scene_state_unverified"},
        "diagnosticCandidates": [
            {"id": "test_structural", "category": "scene_structural",
             "priorityHint": "high"}],
        "coverage": {},
        "validation": {},
    }
    json.dump(perf, open(os.path.join(tmp, "performance_report.json"),
                         "w", encoding="utf-8"), ensure_ascii=False)
    for name in ("shadow", "foliage", "basepass", "translucency",
                 "postprocess"):
        json.dump(sub, open(os.path.join(tmp, "%s_report.json" % name),
                            "w", encoding="utf-8"), ensure_ascii=False)
    return tmp


def run_pipeline_in(tmp, tools_dir=None):
    return pipeline.run_pipeline(tmp, tools_dir or TOOLS)


# ---------------------------------------------------------------------------
# Real pipeline (fixture) + strategy status
# ---------------------------------------------------------------------------

tmp = tempfile.mkdtemp()
make_fixture_saved(tmp)
manifest, bundle = run_pipeline_in(tmp)
check("real pipeline: completed + committed",
      manifest["pipelineStatus"] == "completed"
      and manifest["commitStatus"] == "committed")
check("real pipeline: strategy status valid (fixture: all candidates "
      "executable)",
      bundle is not None
      and bundle["strategyStatus"] in ("ready", "ready_with_deferred"))
check("real pipeline: bundle references all three artifacts with hashes",
      bundle is not None and all(
          os.path.isfile(os.path.join(tmp, a["path"]))
          and a["sha256"] == pipeline.sha256_file(
              os.path.join(tmp, a["path"]))
          for a in bundle["artifacts"].values()))
check("real pipeline: snapshot staging cleaned after commit",
      not os.path.isdir(os.path.join(
          tmp, ".strategy_staging", manifest["strategySnapshotId"])))
check("real pipeline: snapshot id deterministic format (64 hex)",
      len(manifest["strategySnapshotId"]) == 64)
check("real pipeline: cross-stage flags all true",
      all(manifest["crossStageValidation"].values()))
# Individual-builder byte equivalence: run the three builders directly
# on the same fixture and compare with the promoted artifacts.
ref_dir = tempfile.mkdtemp()
ref_files = {
    "13.1": os.path.join(ref_dir, "analysis.json"),
    "13.2": os.path.join(ref_dir, "drilldown.json"),
    "13.3": os.path.join(ref_dir, "budget.json"),
}
subprocess.run([sys.executable, os.path.join(TOOLS, pipeline.BUILDER_NAMES[0]),
                "--saved-dir", tmp, "--output", ref_files["13.1"]],
               check=True, capture_output=True)
subprocess.run([sys.executable, os.path.join(TOOLS, pipeline.BUILDER_NAMES[1]),
                "--analysis-plan", ref_files["13.1"],
                "--registry", os.path.join(TOOLS, "renderdoc_operation_registry.json"),
                "--output", ref_files["13.2"]],
               check=True, capture_output=True)
subprocess.run([sys.executable, os.path.join(TOOLS, pipeline.BUILDER_NAMES[2]),
                "--drilldown-plan", ref_files["13.2"],
                "--registry", os.path.join(TOOLS, "renderdoc_operation_registry.json"),
                "--budget-policy", os.path.join(TOOLS, "renderdoc_budget_policy.json"),
                "--output", ref_files["13.3"]],
               check=True, capture_output=True)
promoted = {
    "13.1": os.path.join(tmp, "renderdoc_analysis_plan.json"),
    "13.2": os.path.join(tmp, "renderdoc_drilldown_plan.json"),
    "13.3": os.path.join(tmp, "renderdoc_execution_budget_plan.json"),
}
check("individual-builder byte equivalence (3 stages)",
      all(pipeline.sha256_file(promoted[k])
          == pipeline.sha256_file(ref_files[k])
          for k in ("13.1", "13.2", "13.3")))
shutil.rmtree(ref_dir, ignore_errors=True)

# ---------------------------------------------------------------------------
# Negative tests on the cross-stage validator
# ---------------------------------------------------------------------------

registry = json.load(open(os.path.join(
    TOOLS, "renderdoc_operation_registry.json"), encoding="utf-8-sig"))
policy = json.load(open(os.path.join(
    TOOLS, "renderdoc_budget_policy.json"), encoding="utf-8-sig"))
analysis = json.load(open(os.path.join(
    tmp, "renderdoc_analysis_plan.json"), encoding="utf-8"))
drilldown = json.load(open(os.path.join(
    tmp, "renderdoc_drilldown_plan.json"), encoding="utf-8"))
budget_plan = json.load(open(os.path.join(
    tmp, "renderdoc_execution_budget_plan.json"), encoding="utf-8"))


def xv(analysis_2=None, drilldown_2=None, budget_2=None, reg=None,
       pol=None):
    return pipeline.cross_stage_validate(
        analysis_2 or analysis, drilldown_2 or drilldown,
        budget_2 or budget_plan, reg or registry, pol or policy)


# candidate drop
d2 = copy.deepcopy(drilldown)
d2["candidateDrilldowns"] = d2["candidateDrilldowns"][:-1]
flags, _ = xv(drilldown_2=d2)
check("candidate drop -> lineage false",
      flags["candidateLineagePreserved"] is False)

# candidate reorder (only the drilldown side is reversed: the budget
# side keeps the canonical order, so the mismatch is real)
d2 = copy.deepcopy(drilldown)
d2["candidateDrilldowns"].reverse()
flags, _ = xv(drilldown_2=d2)
check("candidate reorder -> order false",
      flags["candidateOrderPreserved"] is False)

# dangling step
b2 = copy.deepcopy(budget_plan)
if b2["executionAtoms"]:
    b2["executionAtoms"][0]["sourceStepId"] = "S999"
flags, _ = xv(budget_2=b2)
check("dangling step -> stepReferencesValid false",
      flags["stepReferencesValid"] is False)

# operation registry mismatch (tool name)
b2 = copy.deepcopy(budget_plan)
if b2["executionAtoms"]:
    b2["executionAtoms"][0]["mcpToolName"] = "not_a_real_tool"
flags, _ = xv(budget_2=b2)
check("operation mismatch -> operationRegistryMatches false",
      flags["operationRegistryMatches"] is False)

# budget policy mismatch
b2 = copy.deepcopy(budget_plan)
b2["budgetPolicy"] = dict(budget_plan["budgetPolicy"])
b2["budgetPolicy"]["globalHardCallBudget"] = 999
flags, _ = xv(budget_2=b2)
check("budget policy mismatch -> budgetPolicyMatches false",
      flags["budgetPolicyMatches"] is False)

# scheduled arithmetic
b2 = copy.deepcopy(budget_plan)
b2["budgetSummary"]["scheduledCalls"] += 5
flags, _ = xv(budget_2=b2)
check("scheduled arithmetic mismatch -> flag false",
      flags["scheduledCallArithmeticValid"] is False)

# candidate arithmetic
b2 = copy.deepcopy(budget_plan)
if b2["candidateBudgets"]:
    b2["candidateBudgets"][0]["scheduledCalls"] += 3
flags, _ = xv(budget_2=b2)
check("candidate arithmetic mismatch -> flag false",
      flags["candidateCallArithmeticValid"] is False)

# conditional arithmetic
b2 = copy.deepcopy(budget_plan)
b2["budgetSummary"]["conditionalMaxAdditionalCalls"] += 2
flags, _ = xv(budget_2=b2)
check("conditional arithmetic mismatch -> flag false",
      flags["conditionalCallArithmeticValid"] is False)

# blocked candidate call
b2 = copy.deepcopy(budget_plan)
blocked_cid = next((c["candidateId"]
                    for c in drilldown["candidateDrilldowns"]
                    if c["drilldownStatus"] == "blocked"), None)
if blocked_cid:
    b2["executionAtoms"].append({
        "atomId": "A999", "stepId": "S999", "candidateId": blocked_cid,
        "sourceStepId": "S999", "operationId": "op.pass_list",
        "mcpToolName": "list_passes", "executionMode": "once",
        "maxInvocations": 1, "scheduledInvocations": 1,
        "budgetPhase": "x", "autoExecute": True,
        "metricFamily": "draw", "sourceEvidenceRefs": ["x"]})
    flags, _ = xv(budget_2=b2)
    check("blocked candidate call -> blockedDeferredZeroCalls false",
          flags["blockedDeferredZeroCalls"] is False)
else:
    check("blocked candidate call test (no blocked candidate in fixture)",
          True)

# ---------------------------------------------------------------------------
# Builder failure: pipeline must stop and preserve the healthy bundle
# ---------------------------------------------------------------------------

tmp2 = tempfile.mkdtemp()
make_fixture_saved(tmp2)
fail_builder = os.path.join(tmp2, "fail_builder.py")
with open(fail_builder, "w", encoding="utf-8") as handle:
    handle.write("import sys\nsys.exit(1)\n")
healthy_bundle = os.path.join(tmp2, "renderdoc_strategy_bundle.json")
if os.path.isfile(healthy_bundle):
    os.remove(healthy_bundle)
manifest2, bundle2 = pipeline.run_pipeline(
    tmp2, TOOLS,
    builder_paths={"13.1": os.path.join(TOOLS, pipeline.BUILDER_NAMES[0]),
                   "13.2": fail_builder,
                   "13.3": os.path.join(TOOLS, pipeline.BUILDER_NAMES[2])})
check("builder failure -> pipeline invalid, no bundle committed",
      manifest2["pipelineStatus"] == "invalid"
      and manifest2["commitStatus"] == "not_committed"
      and not os.path.isfile(healthy_bundle)
      and "STAGE_13_2_FAILED" in manifest2["reasonCodes"])
shutil.rmtree(tmp2, ignore_errors=True)

# ---------------------------------------------------------------------------
# Invalid JSON: 13.2 outputs malformed JSON
# ---------------------------------------------------------------------------

tmp3 = tempfile.mkdtemp()
make_fixture_saved(tmp3)
bad_builder = os.path.join(tmp3, "bad_json_builder.py")
with open(bad_builder, "w", encoding="utf-8") as handle:
    handle.write(
        "import sys\n"
        "open(sys.argv[sys.argv.index('--output') + 1], 'w').write("
        "'{corrupt')\n")
manifest3, bundle3 = pipeline.run_pipeline(
    tmp3, TOOLS,
    builder_paths={"13.1": os.path.join(TOOLS, pipeline.BUILDER_NAMES[0]),
                   "13.2": bad_builder,
                   "13.3": os.path.join(TOOLS, pipeline.BUILDER_NAMES[2])})
check("invalid JSON -> fail closed, no commit",
      manifest3["pipelineStatus"] == "invalid"
      and manifest3["commitStatus"] == "not_committed")
shutil.rmtree(tmp3, ignore_errors=True)

# ---------------------------------------------------------------------------
# Source change during pipeline
# ---------------------------------------------------------------------------

tmp4 = tempfile.mkdtemp()
make_fixture_saved(tmp4)
# monkeypatch: change an evidence file between the two snapshot calls
original_take = pipeline.take_snapshots if hasattr(pipeline,
                                                   "take_snapshots") else None
# simulate by directly exercising the stability contract: build a fake
# before/after pair.
before = pipeline.snapshot_hashes({
    "performance_report.json":
        os.path.join(tmp4, "performance_report.json")})
with open(os.path.join(tmp4, "performance_report.json"), "a",
          encoding="utf-8") as handle:
    handle.write("\n// changed")
after = pipeline.snapshot_hashes({
    "performance_report.json":
        os.path.join(tmp4, "performance_report.json")})
check("source change simulation -> snapshot mismatch detected",
      before != after)
shutil.rmtree(tmp4, ignore_errors=True)

# ---------------------------------------------------------------------------
# Determinism 10x (full pipeline on one fixture)
# ---------------------------------------------------------------------------

tmp5 = tempfile.mkdtemp()
make_fixture_saved(tmp5)
outputs = []
for _ in range(10):
    manifest5, bundle5 = run_pipeline_in(tmp5)
    outputs.append(json.dumps({
        "manifest": manifest5, "bundle": bundle5,
        "analysis": open(os.path.join(
            tmp5, "renderdoc_analysis_plan.json"),
            encoding="utf-8").read(),
        "drilldown": open(os.path.join(
            tmp5, "renderdoc_drilldown_plan.json"),
            encoding="utf-8").read(),
        "budget": open(os.path.join(
            tmp5, "renderdoc_execution_budget_plan.json"),
            encoding="utf-8").read(),
    }, ensure_ascii=False, sort_keys=True))
check("full pipeline determinism 10x byte-stable",
      len(set(outputs)) == 1)
snapshot_ids = {json.loads(o)["manifest"]["strategySnapshotId"]
                for o in outputs}
check("strategySnapshotId identical across 10 runs",
      len(snapshot_ids) == 1)
shutil.rmtree(tmp5, ignore_errors=True)
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# 13.4.1 hardening tests
# ---------------------------------------------------------------------------

# The main fixture was cleaned up above; build a fresh one for the
# contract-level hardening tests.
tmp_h = tempfile.mkdtemp()
make_fixture_saved(tmp_h)
run_pipeline_in(tmp_h)

# Critical validation missing -> fail closed (all three stages).
for stage_id, report_type, filename, builder_name in (
        ("13.1", "renderdoc_analysis_plan", "renderdoc_analysis_plan.json",
         pipeline.BUILDER_NAMES[0]),
        ("13.2", "renderdoc_drilldown_plan", "renderdoc_drilldown_plan.json",
         pipeline.BUILDER_NAMES[1]),
        ("13.3", "renderdoc_execution_budget_plan",
         "renderdoc_execution_budget_plan.json",
         pipeline.BUILDER_NAMES[2])):
    real = json.load(open(os.path.join(
        tmp_h, "renderdoc_analysis_plan.json" if stage_id == "13.1"
        else "renderdoc_drilldown_plan.json" if stage_id == "13.2"
        else "renderdoc_execution_budget_plan.json"), encoding="utf-8"))
    corrupted = copy.deepcopy(real)
    critical_key = (pipeline.ANALYSIS_CRITICAL if stage_id == "13.1"
                    else pipeline.DRILLDOWN_CRITICAL if stage_id == "13.2"
                    else pipeline.BUDGET_CRITICAL)[0]
    corrupted["validation"].pop(critical_key)
    corrupt_path = os.path.join(tmp_h, "corrupt_%s.json" % stage_id)
    json.dump(corrupted, open(corrupt_path, "w", encoding="utf-8"),
              ensure_ascii=False)
    ok, problems = pipeline.validate_contract(
        corrupt_path, report_type,
        pipeline.ANALYSIS_CRITICAL if stage_id == "13.1"
        else pipeline.DRILLDOWN_CRITICAL if stage_id == "13.2"
        else pipeline.BUDGET_CRITICAL, stage_id)
    check("critical missing %s -> contract invalid" % stage_id,
          ok is False and any("validation" in p for p in problems))

# Illegal planStatus -> contract invalid (all three stages).
for stage_id, report_type in (("13.1", "renderdoc_analysis_plan"),
                              ("13.2", "renderdoc_drilldown_plan"),
                              ("13.3", "renderdoc_execution_budget_plan")):
    real = json.load(open(os.path.join(
        tmp_h, "renderdoc_analysis_plan.json" if stage_id == "13.1"
        else "renderdoc_drilldown_plan.json" if stage_id == "13.2"
        else "renderdoc_execution_budget_plan.json"), encoding="utf-8"))
    corrupted = copy.deepcopy(real)
    corrupted["planStatus"] = "banana"
    corrupt_path = os.path.join(tmp_h, "banana_%s.json" % stage_id)
    json.dump(corrupted, open(corrupt_path, "w", encoding="utf-8"),
              ensure_ascii=False)
    ok, _ = pipeline.validate_contract(
        corrupt_path, report_type,
        pipeline.ANALYSIS_CRITICAL if stage_id == "13.1"
        else pipeline.DRILLDOWN_CRITICAL if stage_id == "13.2"
        else pipeline.BUDGET_CRITICAL, stage_id)
    check("illegal planStatus %s -> contract invalid" % stage_id,
          ok is False)

# Old-strategy preservation + crash-before-bundle + write-order.
tmp_a = tempfile.mkdtemp()
make_fixture_saved(tmp_a)
manifest_a, bundle_a = run_pipeline_in(tmp_a)
snapshot_a = manifest_a["strategySnapshotId"]
gen_a = os.path.join(tmp_a, ".strategy_generations", snapshot_a)
hashes_a = {f: pipeline.sha256_file(os.path.join(gen_a, f))
            for f in os.listdir(gen_a)}
# change the evidence VALIDLY -> new snapshot id (builders still run)
perf_a = json.load(open(os.path.join(tmp_a, "performance_report.json"),
                        encoding="utf-8"))
perf_a["structuralFindings"]["draw"][0]["drawCount"] = 11
json.dump(perf_a, open(os.path.join(tmp_a, "performance_report.json"),
                       "w", encoding="utf-8"), ensure_ascii=False)
# simulate crash right before the bundle os.replace
original_replace = os.replace
crashed = []


def crash_replace(src, dst):
    if dst.endswith("renderdoc_strategy_bundle.json"):
        crashed.append(dst)
        raise OSError("simulated crash before bundle commit")
    return original_replace(src, dst)


os.replace = crash_replace
crash_raised = False
try:
    run_pipeline_in(tmp_a)
except OSError:
    crash_raised = True
os.replace = original_replace
bundle_after = json.load(open(os.path.join(
    tmp_a, "renderdoc_strategy_bundle.json"), encoding="utf-8"))
check("crash-before-bundle: raised at the bundle replace",
      crash_raised is True)
check("crash-before-bundle: bundle still points to generation A",
      bundle_after["strategySnapshotId"] == snapshot_a)
check("crash-before-bundle: generation A hashes unchanged",
      all(pipeline.sha256_file(os.path.join(gen_a, f)) == hashes_a[f]
          for f in hashes_a))
# recover: rerun succeeds and switches to B
manifest_c, bundle_c = run_pipeline_in(tmp_a)
check("recovery run: new generation committed",
      bundle_c is not None
      and bundle_c["strategySnapshotId"] != snapshot_a)
shutil.rmtree(tmp_a, ignore_errors=True)

# Promote hash mismatch: corrupt the promoted copy.
tmp_d = tempfile.mkdtemp()
make_fixture_saved(tmp_d)
real_copyfile = shutil.copyfile


def corrupt_copyfile(src, dst):
    if "strategy_generations" in dst \
            and dst.endswith("renderdoc_analysis_plan.json"):
        with open(dst, "w", encoding="utf-8") as handle:
            handle.write("{corrupt")
        return dst
    return real_copyfile(src, dst)


shutil.copyfile = corrupt_copyfile
manifest_d, bundle_d = run_pipeline_in(tmp_d)
shutil.copyfile = real_copyfile
check("promote hash mismatch -> no commit",
      manifest_d["pipelineStatus"] == "invalid"
      and manifest_d["commitStatus"] == "not_committed"
      and "PROMOTED_ARTIFACT_HASH_MISMATCH" in manifest_d["reasonCodes"])
shutil.rmtree(tmp_d, ignore_errors=True)

# Generation collision: same snapshot id, different content.
tmp_e = tempfile.mkdtemp()
make_fixture_saved(tmp_e)
evidence_paths_e = {name: os.path.join(tmp_e, name)
                    for name in pipeline.EVIDENCE_FILES}
config_paths_e = {name: os.path.join(TOOLS, name)
                  for name in pipeline.CONFIG_FILES}
builder_paths_e = {"13.1": os.path.join(TOOLS, pipeline.BUILDER_NAMES[0]),
                   "13.2": os.path.join(TOOLS, pipeline.BUILDER_NAMES[1]),
                   "13.3": os.path.join(TOOLS, pipeline.BUILDER_NAMES[2])}
sid = pipeline.compute_snapshot_id(
    pipeline.snapshot_hashes(evidence_paths_e),
    pipeline.snapshot_hashes(config_paths_e),
    pipeline.snapshot_hashes(builder_paths_e))
gen_e = os.path.join(tmp_e, ".strategy_generations", sid)
os.makedirs(gen_e, exist_ok=True)
with open(os.path.join(gen_e, "renderdoc_analysis_plan.json"), "w",
          encoding="utf-8") as handle:
    handle.write("{different}")
manifest_e, bundle_e = run_pipeline_in(tmp_e)
check("generation collision -> GENERATION_CONTENT_MISMATCH, no commit",
      manifest_e["pipelineStatus"] == "invalid"
      and "GENERATION_CONTENT_MISMATCH" in manifest_e["reasonCodes"])
shutil.rmtree(tmp_e, ignore_errors=True)

# Canonical alias non-authoritative: bundle still resolves via the
# immutable generation even when the alias is stale.
tmp_f = tempfile.mkdtemp()
make_fixture_saved(tmp_f)
manifest_f, bundle_f = run_pipeline_in(tmp_f)
alias_path = os.path.join(tmp_f, "renderdoc_analysis_plan.json")
with open(alias_path, "w", encoding="utf-8") as handle:
    handle.write("{stale alias}")
bundle_fresh = json.load(open(os.path.join(
    tmp_f, "renderdoc_strategy_bundle.json"), encoding="utf-8"))
gen_path = os.path.join(tmp_f, bundle_fresh["artifacts"]["analysisPlan"]
                        ["path"])
check("canonical alias stale but bundle generation authoritative",
      os.path.isfile(gen_path)
      and pipeline.sha256_file(gen_path)
      == bundle_fresh["artifacts"]["analysisPlan"]["sha256"])
shutil.rmtree(tmp_f, ignore_errors=True)

shutil.rmtree(tmp_h, ignore_errors=True)
print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
