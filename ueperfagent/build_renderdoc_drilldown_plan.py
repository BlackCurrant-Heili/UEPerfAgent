#!/usr/bin/env python3
r"""build_renderdoc_drilldown_plan.py - 13.2 Pass Drill-down Policy.

Deterministic PLAN-ONLY policy engine:

    renderdoc_analysis_plan.json (13.1)
        -> deterministic drill-down recipes per candidate
        -> renderdoc_drilldown_plan.json

It NEVER calls RenderDoc MCP / Unreal MCP, never opens an RDC, never
fetches draws/shaders/resources. Sampling counts are NOT decided here
(that is 13.3): representative steps produce a symbolic event-id
COLLECTION (selectedEventIds, origin budget_selection) and consumers
use fan-out templates; the sample size is budget-controlled.

13.2.1 hardening:
  - no self/future/missing prerequisites (DAG validation)
  - real producedBindings / fanOutBinding contracts
  - mixed passes are truly branch-isolated (draw branch and compute
    branch each carry their own pipeline/shader/resource chain)
  - mesh-dispatch planning is driven by passInventory.meshDispatchCount
  - render-target planning is restricted to RT-relevant passes
"""

import argparse
import copy
import json
import os
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SUBSYSTEM_TARGET_PASSES = {
    "basepass": ["basePass"],
    "translucency": ["translucency"],
    "postprocess": ["postProcessing"],
    "foliage": ["prePass", "basePass", "vsmNonNanite"],
}

SHADOW_SOURCE_TO_PASSES = {
    "vsm_nanite": ["vsmNanite"],
    "vsm_nonnanite": ["vsmNonNanite"],
}

GAP_DEFERRAL = {
    "gpu_timing": {
        "status": "deferred",
        "reasonCode": "STAGE_15_TIMING",
        "deferredTo": "stage_15_timing",
    },
    "object_correlation": {
        "status": "blocked",
        "reasonCode": "DIRECT_OBJECT_MAPPING_UNAVAILABLE",
        "deferredTo": "object_correlation_capability",
    },
    "alignment": {
        "status": "deferred",
        "reasonCode": "EXTERNAL_ALIGNMENT_VALIDATION_REQUIRED",
        "deferredTo": "external_validation",
    },
}

# Render-target evidence is planned only for these passes (explicit
# RT-relevant policy; being a draw pass is NOT enough).
RT_RELEVANT_PASSES = {"translucency", "postProcessing"}

VALID_EVIDENCE_TYPES = (
    "pass_structure", "event_context", "representative_draws",
    "representative_dispatches", "representative_mesh_dispatches",
    "pipeline_state", "shader", "resources", "render_targets",
    "object_correlation", "gpu_timing")

FORBIDDEN_COST_TOKENS = ("expensive", "slowest", "bottleneck",
                         "heavy gpu", "largest cost", "最慢", "瓶颈")
FORBIDDEN_CAUSAL_TOKENS = ("caused", "导致", "造成了")
FORBIDDEN_COMBINED_KEYS = ("combinedScore", "combinedWork",
                           "drawDispatchTotal", "totalOperations",
                           "representative_actions_total")
FORBIDDEN_SAMPLING_TOKENS = ("sampleCount", "topN", "maxSamples",
                             "firstN")

REPRESENTATIVE_CLAIM_BOUNDARY = (
    "Representative actions are samples, not population. No material/"
    "shader distribution, no 'mostly/主要' population claims can be "
    "derived from a limited sample.")

PIPELINE_CLAIM_BOUNDARY = (
    "Pipeline state always belongs to one concrete action/event. A "
    "single PSO must not be generalized to the whole pass.")

NO_CAUSAL_CLAIM_BOUNDARY = (
    "Object-level causal attribution is not allowed: no Actor X -> "
    "Pass Y attribution claims unless direct object attribution "
    "evidence exists.")

NO_TRIANGLE_CLAIM_BOUNDARY = (
    "Index data is raw index evidence and must not be reinterpreted "
    "as geometry primitive counts unless topology is explicitly "
    "verified.")

NO_COST_CLAIM_BOUNDARY = (
    "Structural evidence is not GPU cost. No cost or speed ranking "
    "claims without measured timing.")

MESH_DISPATCH_CLAIM_BOUNDARY = (
    "Mesh dispatches are a separate evidence dimension from plain "
    "dispatches and are never combined with them.")


# ---------------------------------------------------------------------------
# Loading / validation
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def validate_analysis_plan(plan, warnings):
    if not isinstance(plan, dict):
        return False
    if plan.get("schemaVersion") != 1:
        return False
    if plan.get("reportType") != "renderdoc_analysis_plan":
        return False
    if plan.get("planStatus") not in ("ready", "partial",
                                      "insufficient_evidence", "invalid"):
        return False
    candidates = plan.get("investigationCandidates")
    inventory = plan.get("passInventory")
    if not isinstance(candidates, list) or not isinstance(inventory, list):
        return False
    constraints = plan.get("analysisConstraints") or {}
    if constraints.get("plannerOnly") is not True:
        warnings.append({"code": "SOURCE_PLAN_PLANNER_ONLY_VIOLATION",
                         "detail": "13.1 plan is not planner-only"})
        return False
    validation = plan.get("validation") or {}
    for key in ("mixedFamilyNotCombined", "investigationPriorityNotSeverity",
                "noMcpCalls", "candidateSourceTraceable",
                "candidateLimitRespected"):
        if validation.get(key) is False:
            warnings.append({"code": "SOURCE_PLAN_VALIDATION_FAILED",
                             "detail": "13.1 validation.%s is false" % key})
            return False
    return True


def validate_registry_contract(registry):
    """Real registry validation. Returns (ok, problems). The builder
    still fails fatally on corruption, but validation.operationRegistry
    Valid must come from this same check."""
    problems = []
    operations = registry.get("operations")
    if not isinstance(operations, list) or not operations:
        return False, ["operations missing"]
    seen = set()
    for operation in operations:
        op_id = operation.get("operationId")
        if not isinstance(op_id, str) or not op_id or op_id in seen:
            problems.append("operationId missing/duplicate")
            continue
        seen.add(op_id)
        if operation.get("verified") not in (True, False):
            problems.append("%s: verified not bool" % op_id)
        if operation.get("verified") and not operation.get("mcpToolName"):
            problems.append("%s: verified without mcpToolName" % op_id)
        families = operation.get("supportedMetricFamilies") or []
        if not isinstance(families, list) or any(
                f not in ("draw", "compute", "mixed") for f in families):
            problems.append("%s: families illegal" % op_id)
        if not isinstance(operation.get("inputContract"), dict):
            problems.append("%s: inputContract missing" % op_id)
        if operation.get("outputEvidenceType") not in VALID_EVIDENCE_TYPES:
            problems.append("%s: outputEvidenceType illegal" % op_id)
        adapter = operation.get("bindingAdapter")
        if adapter is not None and not isinstance(adapter, dict):
            problems.append("%s: bindingAdapter not object" % op_id)
        fanout = operation.get("fanOutAdapter")
        if fanout is not None and not isinstance(fanout, dict):
            problems.append("%s: fanOutAdapter not object" % op_id)
    return (not problems), problems


# ---------------------------------------------------------------------------
# Step building
# ---------------------------------------------------------------------------

def make_step(step_index, candidate, target_pass, metric_family,
              evidence_type, operation_ids, registry, support,
              prerequisites, bindings, produced, fan_out, claim_boundary,
              auto_execute, branch_family=None):
    step = {
        "stepId": "S%03d" % (step_index + 1),
        "candidateId": candidate["candidateId"],
        "targetPassId": target_pass,
        "metricFamily": metric_family,
        "evidenceType": evidence_type,
        "operationId": operation_ids[0],
        "mcpToolName": registry[operation_ids[0]]["mcpToolName"],
        "executionSupport": support,
        "inputBindings": bindings,
        "prerequisiteStepIds": list(prerequisites),
        "producedBindings": list(produced),
        "fanOutBinding": fan_out,
        "expectedEvidenceFields": [],
        "claimBoundary": list(claim_boundary),
        "autoExecuteEligible": auto_execute,
        "budgetControlled": True,
        "selectionPolicy": "representative_within_metric_family",
        "sourceEvidenceRefs": [
            "analysis_plan:%s" % candidate["candidateId"],
            "analysis_plan:passInventory.%s" % target_pass,
        ],
    }
    if branch_family is not None:
        step["branchFamily"] = branch_family
    if len(operation_ids) > 1:
        step["secondaryOperationIds"] = operation_ids[1:]
    return step


def build_steps_for_pass(candidate, target_pass, metric_family,
                         mesh_dispatch_count, step_counter, registry,
                         attribution_allowed):
    steps = []

    # 1. pass context: list_passes produces the passRef that the
    #    representative steps consume via the binding adapter.
    step_counter[0] += 1
    context_step_id = "S%03d" % step_counter[0]
    steps.append(make_step(
        step_counter[0] - 1, candidate, target_pass, metric_family,
        "pass_structure", ["op.pass_list", "op.pass_statistics"],
        registry, "supported", [],
        {"capturePath": "$capture.path"},
        [{"name": "passRef", "type": "pass_reference",
          "origin": "mcp"}],
        None,
        [NO_COST_CLAIM_BOUNDARY], True))

    def add_branch(branch_family, representative_evidence, op_ids,
                   rep_boundary, prereq_ctx):
        step_counter[0] += 1
        rep_step = make_step(
            step_counter[0] - 1, candidate, target_pass, metric_family,
            representative_evidence, op_ids, registry, "supported",
            [prereq_ctx],
            {"capturePath": "$capture.path",
             "passFilter": "$%s.passRef" % prereq_ctx},
            [{"name": "selectedEventIds",
              "type": "event_id_collection",
              "origin": "budget_selection"}],
            None,
            rep_boundary, True, branch_family=branch_family)
        steps.append(rep_step)
        rep_id = rep_step["stepId"]

        # pipeline state per branch (fan-out over the collection)
        step_counter[0] += 1
        steps.append(make_step(
            step_counter[0] - 1, candidate, target_pass, metric_family,
            "pipeline_state", ["op.pipeline_state"], registry,
            "supported", [rep_id],
            {"capturePath": "$capture.path"},
            [],
            {"sourceStepId": rep_id,
             "sourceField": "selectedEventIds",
             "itemBinding": "eventId"},
            [PIPELINE_CLAIM_BOUNDARY, NO_COST_CLAIM_BOUNDARY],
            True, branch_family=branch_family))

        # conditional shader per branch
        step_counter[0] += 1
        steps.append(make_step(
            step_counter[0] - 1, candidate, target_pass, metric_family,
            "shader", ["op.shader_disasm", "op.bindings"], registry,
            "conditional", [rep_id],
            {"capturePath": "$capture.path"},
            [],
            {"sourceStepId": rep_id,
             "sourceField": "selectedEventIds",
             "itemBinding": "eventId"},
            [NO_COST_CLAIM_BOUNDARY], False,
            branch_family=branch_family))

        # conditional resources per branch
        step_counter[0] += 1
        steps.append(make_step(
            step_counter[0] - 1, candidate, target_pass, metric_family,
            "resources", ["op.resource_list", "op.resource_info"],
            registry, "conditional", [rep_id],
            {"capturePath": "$capture.path"},
            [],
            {"sourceStepId": rep_id,
             "sourceField": "selectedEventIds",
             "itemBinding": "eventId"},
            ["Resource inspection is conditional evidence; never "
             "enumerate all resources of a draw by default.",
             NO_COST_CLAIM_BOUNDARY],
            False, branch_family=branch_family))
        return rep_id

    if metric_family == "draw":
        add_branch("draw", "representative_draws",
                   ["op.draw_list"],
                   [REPRESENTATIVE_CLAIM_BOUNDARY,
                    NO_TRIANGLE_CLAIM_BOUNDARY, NO_COST_CLAIM_BOUNDARY],
                   context_step_id)
    elif metric_family == "compute":
        dispatch_id = add_branch(
            "compute", "representative_dispatches",
            ["op.event_list", "op.action_info"],
            [REPRESENTATIVE_CLAIM_BOUNDARY, NO_COST_CLAIM_BOUNDARY],
            context_step_id)
        # Mesh dispatches: planned only when the pass inventory knows
        # meshDispatchCount > 0; capability is conditional (adapter
        # must identify mesh dispatches; the MCP has no direct
        # mesh-dispatch filter).
        if mesh_dispatch_count is not None and mesh_dispatch_count > 0:
            step_counter[0] += 1
            steps.append(make_step(
                step_counter[0] - 1, candidate, target_pass,
                metric_family,
                "representative_mesh_dispatches",
                ["op.action_info"], registry, "conditional",
                [dispatch_id],
                {"capturePath": "$capture.path"},
                [],
                {"sourceStepId": dispatch_id,
                 "sourceField": "selectedEventIds",
                 "itemBinding": "eventId"},
                [MESH_DISPATCH_CLAIM_BOUNDARY,
                 REPRESENTATIVE_CLAIM_BOUNDARY,
                 NO_COST_CLAIM_BOUNDARY],
                False, branch_family="compute"))
    else:  # mixed: truly isolated draw + dispatch branches
        draw_id = add_branch(
            "draw", "representative_draws", ["op.draw_list"],
            [REPRESENTATIVE_CLAIM_BOUNDARY,
             NO_TRIANGLE_CLAIM_BOUNDARY, NO_COST_CLAIM_BOUNDARY],
            context_step_id)
        add_branch("compute", "representative_dispatches",
                   ["op.event_list", "op.action_info"],
                   [REPRESENTATIVE_CLAIM_BOUNDARY,
                    NO_COST_CLAIM_BOUNDARY],
                   context_step_id)
        # Render-target evidence only for explicit RT-relevant passes,
        # draw branch only.
        if target_pass in RT_RELEVANT_PASSES:
            step_counter[0] += 1
            steps.append(make_step(
                step_counter[0] - 1, candidate, target_pass,
                metric_family, "render_targets", ["op.rt_attachments"],
                registry, "conditional", [draw_id],
                {"capturePath": "$capture.path"},
                [],
                {"sourceStepId": draw_id,
                 "sourceField": "selectedEventIds",
                 "itemBinding": "eventId"},
                ["Render-target evidence is planned only for explicit "
                 "RT-relevant passes.",
                 NO_COST_CLAIM_BOUNDARY],
                False, branch_family="draw"))

    return steps


def build_candidate_drilldown(candidate, inventory, step_counter,
                              registry, attribution_allowed, warnings):
    scope_type = candidate.get("scopeType")
    scope_id = candidate.get("scopeId")
    target_passes = []
    association_type = "pass_context"

    if scope_type == "evidence_gap":
        gap = GAP_DEFERRAL.get(scope_id)
        return {
            "candidateId": candidate["candidateId"],
            "scopeType": scope_type,
            "scopeId": scope_id,
            "investigationPriority": candidate.get("investigationPriority"),
            "sourceCandidateIds": list(candidate.get("sourceCandidateIds",
                                                    [])),
            "targetPasses": [],
            "requestedEvidenceTypes": [],
            "drilldownStatus": gap["status"] if gap else "deferred",
            "stepIds": [],
            "deferredEvidenceTypes": [scope_id],
            "deferredReasonCode": gap["reasonCode"] if gap else
            "UNKNOWN_GAP",
            "deferredTo": gap["deferredTo"] if gap else "unknown",
            "claimBoundary": [NO_CAUSAL_CLAIM_BOUNDARY,
                              NO_COST_CLAIM_BOUNDARY],
        }

    if scope_type == "pass":
        target_passes = [scope_id]
    elif scope_type == "subsystem":
        if scope_id == "shadow":
            source_text = " ".join(candidate.get("sourceCandidateIds", []))
            matched = [p for key, passes in SHADOW_SOURCE_TO_PASSES.items()
                       if key in source_text for p in passes]
            target_passes = matched if matched else [
                p for p in ("vsmNanite", "vsmNonNanite")
                if any(e["passId"] == p for e in inventory)]
        elif scope_id in SUBSYSTEM_TARGET_PASSES:
            target_passes = SUBSYSTEM_TARGET_PASSES[scope_id]
            if scope_id == "foliage":
                association_type = "context_only"

    existing = {entry["passId"] for entry in inventory}
    available = [p for p in target_passes if p in existing]
    missing = [p for p in target_passes if p not in existing]

    if not available:
        warnings.append({
            "code": "TARGET_PASS_NOT_AVAILABLE",
            "detail": "%s: target passes %r missing from 13.1 "
                      "passInventory" % (candidate["candidateId"],
                                         target_passes),
        })
        return {
            "candidateId": candidate["candidateId"],
            "scopeType": scope_type,
            "scopeId": scope_id,
            "investigationPriority": candidate.get("investigationPriority"),
            "sourceCandidateIds": list(candidate.get("sourceCandidateIds",
                                                    [])),
            "targetPasses": [],
            "requestedEvidenceTypes": [],
            "drilldownStatus": "partial" if missing else "blocked",
            "stepIds": [],
            "deferredEvidenceTypes": [],
            "claimBoundary": [NO_CAUSAL_CLAIM_BOUNDARY],
        }

    # Evidence types are computed from the same per-family policy that
    # build_steps_for_pass implements; actual step objects are built
    # exactly once by the caller (no step_counter double consumption).
    evidence_types = set()
    for target_pass in available:
        entry = next(e for e in inventory if e["passId"] == target_pass)
        metric_family = entry["metricFamily"]
        mesh_count = entry.get("meshDispatchCount")
        evidence_types.add("pass_structure")
        if metric_family == "draw":
            evidence_types.update(("representative_draws", "pipeline_state",
                                   "shader", "resources"))
        elif metric_family == "compute":
            evidence_types.update(("representative_dispatches",
                                   "pipeline_state", "shader", "resources"))
            if mesh_count is not None and mesh_count > 0:
                evidence_types.add("representative_mesh_dispatches")
        else:
            evidence_types.update(("representative_draws",
                                   "representative_dispatches",
                                   "pipeline_state", "shader", "resources"))
            if target_pass in RT_RELEVANT_PASSES:
                evidence_types.add("render_targets")

    return {
        "candidateId": candidate["candidateId"],
        "scopeType": scope_type,
        "scopeId": scope_id,
        "investigationPriority": candidate.get("investigationPriority"),
        "sourceCandidateIds": list(candidate.get("sourceCandidateIds", [])),
        "targetPasses": available,
        "associationType": association_type,
        "requestedEvidenceTypes": sorted(evidence_types),
        "drilldownStatus": "partial" if missing else "ready",
        "stepIds": [],
        "deferredEvidenceTypes": [],
        "claimBoundary": ([NO_CAUSAL_CLAIM_BOUNDARY]
                          if attribution_allowed is not True else [])
        + [NO_COST_CLAIM_BOUNDARY],
    }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _walk_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def _check_dependency_graph(steps):
    by_id = {s["stepId"]: s for s in steps}
    order = {s["stepId"]: i for i, s in enumerate(steps)}

    exists_ok = True
    precede_ok = True
    for step in steps:
        for prereq in step.get("prerequisiteStepIds", []):
            if prereq not in by_id:
                exists_ok = False
            elif order[prereq] >= order[step["stepId"]]:
                precede_ok = False

    # DFS cycle detection (self cycles included).
    color = {}

    def dfs(node):
        color[node] = 1
        for prereq in by_id[node].get("prerequisiteStepIds", []):
            if prereq not in by_id:
                continue
            if color.get(prereq) == 1:
                return False
            if color.get(prereq) == 0 and not dfs(prereq):
                return False
        color[node] = 2
        return True

    for step in steps:
        color[step["stepId"]] = 0
    acyclic = all(dfs(s["stepId"]) for s in steps)

    return exists_ok, precede_ok, acyclic


def _check_bindings(steps):
    """Every fanOutBinding / symbolic $Sxxx.field reference must point
    at a producer step that declares the field and is an ancestor."""
    by_id = {s["stepId"]: s for s in steps}

    def ancestors(node):
        out = set()
        stack = list(by_id[node].get("prerequisiteStepIds", []))
        while stack:
            current = stack.pop()
            if current in out or current not in by_id:
                continue
            out.add(current)
            stack.extend(by_id[current].get("prerequisiteStepIds", []))
        return out

    ok = True
    for step in steps:
        fan = step.get("fanOutBinding")
        if isinstance(fan, dict):
            source = fan.get("sourceStepId")
            field = fan.get("sourceField")
            if source not in by_id:
                ok = False
                continue
            declared = [b.get("name") for b in
                        by_id[source].get("producedBindings", [])]
            if field not in declared:
                ok = False
            if source not in ancestors(step["stepId"]) \
                    and source != step["stepId"]:
                ok = False
        for value in step.get("inputBindings", {}).values():
            if not isinstance(value, str) or not value.startswith("$"):
                continue
            ref = value[1:].split(".", 1)
            producer = ref[0]
            if producer.startswith("S") and producer[1:].isdigit() \
                    and len(producer) == 4:
                # $Sxxx.field: step-produced binding reference.
                if producer not in by_id:
                    ok = False
                    continue
                if len(ref) == 2:
                    declared = [b.get("name") for b in
                                by_id[producer].get("producedBindings", [])]
                    if ref[1] not in declared:
                        ok = False
                if producer not in ancestors(step["stepId"]) \
                        and producer != step["stepId"]:
                    ok = False
            # Other $symbols (e.g. $capture.path) are reserved global
            # context symbols, validated by the registry inputContract
            # adapters, not by step-producer rules.
    return ok


def _check_branch_isolation(steps):
    by_id = {s["stepId"]: s for s in steps}
    for step in steps:
        branch = step.get("branchFamily")
        if branch is None:
            continue
        # A branch step must not depend (directly or via fan-out) on a
        # representative step of the other branch.
        def is_other_branch_representative(step_id):
            producer = by_id.get(step_id)
            if producer is None:
                return False
            other = producer.get("branchFamily")
            return (other in ("draw", "compute") and other != branch
                    and producer.get("evidenceType") in (
                        "representative_draws",
                        "representative_dispatches"))
        for prereq in step.get("prerequisiteStepIds", []):
            if is_other_branch_representative(prereq):
                return False
        fan = step.get("fanOutBinding")
        if isinstance(fan, dict) and is_other_branch_representative(
                fan.get("sourceStepId")):
            return False
    return True


def build_validation(plan, drilldown, source_snapshot, source_plan,
                     registry):
    text = json.dumps(drilldown, ensure_ascii=False).lower()
    keys = list(_walk_keys(drilldown))
    candidates = drilldown.get("candidateDrilldowns", [])
    steps = drilldown.get("plannedSteps", [])
    inventory = source_plan.get("passInventory", [])
    inventory_metrics = {e["passId"]: e["metricFamily"] for e in inventory}

    candidate_ids = [c["candidateId"] for c in candidates]
    source_ids = [c["candidateId"]
                  for c in source_plan.get("investigationCandidates", [])]
    pass_ids = [e["passId"] for e in inventory]

    step_ids = [s["stepId"] for s in steps]
    step_ids_sequential = step_ids == [
        "S%03d" % (i + 1) for i in range(len(steps))]

    exists_ok, precede_ok, acyclic = _check_dependency_graph(steps)
    binding_ok = _check_bindings(steps)
    branch_ok = _check_branch_isolation(steps)

    # Registry contract (real check).
    registry_ok, _ = validate_registry_contract(registry)
    op_by_id = {o["operationId"]: o for o in registry["operations"]}

    # Metric family compatibility (branch-aware) for primary and
    # secondary operations.
    metric_ok = True
    secondary_ok = True
    for step in steps:
        step_family = step.get("branchFamily", step["metricFamily"])
        for index, op_ref in enumerate([step["operationId"]]
                                       + step.get("secondaryOperationIds",
                                                  [])):
            op = op_by_id.get(op_ref, {})
            if not op:
                secondary_ok = False
                continue
            if op.get("verified") is not True:
                if index == 0:
                    metric_ok = False
                else:
                    secondary_ok = False
            families = op.get("supportedMetricFamilies", [])
            if families and step_family not in families:
                if index == 0:
                    metric_ok = False
                else:
                    secondary_ok = False

    # Representative-sample guardrail: every representative evidence
    # step must carry the representative claim boundary.
    representative_ok = all(
        REPRESENTATIVE_CLAIM_BOUNDARY in s.get("claimBoundary", [])
        for s in steps
        if s["evidenceType"] in ("representative_draws",
                                 "representative_dispatches",
                                 "representative_mesh_dispatches"))

    target_ok = all(
        all(tp in pass_ids for tp in c["targetPasses"])
        for c in candidates)

    return {
        "sourcePlanSchemaValid": validate_analysis_plan(source_plan, []),
        "candidateIdsUnique": len(candidate_ids) == len(set(candidate_ids)),
        "passIdsUnique": len(pass_ids) == len(set(pass_ids)),
        "targetPassesExist": target_ok,
        "metricFamilyPreserved": all(
            step["metricFamily"] == inventory_metrics[step["targetPassId"]]
            for step in steps),
        "operationRegistryValid": registry_ok,
        "operationMetricCompatibility": metric_ok,
        "secondaryOperationCompatibility": secondary_ok,
        "stepIdsUnique": len(step_ids) == len(set(step_ids)),
        "stepIdsSequential": step_ids_sequential,
        "prerequisitesExist": exists_ok,
        "prerequisitesPrecedeStep": precede_ok,
        "dependencyGraphAcyclic": acyclic,
        "bindingContractValid": binding_ok,
        "branchBindingIsolation": branch_ok,
        "noCrossFamilyCombination": not any(
            key in keys for key in FORBIDDEN_COMBINED_KEYS),
        "noTriangleInference": "triangle" not in text,
        "noTimingCostClaim": not any(token in text
                                     for token in FORBIDDEN_COST_TOKENS),
        "noObjectCausalClaim": not any(token in text
                                       for token in FORBIDDEN_CAUSAL_TOKENS),
        "representativeSampleGuardrail": representative_ok,
        "candidateOrderPreserved": candidate_ids == source_ids,
        "sourceTraceable": all(
            step.get("sourceEvidenceRefs") for step in steps),
        "noMcpCalls": drilldown.get("policyConstraints", {}).get(
            "renderDocMcpCalls") == 0 and drilldown.get(
            "policyConstraints", {}).get("unrealMcpCalls") == 0,
        "sourcePlanNotMutated": source_snapshot == source_plan,
        "noSamplingCounts": not any(token in text
                                    for token in FORBIDDEN_SAMPLING_TOKENS),
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    saved = os.path.join(root, "Saved", "TAAgent")
    tools = os.path.join(root, "Tools", "TAAgent")
    return {
        "analysis_plan": os.path.join(saved, "renderdoc_analysis_plan.json"),
        "registry": os.path.join(tools, "renderdoc_operation_registry.json"),
        "output": os.path.join(saved, "renderdoc_drilldown_plan.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="13.2 Pass Drill-down Policy: deterministic "
                    "drill-down recipes (PLAN ONLY).")
    parser.add_argument("--analysis-plan",
                        default=defaults["analysis_plan"],
                        help="Path to renderdoc_analysis_plan.json.")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to renderdoc_operation_registry.json.")
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path.")
    args = parser.parse_args()

    warnings = []
    registry = load_json(args.registry)
    registry_ok, registry_problems = validate_registry_contract(registry)
    if not registry_ok:
        for problem in registry_problems:
            print("ERROR [REGISTRY_INVALID]: %s" % problem)
        sys.exit(1)

    op_by_id = {o["operationId"]: o for o in registry["operations"]}

    source_plan = load_json(args.analysis_plan)
    source_snapshot = copy.deepcopy(source_plan)

    if not validate_analysis_plan(source_plan, warnings):
        plan_status = "invalid"
        candidate_drilldowns = []
        planned_steps = []
    else:
        inventory = source_plan.get("passInventory", [])
        candidates = source_plan.get("investigationCandidates", [])
        attribution = source_plan.get("inputEvidence", {}).get(
            "directObjectAttributionAllowed")

        step_counter = [0]
        candidate_drilldowns = []
        planned_steps = []
        for candidate in candidates:
            drilldown = build_candidate_drilldown(
                candidate, inventory, step_counter, op_by_id,
                attribution, warnings)
            if drilldown["scopeType"] in ("pass", "subsystem") \
                    and drilldown["targetPasses"]:
                pass_steps = []
                for target_pass in drilldown["targetPasses"]:
                    entry = next(e for e in inventory
                                 if e["passId"] == target_pass)
                    pass_steps.extend(build_steps_for_pass(
                        candidate, target_pass, entry["metricFamily"],
                        entry.get("meshDispatchCount"), step_counter,
                        op_by_id, attribution))
                planned_steps.extend(pass_steps)
                drilldown["stepIds"] = [s["stepId"] for s in pass_steps]
            candidate_drilldowns.append(drilldown)

        statuses = [d["drilldownStatus"] for d in candidate_drilldowns]
        if all(s == "ready" for s in statuses) and statuses:
            plan_status = "ready"
        elif any(s in ("ready", "partial") for s in statuses):
            plan_status = "partial"
        else:
            plan_status = "blocked"

    deferred_steps = []
    for drilldown in candidate_drilldowns:
        for evidence_type in drilldown.get("deferredEvidenceTypes", []):
            gap = GAP_DEFERRAL.get(evidence_type, {})
            deferred_steps.append({
                "candidateId": drilldown["candidateId"],
                "evidenceType": evidence_type,
                "deferredReasonCode": drilldown.get("deferredReasonCode")
                or gap.get("reasonCode"),
                "deferredTo": drilldown.get("deferredTo")
                or gap.get("deferredTo"),
            })

    drilldown_plan = {
        "schemaVersion": 1,
        "reportType": "renderdoc_drilldown_plan",
        "planStatus": plan_status,
        "sourceAnalysisPlan": {
            "planStatus": source_plan.get("planStatus"),
            "candidateCount": len(source_plan.get(
                "investigationCandidates", [])),
            "passInventoryCount": len(source_plan.get("passInventory", [])),
        },
        "operationRegistryStatus": {
            "operationCount": len(registry["operations"]),
            "verifiedOperationCount": len(
                [o for o in registry["operations"] if o.get("verified")]),
            "registryContractValid": registry_ok,
        },
        "candidateDrilldowns": candidate_drilldowns,
        "plannedSteps": planned_steps,
        "deferredSteps": deferred_steps,
        "policyConstraints": {
            "planOnly": True,
            "renderDocMcpCalls": 0,
            "unrealMcpCalls": 0,
            "renderDocTraversal": False,
            "budgetControlled": True,
            "noSamplingCounts": True,
            "noCrossFamilyRanking": True,
            "noObjectCausality": True,
        },
        "plannerWarnings": warnings,
        "validation": {},
    }
    drilldown_plan["validation"] = build_validation(
        source_plan, drilldown_plan, source_snapshot, source_plan,
        registry)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(drilldown_plan, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("planStatus: %s" % drilldown_plan["planStatus"])
    print("candidateDrilldowns: %d" % len(candidate_drilldowns))
    print("plannedSteps: %d" % len(planned_steps))
    print("deferredSteps: %d" % len(deferred_steps))
    for drilldown in candidate_drilldowns:
        print("  [%s] %s -> %d steps (targets: %s)"
              % (drilldown["drilldownStatus"], drilldown["candidateId"],
                 len(drilldown["stepIds"]),
                 drilldown.get("targetPasses") or "-"))
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
