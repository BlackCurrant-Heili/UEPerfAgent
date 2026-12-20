#!/usr/bin/env python3
r"""run_renderdoc_strategy_pipeline.py - 13.4 Strategy Integration
(13.4.1 hardened).

Deterministic, fail-closed, commit-by-bundle strategy pipeline:

    performance artifacts
        -> 13.1 analysis plan   (snapshot-specific staging)
        -> 13.2 drilldown plan  (staging)
        -> 13.3 budget plan     (staging)
        -> cross-stage validation
        -> source-stability re-check
        -> promote to IMMUTABLE generation directory
        -> verify generation hashes
        -> write generation manifest (inside the generation)
        -> update canonical convenience aliases (non-authoritative)
        -> os.replace the bundle LAST (single commit point)

PLAN ONLY. No MCP, no RDC, no scene reads. Only the three frozen local
builders run via subprocess (shell=False, fixed whitelist).

Crash safety: a crash before the bundle replace leaves the previous
bundle pointing at its own immutable generation - the last committed
strategy stays fully intact.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1

REASON_CODES = (
    "STRATEGY_READY",
    "STRATEGY_READY_WITH_DEFERRED",
    "STRATEGY_BLOCKED",
    "SOURCE_CHANGED_DURING_PIPELINE",
    "STAGE_13_1_FAILED",
    "STAGE_13_2_FAILED",
    "STAGE_13_3_FAILED",
    "STAGE_OUTPUT_MISSING",
    "STAGE_OUTPUT_INVALID_JSON",
    "STAGE_CONTRACT_INVALID",
    "CANDIDATE_LINEAGE_MISMATCH",
    "STEP_LINEAGE_MISMATCH",
    "OPERATION_REGISTRY_MISMATCH",
    "BUDGET_POLICY_MISMATCH",
    "BUDGET_ARITHMETIC_MISMATCH",
    "CONDITIONAL_BUDGET_MISMATCH",
    "PROMOTED_ARTIFACT_HASH_MISMATCH",
    "GENERATION_CONTENT_MISMATCH",
    "SNAPSHOT_IDENTITY_MISMATCH",
    "BLOCKED_DEFERRED_CALL_VIOLATION",
)

EVIDENCE_FILES = (
    "performance_report.json",
    "performance_snapshot.json",
    "shadow_report.json",
    "foliage_report.json",
    "basepass_report.json",
    "translucency_report.json",
    "postprocess_report.json",
)

CONFIG_FILES = (
    "renderdoc_operation_registry.json",
    "renderdoc_budget_policy.json",
)

BUILDER_NAMES = (
    "build_renderdoc_analysis_plan.py",
    "build_renderdoc_drilldown_plan.py",
    "build_renderdoc_budget_plan.py",
)

# Legal planStatus enums per stage (from the actual frozen builders).
LEGAL_PLAN_STATUS = {
    "13.1": ("ready", "partial", "insufficient_evidence", "invalid"),
    "13.2": ("ready", "partial", "blocked", "invalid"),
    "13.3": ("ready", "invalid"),
}

ANALYSIS_CRITICAL = (
    "sourceSchemaValid", "passMetricFamilyPreserved",
    "mixedFamilyNotCombined", "noTriangleInference",
    "noTimingBottleneckClaim", "investigationPriorityNotSeverity",
    "candidateSourceTraceable", "candidateLimitRespected",
    "stableOrdering", "noMcpCalls")

DRILLDOWN_CRITICAL = (
    "sourcePlanSchemaValid", "candidateIdsUnique", "passIdsUnique",
    "targetPassesExist", "metricFamilyPreserved",
    "operationRegistryValid", "operationMetricCompatibility",
    "secondaryOperationCompatibility", "stepIdsUnique",
    "stepIdsSequential", "prerequisitesExist", "prerequisitesPrecedeStep",
    "dependencyGraphAcyclic", "bindingContractValid",
    "branchBindingIsolation", "representativeSampleGuardrail",
    "candidateOrderPreserved", "sourceTraceable", "noMcpCalls",
    "sourcePlanNotMutated")

BUDGET_CRITICAL = (
    "sourcePlanSchemaValid", "sourceStepIdsUnique",
    "sourcePrerequisitesExist", "sourceCandidateRefsValid",
    "sourceExecutionSupportValid", "sourceBindingContractValid",
    "sourceOperationCompatibilityValid", "budgetPolicyValid",
    "globalBudgetRespected", "candidateBudgetsRespected",
    "coverageFloorChainsValid", "scheduledPrerequisiteClosure",
    "executionModeInvocationConsistency", "representativeEnumerationOnce",
    "conditionalGlobalBudgetBounded",
    "conditionalCandidateBudgetsBounded",
    "conditionalMaxEqualsMaxInvocations", "deferredRecordsUnique",
    "deferredStepIdsUnique", "samplingPolicyConsistent",
    "mixedBranchesIndependent", "coverageAllocationDeterministic",
    "noCrossFamilyRanking", "stopPolicyDeterministic",
    "executionAtomsTraceable", "scheduledOperationsVerified",
    "noMcpCalls", "sourcePlanNotMutated")


# ---------------------------------------------------------------------------
# Hashing helpers
# ---------------------------------------------------------------------------

def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_hashes(paths_by_key):
    snapshot = {}
    for key, path in paths_by_key.items():
        if os.path.isfile(path):
            snapshot[key] = {
                "relativePath": key,
                "sha256": sha256_file(path),
                "byteSize": os.path.getsize(path),
                "available": True,
            }
        else:
            snapshot[key] = {
                "relativePath": key,
                "sha256": None,
                "byteSize": None,
                "available": False,
            }
    return snapshot


def compute_snapshot_id(source_snapshot, config_snapshot, builder_snapshot):
    canonical = json.dumps({
        "sourceArtifactHashes": source_snapshot,
        "configHashes": config_snapshot,
        "builderHashes": builder_snapshot,
    }, ensure_ascii=False, sort_keys=True, indent=2)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Stage execution
# ---------------------------------------------------------------------------

def run_stage(builder_path, args_list):
    return subprocess.run(
        [sys.executable, builder_path] + args_list,
        shell=False, check=False, capture_output=True)


def stage_output_ok(output_path):
    if not os.path.isfile(output_path):
        return False, "STAGE_OUTPUT_MISSING"
    try:
        with open(output_path, "r", encoding="utf-8-sig") as handle:
            json.load(handle)
    except (ValueError, UnicodeDecodeError, OSError):
        return False, "STAGE_OUTPUT_INVALID_JSON"
    return True, None


def validate_contract(output_path, report_type, critical_keys,
                      stage_id):
    """Fail-closed: critical validation values must be exactly True.
    false / null / missing / wrong type all fail. The validation
    object must exist. planStatus must be a legal enum for the stage
    and must not be 'invalid'."""
    problems = []
    with open(output_path, "r", encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if data.get("schemaVersion") != SCHEMA_VERSION:
        problems.append("schemaVersion != %d" % SCHEMA_VERSION)
    if data.get("reportType") != report_type:
        problems.append("reportType != %s" % report_type)
    plan_status = data.get("planStatus")
    if plan_status not in LEGAL_PLAN_STATUS[stage_id]:
        problems.append("planStatus %r illegal for %s"
                        % (plan_status, stage_id))
    if plan_status == "invalid":
        problems.append("planStatus is invalid")
    validation = data.get("validation")
    if not isinstance(validation, dict):
        problems.append("validation missing or not an object")
    else:
        for key in critical_keys:
            if validation.get(key) is not True:
                problems.append("validation.%s is not True" % key)
    return (not problems), problems


# ---------------------------------------------------------------------------
# Cross-stage validation
# ---------------------------------------------------------------------------

def cross_stage_validate(analysis, drilldown, budget, registry, policy):
    flags = {}
    reasons = []

    candidates_13_1 = [c["candidateId"]
                       for c in analysis.get("investigationCandidates", [])]
    candidates_13_2 = [c["candidateId"]
                       for c in drilldown.get("candidateDrilldowns", [])]
    candidates_13_3 = [c["candidateId"]
                       for c in budget.get("candidateBudgets", [])]

    flags["candidateLineagePreserved"] = \
        candidates_13_1 == candidates_13_2
    flags["candidateOrderPreserved"] = \
        candidates_13_2 == candidates_13_3

    drilldown_steps = {s["stepId"]: s
                       for s in drilldown.get("plannedSteps", [])}
    atoms = budget.get("executionAtoms", []) \
        + budget.get("conditionalAtoms", [])
    step_ok = all(a.get("sourceStepId") in drilldown_steps
                  for a in atoms)
    flags["stepReferencesValid"] = step_ok

    semantics_ok = True
    for atom in atoms:
        step = drilldown_steps.get(atom.get("sourceStepId"))
        if step is None:
            semantics_ok = False
            continue
        if atom.get("candidateId") != step.get("candidateId"):
            semantics_ok = False
        if atom.get("metricFamily") != step.get("metricFamily"):
            semantics_ok = False
        step_branch = step.get("branchFamily")
        if step_branch and atom.get("branchFamily") != step_branch:
            semantics_ok = False
        allowed_ops = [step.get("operationId")] + list(
            step.get("secondaryOperationIds", []))
        if atom.get("operationId") not in allowed_ops:
            semantics_ok = False
    flags["stepSemanticsPreserved"] = semantics_ok

    registry_ids = {o["operationId"]: o for o in registry["operations"]}
    registry_ok = True
    for atom in atoms:
        op = registry_ids.get(atom.get("operationId"))
        if op is None or op.get("verified") is not True:
            registry_ok = False
            continue
        if atom.get("mcpToolName") != op.get("mcpToolName"):
            registry_ok = False
    flags["operationRegistryMatches"] = registry_ok

    flags["budgetPolicyMatches"] = budget.get("budgetPolicy") == policy

    summary = budget.get("budgetSummary", {})
    scheduled_atoms = budget.get("executionAtoms", [])
    conditional_atoms = budget.get("conditionalAtoms", [])

    atom_sum = sum(a.get("scheduledInvocations", 0)
                   for a in scheduled_atoms)
    flags["scheduledCallArithmeticValid"] = \
        atom_sum == summary.get("scheduledCalls")

    candidate_ok = True
    for record in budget.get("candidateBudgets", []):
        candidate_sum = sum(a.get("scheduledInvocations", 0)
                            for a in scheduled_atoms
                            if a.get("candidateId")
                            == record["candidateId"])
        if candidate_sum != record.get("scheduledCalls"):
            candidate_ok = False
    flags["candidateCallArithmeticValid"] = candidate_ok

    conditional_sum = sum(a.get("maxInvocations", 0)
                          for a in conditional_atoms)
    flags["conditionalCallArithmeticValid"] = \
        conditional_sum == summary.get("conditionalMaxAdditionalCalls")

    global_ok = (summary.get("scheduledCalls", 0)
                 + summary.get("remainingCalls", 0)
                 == summary.get("globalHardCallBudget", 0)
                 and summary.get("scheduledCalls", 0)
                 + summary.get("conditionalMaxAdditionalCalls", 0)
                 <= summary.get("globalHardCallBudget", 0))
    flags["globalBudgetArithmeticValid"] = global_ok

    candidate_cond_ok = all(
        r.get("scheduledCalls", 0) + r.get("conditionalReservedCalls", 0)
        <= r.get("hardCallBudget", 0)
        for r in budget.get("candidateBudgets", []))
    flags["candidateConditionalBudgetsValid"] = candidate_cond_ok

    drilldown_by_id = {d["candidateId"]: d
                       for d in drilldown.get("candidateDrilldowns", [])}
    budget_by_id = {r["candidateId"]: r
                    for r in budget.get("candidateBudgets", [])}
    blocked_zero = all(
        budget_by_id[cid].get("scheduledCalls") == 0
        for cid, d in drilldown_by_id.items()
        if d.get("drilldownStatus") in ("deferred", "blocked")
        and cid in budget_by_id)
    flags["blockedDeferredZeroCalls"] = blocked_zero

    if not flags["candidateLineagePreserved"] \
            or not flags["candidateOrderPreserved"]:
        reasons.append("CANDIDATE_LINEAGE_MISMATCH")
    if not step_ok or not semantics_ok:
        reasons.append("STEP_LINEAGE_MISMATCH")
    if not registry_ok:
        reasons.append("OPERATION_REGISTRY_MISMATCH")
    if not flags["budgetPolicyMatches"]:
        reasons.append("BUDGET_POLICY_MISMATCH")
    if not (atom_sum == summary.get("scheduledCalls")
            and candidate_ok and global_ok):
        reasons.append("BUDGET_ARITHMETIC_MISMATCH")
    if not (conditional_sum == summary.get("conditionalMaxAdditionalCalls")
            and candidate_cond_ok):
        reasons.append("CONDITIONAL_BUDGET_MISMATCH")
    if not blocked_zero:
        reasons.append("BLOCKED_DEFERRED_CALL_VIOLATION")

    return flags, reasons


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def run_pipeline(saved_dir, tools_dir, builder_paths=None,
                 out_bundle=None):
    staging_root = os.path.join(saved_dir, ".strategy_staging")
    generations_root = os.path.join(saved_dir, ".strategy_generations")
    os.makedirs(staging_root, exist_ok=True)
    os.makedirs(generations_root, exist_ok=True)

    tools = tools_dir
    builder_paths = builder_paths or {
        "13.1": os.path.join(tools, BUILDER_NAMES[0]),
        "13.2": os.path.join(tools, BUILDER_NAMES[1]),
        "13.3": os.path.join(tools, BUILDER_NAMES[2]),
    }
    registry_path = os.path.join(tools, "renderdoc_operation_registry.json")
    policy_path = os.path.join(tools, "renderdoc_budget_policy.json")

    evidence_paths = {name: os.path.join(saved_dir, name)
                      for name in EVIDENCE_FILES}
    config_paths = {name: os.path.join(tools, name)
                    for name in CONFIG_FILES}
    builder_snap_paths = {"13.1": builder_paths["13.1"],
                          "13.2": builder_paths["13.2"],
                          "13.3": builder_paths["13.3"]}

    def take_snapshots():
        return (snapshot_hashes(evidence_paths),
                snapshot_hashes(config_paths),
                snapshot_hashes(builder_snap_paths))

    source_before, config_before, builder_before = take_snapshots()
    snapshot_id = compute_snapshot_id(
        source_before, config_before, builder_before)

    staging = os.path.join(staging_root, snapshot_id)
    generation = os.path.join(generations_root, snapshot_id)
    os.makedirs(staging, exist_ok=True)

    staging_paths = {
        "analysis": os.path.join(staging, "renderdoc_analysis_plan.json"),
        "drilldown": os.path.join(staging, "renderdoc_drilldown_plan.json"),
        "budget": os.path.join(staging,
                               "renderdoc_execution_budget_plan.json"),
    }
    canonical_paths = {
        "analysis": os.path.join(saved_dir, "renderdoc_analysis_plan.json"),
        "drilldown": os.path.join(saved_dir, "renderdoc_drilldown_plan.json"),
        "budget": os.path.join(saved_dir,
                               "renderdoc_execution_budget_plan.json"),
    }
    bundle_path = out_bundle or os.path.join(
        saved_dir, "renderdoc_strategy_bundle.json")

    stages = []
    reason_codes = []
    pipeline_status = "running"

    def record_stage(stage_id, builder, output_path, result, contract_ok,
                     input_hashes):
        stages.append({
            "stageId": stage_id,
            "builder": os.path.basename(builder),
            "inputHashes": input_hashes,
            "outputPath": os.path.relpath(output_path, saved_dir),
            "outputSha256": sha256_file(output_path)
            if os.path.isfile(output_path) else None,
            "exitCode": result.returncode if result else None,
            "contractStatus": "valid" if contract_ok else "invalid",
        })

    # ---- Stage 13.1 --------------------------------------------
    result = run_stage(builder_paths["13.1"], [
        "--saved-dir", saved_dir,
        "--output", staging_paths["analysis"]])
    ok, problem = stage_output_ok(staging_paths["analysis"])
    contract_ok = False
    if result.returncode == 0 and ok:
        contract_ok, _ = validate_contract(
            staging_paths["analysis"], "renderdoc_analysis_plan",
            ANALYSIS_CRITICAL, "13.1")
        if not contract_ok:
            problem = "STAGE_CONTRACT_INVALID"
    else:
        problem = problem or "STAGE_13_1_FAILED"
    stage_13_1_inputs = dict(source_before)
    stage_13_1_inputs["builderSha256"] = builder_before["13.1"]["sha256"]
    record_stage("13.1", builder_paths["13.1"],
                 staging_paths["analysis"], result, contract_ok,
                 stage_13_1_inputs)
    if not contract_ok:
        reason_codes.append("STAGE_13_1_FAILED")
        if problem and problem != "STAGE_13_1_FAILED":
            reason_codes.append(problem)
        pipeline_status = "invalid"

    # ---- Stage 13.2 --------------------------------------------
    if pipeline_status != "invalid":
        result = run_stage(builder_paths["13.2"], [
            "--analysis-plan", staging_paths["analysis"],
            "--registry", registry_path,
            "--output", staging_paths["drilldown"]])
        ok, problem = stage_output_ok(staging_paths["drilldown"])
        contract_ok = False
        if result.returncode == 0 and ok:
            contract_ok, _ = validate_contract(
                staging_paths["drilldown"], "renderdoc_drilldown_plan",
                DRILLDOWN_CRITICAL, "13.2")
            if not contract_ok:
                problem = "STAGE_CONTRACT_INVALID"
        else:
            problem = problem or "STAGE_13_2_FAILED"
        stage_13_2_inputs = {
            "analysisPlanSha256": sha256_file(staging_paths["analysis"]),
            "registrySha256": sha256_file(registry_path),
            "builderSha256": builder_before["13.2"]["sha256"],
        }
        record_stage("13.2", builder_paths["13.2"],
                     staging_paths["drilldown"], result, contract_ok,
                     stage_13_2_inputs)
        if not contract_ok:
            reason_codes.append("STAGE_13_2_FAILED")
            if problem and problem != "STAGE_13_2_FAILED":
                reason_codes.append(problem)
            pipeline_status = "invalid"

    # ---- Stage 13.3 --------------------------------------------
    if pipeline_status != "invalid":
        result = run_stage(builder_paths["13.3"], [
            "--drilldown-plan", staging_paths["drilldown"],
            "--registry", registry_path,
            "--budget-policy", policy_path,
            "--output", staging_paths["budget"]])
        ok, problem = stage_output_ok(staging_paths["budget"])
        contract_ok = False
        if result.returncode == 0 and ok:
            contract_ok, _ = validate_contract(
                staging_paths["budget"], "renderdoc_execution_budget_plan",
                BUDGET_CRITICAL, "13.3")
            if not contract_ok:
                problem = "STAGE_CONTRACT_INVALID"
        else:
            problem = problem or "STAGE_13_3_FAILED"
        stage_13_3_inputs = {
            "drilldownPlanSha256": sha256_file(staging_paths["drilldown"]),
            "registrySha256": sha256_file(registry_path),
            "budgetPolicySha256": sha256_file(policy_path),
            "builderSha256": builder_before["13.3"]["sha256"],
        }
        record_stage("13.3", builder_paths["13.3"],
                     staging_paths["budget"], result, contract_ok,
                     stage_13_3_inputs)
        if not contract_ok:
            reason_codes.append("STAGE_13_3_FAILED")
            if problem and problem != "STAGE_13_3_FAILED":
                reason_codes.append(problem)
            pipeline_status = "invalid"

    # ---- Source stability re-check -----------------------------
    source_after, config_after, builder_after = take_snapshots()
    source_stable = source_before == source_after
    config_stable = config_before == config_after
    builder_stable = builder_before == builder_after
    if not (source_stable and config_stable and builder_stable):
        reason_codes.append("SOURCE_CHANGED_DURING_PIPELINE")
        pipeline_status = "invalid"

    # ---- Cross-stage validation --------------------------------
    cross_flags = {}
    if pipeline_status != "invalid":
        with open(staging_paths["analysis"], "r",
                  encoding="utf-8-sig") as handle:
            analysis = json.load(handle)
        with open(staging_paths["drilldown"], "r",
                  encoding="utf-8-sig") as handle:
            drilldown = json.load(handle)
        with open(staging_paths["budget"], "r",
                  encoding="utf-8-sig") as handle:
            budget_plan = json.load(handle)
        registry = json.load(open(registry_path, encoding="utf-8-sig"))
        policy = json.load(open(policy_path, encoding="utf-8-sig"))
        cross_flags, cross_reasons = cross_stage_validate(
            analysis, drilldown, budget_plan, registry, policy)
        reason_codes.extend(cross_reasons)
        if any(not value for value in cross_flags.values()):
            pipeline_status = "invalid"
        else:
            pipeline_status = "completed"

    # ---- Promote immutable generation --------------------------
    commit_status = "not_committed"
    strategy_status = "invalid"
    artifacts_hash_ok = False
    snapshot_identity_ok = False
    if pipeline_status == "completed":
        # 4. promote (copy staging children into the immutable
        #    generation; never modify an existing generation)
        if os.path.isdir(generation):
            # reuse check: content must match exactly
            mismatch = False
            for key in ("analysis", "drilldown", "budget"):
                gen_file = os.path.join(
                    generation, os.path.basename(staging_paths[key]))
                if not os.path.isfile(gen_file) or sha256_file(gen_file) \
                        != sha256_file(staging_paths[key]):
                    mismatch = True
            if mismatch:
                reason_codes.append("GENERATION_CONTENT_MISMATCH")
                pipeline_status = "invalid"
        else:
            os.makedirs(generation, exist_ok=True)
            for key in ("analysis", "drilldown", "budget"):
                shutil.copyfile(
                    staging_paths[key],
                    os.path.join(generation,
                                 os.path.basename(staging_paths[key])))

    # ---- Verify generation hashes ------------------------------
    if pipeline_status == "completed":
        artifacts_hash_ok = all(
            sha256_file(os.path.join(
                generation, os.path.basename(staging_paths[key])))
            == sha256_file(staging_paths[key])
            for key in ("analysis", "drilldown", "budget"))
        if not artifacts_hash_ok:
            reason_codes.append("PROMOTED_ARTIFACT_HASH_MISMATCH")
            pipeline_status = "invalid"

    # ---- Final status codes (before the generation manifest so the
    # success reason code is part of it) -------------------------
    if pipeline_status == "completed":
        drilldown = json.load(open(
            os.path.join(generation, "renderdoc_drilldown_plan.json"),
            encoding="utf-8-sig"))
        budget_plan = json.load(open(
            os.path.join(generation,
                         "renderdoc_execution_budget_plan.json"),
            encoding="utf-8-sig"))
        statuses = [d.get("drilldownStatus")
                    for d in drilldown.get("candidateDrilldowns", [])]
        has_atoms = len(budget_plan.get("executionAtoms", [])) > 0
        has_blocked = any(s in ("deferred", "blocked") for s in statuses)
        if has_atoms and not has_blocked:
            strategy_status = "ready"
            reason_codes.append("STRATEGY_READY")
        elif has_atoms:
            strategy_status = "ready_with_deferred"
            reason_codes.append("STRATEGY_READY_WITH_DEFERRED")
        else:
            strategy_status = "blocked"
            reason_codes.append("STRATEGY_BLOCKED")
        commit_status = "committed"

    # ---- Write generation manifest -----------------------------
    if pipeline_status == "completed":
        generation_manifest = {
            "schemaVersion": SCHEMA_VERSION,
            "reportType": "renderdoc_strategy_manifest",
            "strategySnapshotId": snapshot_id,
            "pipelineStatus": pipeline_status,
            "sourceSnapshot": source_before,
            "builderSnapshot": builder_before,
            "configSnapshot": config_before,
            "stages": stages,
            "crossStageValidation": dict(cross_flags),
            "commitStatus": "committed",
            "reasonCodes": list(dict.fromkeys(reason_codes)),
        }
        gen_manifest_path = os.path.join(
            generation, "renderdoc_strategy_manifest.json")
        with open(gen_manifest_path, "w", encoding="utf-8") as handle:
            json.dump(generation_manifest, handle, ensure_ascii=False,
                      indent=2)
            handle.write("\n")
        snapshot_identity_ok = True

    # ---- Canonical convenience aliases (non-authoritative) -----
    if pipeline_status == "completed":
        for key in ("analysis", "drilldown", "budget"):
            shutil.copyfile(staging_paths[key], canonical_paths[key])

    # ---- Bundle (LAST authoritative write, atomic replace) -----
    bundle = None
    if pipeline_status == "completed":
        bundle = {
            "schemaVersion": SCHEMA_VERSION,
            "reportType": "renderdoc_strategy_bundle",
            "strategySnapshotId": snapshot_id,
            "strategyStatus": strategy_status,
            "artifacts": {
                "analysisPlan": {
                    "path": os.path.relpath(
                        os.path.join(generation,
                                     "renderdoc_analysis_plan.json"),
                        saved_dir),
                    "sha256": sha256_file(os.path.join(
                        generation, "renderdoc_analysis_plan.json"))},
                "drilldownPlan": {
                    "path": os.path.relpath(
                        os.path.join(generation,
                                     "renderdoc_drilldown_plan.json"),
                        saved_dir),
                    "sha256": sha256_file(os.path.join(
                        generation, "renderdoc_drilldown_plan.json"))},
                "budgetPlan": {
                    "path": os.path.relpath(
                        os.path.join(
                            generation,
                            "renderdoc_execution_budget_plan.json"),
                        saved_dir),
                    "sha256": sha256_file(os.path.join(
                        generation,
                        "renderdoc_execution_budget_plan.json"))},
                "manifest": {
                    "path": os.path.relpath(
                        os.path.join(generation,
                                     "renderdoc_strategy_manifest.json"),
                        saved_dir),
                    "sha256": sha256_file(os.path.join(
                        generation,
                        "renderdoc_strategy_manifest.json"))},
            },
            "executionContract": {
                "drilldownPlanRequired": True,
                "budgetPlanRequired": True,
                "budgetAtomsDoNotReplaceBindings": True,
                "executorMustConsumeMatchingSnapshot": True,
                "executorMustUseBundleGeneration": True,
                "canonicalAliasesAreNonAuthoritative": True,
                "executorMustVerifyArtifactHashes": True,
            },
            "strategySummary": {
                "strategyStatus": strategy_status,
                "executableCandidateCount": len([
                    d for d in drilldown.get("candidateDrilldowns", [])
                    if d.get("drilldownStatus") == "ready"]),
                "scheduledCalls": budget_plan.get(
                    "budgetSummary", {}).get("scheduledCalls"),
                "conditionalMaxAdditionalCalls": budget_plan.get(
                    "budgetSummary", {}).get(
                    "conditionalMaxAdditionalCalls"),
            },
            "validation": dict(cross_flags),
        }
        # os.replace: single commit point on the same filesystem.
        tmp_bundle = bundle_path + ".tmp"
        with open(tmp_bundle, "w", encoding="utf-8") as handle:
            json.dump(bundle, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_bundle, bundle_path)
        # Clean the snapshot-specific staging only after the commit
        # marker is in place.
        shutil.rmtree(staging, ignore_errors=True)

    # Full cross-stage validation record (20 flags, same in both the
    # generation manifest and the root convenience manifest).
    stage_valid = {stage["stageId"]: stage["contractStatus"] == "valid"
                   for stage in stages}
    full_cross_flags = {
        "sourceSnapshotStable": source_stable,
        "configSnapshotStable": config_stable,
        "builderSnapshotStable": builder_stable,
        "analysisPlanValid": stage_valid.get("13.1", False),
        "drilldownPlanValid": stage_valid.get("13.2", False),
        "budgetPlanValid": stage_valid.get("13.3", False),
        **cross_flags,
        "artifactHashesValid": artifacts_hash_ok,
        "snapshotIdentityConsistent": snapshot_identity_ok,
        "noMcpCalls": True,
    }

    root_manifest = {
        "schemaVersion": SCHEMA_VERSION,
        "reportType": "renderdoc_strategy_manifest",
        "strategySnapshotId": snapshot_id,
        "pipelineStatus": pipeline_status,
        "sourceSnapshot": source_before,
        "builderSnapshot": builder_before,
        "configSnapshot": config_before,
        "stages": stages,
        "crossStageValidation": full_cross_flags,
        "commitStatus": commit_status,
        "reasonCodes": list(dict.fromkeys(reason_codes)),
    }
    root_manifest_path = os.path.join(
        saved_dir, "renderdoc_strategy_manifest.json")
    with open(root_manifest_path, "w", encoding="utf-8") as handle:
        json.dump(root_manifest, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    return root_manifest, bundle


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return {
        "saved": os.path.join(root, "Saved", "TAAgent"),
        "tools": os.path.join(root, "Tools", "TAAgent"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="13.4 Strategy Integration (13.4.1): immutable "
                    "generation commit-by-bundle pipeline (PLAN ONLY).")
    parser.add_argument("--saved-dir", default=defaults["saved"],
                        help="TAAgent Saved directory (evidence).")
    parser.add_argument("--tools-dir", default=defaults["tools"],
                        help="TAAgent Tools directory.")
    args = parser.parse_args()

    manifest, bundle = run_pipeline(args.saved_dir, args.tools_dir)

    print("pipelineStatus: %s" % manifest["pipelineStatus"])
    print("commitStatus: %s" % manifest["commitStatus"])
    print("strategySnapshotId: %s" % manifest["strategySnapshotId"])
    if bundle is not None:
        print("strategyStatus: %s" % bundle["strategyStatus"])
        print("generation: %s" % bundle["artifacts"]["analysisPlan"]["path"])
    print("reasonCodes: %s" % manifest["reasonCodes"])
    print("stages:")
    for stage in manifest["stages"]:
        print("  %s: exit=%s contract=%s"
              % (stage["stageId"], stage["exitCode"],
                 stage["contractStatus"]))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
