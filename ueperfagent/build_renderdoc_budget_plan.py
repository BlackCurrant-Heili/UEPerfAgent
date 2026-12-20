#!/usr/bin/env python3
r"""build_renderdoc_budget_plan.py - 13.3 Tool-call Budget / Stop
Conditions (13.3.1 hardened).

Deterministic PLAN-ONLY budget allocator. Never calls any MCP.

13.3.1 call-unit semantics:
  - Representative steps are PRODUCER steps: exactly ONE enumeration
    call (list_draws / list_events ...) + zero-call stable selection
    that yields selectedEventIds. The sample budget controls HOW MANY
    events are selected, never how many enumeration calls happen.
  - Per-selected-event secondary operations (get_draw_info etc.)
    cost one call unit per selected event.
  - Consumer steps (pipeline_state / shader / resources / ...) fan
    out over the producer's selectedEventIds collection.
  - Consumers are scheduled ONLY when their producer chain has a
    scheduled producer with a legal selection contract
    (scheduledPrerequisiteClosure); otherwise PREREQUISITE_NOT_SCHEDULED.
  - Conditional atoms: one atom per real MCP operation; maxInvocations
    == conditionalMaxCallCost; scheduledInvocations == 0; per-candidate
    and global conditional reserves are accumulated, never double
    counted.
"""

import argparse
import copy
import json
import os
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PLANNING_DEFER_REASON_CODES = (
    "GLOBAL_CALL_BUDGET_EXHAUSTED",
    "GLOBAL_BUDGET_EXHAUSTED_DURING_COVERAGE",
    "CANDIDATE_CALL_BUDGET_EXHAUSTED",
    "CALL_COST_MODEL_UNKNOWN",
    "UNSUPPORTED_OPERATION",
    "CANDIDATE_DEFERRED",
    "CANDIDATE_BLOCKED",
    "PREREQUISITE_NOT_SCHEDULED",
)

RUNTIME_STOP_REASON_CODES = (
    "NO_MATCHING_ACTIONS",
    "EMPTY_OPERATION_RESULT",
    "PREREQUISITE_FAILED",
    "BINDING_RESOLUTION_FAILED",
    "UNSUPPORTED_OPERATION",
    "CALL_COST_MODEL_UNKNOWN",
    "MAX_REPRESENTATIVE_SAMPLES_REACHED",
    "CONDITIONAL_TRIGGER_NOT_MET",
    "CANDIDATE_BLOCKED",
    "CANDIDATE_DEFERRED",
    "BRANCH_EXHAUSTED",
    "GLOBAL_CALL_BUDGET_EXHAUSTED",
    "CANDIDATE_CALL_BUDGET_EXHAUSTED",
)

CONDITIONAL_MAX_SAMPLES_KEY = {
    "shader": "maxShaderSamplesPerBranch",
    "resources": "maxResourceSamplesPerBranch",
    "render_targets": "maxRenderTargetSamplesPerBranch",
    "representative_mesh_dispatches": "maxMeshDispatchSamplesPerBranch",
}

REPRESENTATIVE_EVIDENCE = ("representative_draws",
                           "representative_dispatches")

FORBIDDEN_SEVERITY_KEYS = ("severity", "performanceSeverity",
                           "estimatedGPUCost", "bottleneck")
FORBIDDEN_RANDOM_TOKENS = ("random", "uuid", "shuffle")
DETERMINISTIC_SAMPLING_POLICIES = ("stable_even_spread",)


# ---------------------------------------------------------------------------
# Loading / validation
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def validate_budget_policy(policy):
    problems = []
    global_budget = policy.get("globalHardCallBudget")
    if not isinstance(global_budget, int) or global_budget < 1:
        problems.append("globalHardCallBudget must be int >= 1")
    per = policy.get("perCandidateHardCallBudget") or {}
    for key in ("high", "medium", "low"):
        value = per.get(key)
        if not isinstance(value, int) or value < 1:
            problems.append("perCandidateHardCallBudget.%s must be int >= 1"
                            % key)
    if problems:
        return False, problems
    if not (per["high"] >= per["medium"] >= per["low"]):
        problems.append("high >= medium >= low violated")
    samples = policy.get("representativeSamplesPerBranch") or {}
    for key in ("high", "medium", "low"):
        value = samples.get(key)
        if not isinstance(value, int) or value < 1:
            problems.append("representativeSamplesPerBranch.%s must be "
                            "int >= 1" % key)
    baseline = policy.get("baselineSamplesPerBranch")
    if not isinstance(baseline, int) or baseline < 1:
        problems.append("baselineSamplesPerBranch must be int >= 1")
    conditional = policy.get("conditionalDeepDive") or {}
    for key in ("maxShaderSamplesPerBranch",
                "maxResourceSamplesPerBranch",
                "maxRenderTargetSamplesPerBranch",
                "maxMeshDispatchSamplesPerBranch"):
        value = conditional.get(key)
        if not isinstance(value, int) or value < 0:
            problems.append("conditionalDeepDive.%s must be int >= 0" % key)
    if conditional.get("autoExecuteByDefault") not in (True, False):
        problems.append("conditionalDeepDive.autoExecuteByDefault must "
                        "be bool")
    if policy.get("samplingPolicy") not in DETERMINISTIC_SAMPLING_POLICIES:
        problems.append("samplingPolicy must be one of %r"
                        % (DETERMINISTIC_SAMPLING_POLICIES,))
    positions = policy.get("samplingPositions") or {}
    max_sample = max(samples.values())
    for k in range(1, max_sample + 1):
        values = positions.get(str(k))
        if not isinstance(values, list) or len(values) != k:
            problems.append("samplingPositions.%d missing/invalid" % k)
            continue
        if not all(isinstance(v, (int, float)) and 0 < v < 1
                   for v in values):
            problems.append("samplingPositions.%d out of (0,1)" % k)
            continue
        if values != sorted(values) or len(set(values)) != len(values):
            problems.append("samplingPositions.%d not strictly ascending"
                            % k)
    return (not problems), problems


def validate_source_plan(plan, warnings):
    if not isinstance(plan, dict):
        return False
    if plan.get("schemaVersion") != 1:
        return False
    if plan.get("reportType") != "renderdoc_drilldown_plan":
        return False
    if plan.get("planStatus") not in ("ready", "partial", "blocked",
                                      "invalid"):
        return False
    steps = plan.get("plannedSteps")
    drilldowns = plan.get("candidateDrilldowns")
    if not isinstance(steps, list) or not isinstance(drilldowns, list):
        return False
    validation = plan.get("validation") or {}
    for key in ("dependencyGraphAcyclic", "bindingContractValid",
                "branchBindingIsolation", "operationRegistryValid",
                "operationMetricCompatibility",
                "secondaryOperationCompatibility",
                "representativeSampleGuardrail"):
        if validation.get(key) is False:
            warnings.append({"code": "SOURCE_PLAN_VALIDATION_FAILED",
                             "detail": "13.2 validation.%s is false" % key})
            return False
    return True


def validate_source_structures(plan):
    """Split structural checks (13.3.1): each dimension reported
    separately."""
    problems = {
        "stepIdsUnique": [],
        "prerequisitesExist": [],
        "candidateRefsValid": [],
        "executionSupportValid": [],
    }
    steps = plan.get("plannedSteps", [])
    by_id = {}
    seen = set()
    for step in steps:
        sid = step.get("stepId")
        if not isinstance(sid, str) or not sid or sid in seen:
            problems["stepIdsUnique"].append(sid)
            continue
        seen.add(sid)
        by_id[sid] = step
        if step.get("executionSupport") not in ("supported", "conditional",
                                                "deferred",
                                                "unsupported_by_current_mcp"):
            problems["executionSupportValid"].append(sid)
    for step in steps:
        for prereq in step.get("prerequisiteStepIds", []):
            if prereq not in by_id:
                problems["prerequisitesExist"].append(
                    "%s->%s" % (step.get("stepId"), prereq))
    known_candidates = {d["candidateId"]
                        for d in plan.get("candidateDrilldowns", [])}
    for step in steps:
        if step.get("candidateId") not in known_candidates:
            problems["candidateRefsValid"].append(step.get("stepId"))
    return problems


# ---------------------------------------------------------------------------
# Cost model (13.3.1 semantics)
# ---------------------------------------------------------------------------

def is_representative_producer(step):
    return step.get("evidenceType") in REPRESENTATIVE_EVIDENCE and any(
        b.get("name") == "selectedEventIds"
        and b.get("origin") == "budget_selection"
        for b in step.get("producedBindings", []))


def step_cost_model(step, registry):
    """Returns (ok, model). Model semantics distinguish enumerate /
    select / fan-out. Representative producers: enumeration once +
    zero-call selection + per-selected-event secondary cost."""
    op_by_id = {o["operationId"]: o for o in registry["operations"]}
    primary = op_by_id.get(step.get("operationId"))
    secondary_ops = [op_by_id.get(o) for o in
                     step.get("secondaryOperationIds", [])]
    if primary is None or any(o is None for o in secondary_ops):
        return False, None
    if primary.get("verified") is not True or any(
            o.get("verified") is not True for o in secondary_ops):
        return False, None

    fan = step.get("fanOutBinding")
    producer = is_representative_producer(step)

    once_secondary = 0
    per_event_secondary = 0
    for op in secondary_ops:
        contract = op.get("inputContract", {})
        requires_event = contract.get("eventId") in ("required", "optional")
        if requires_event:
            per_event_secondary += 1
        else:
            once_secondary += 1

    if producer:
        return True, {
            "status": "known",
            "costModelKind": "representative_producer",
            "enumerationCallCost": 1,
            "selectionCallCost": 0,
            "primaryPerSelectedEventCost": 0,
            "secondaryPerSelectedEventCost": per_event_secondary,
            "onceSecondaryCost": once_secondary,
        }

    if isinstance(fan, dict):
        return True, {
            "status": "known",
            "costModelKind": "fan_out_consumer",
            "enumerationCallCost": 0,
            "selectionCallCost": 0,
            "primaryPerSelectedEventCost": 1,
            "secondaryPerSelectedEventCost": per_event_secondary,
            "onceSecondaryCost": once_secondary,
        }

    if per_event_secondary > 0:
        # event-dependent secondary without any event source.
        return True, {"status": "unknown"}

    return True, {
        "status": "known",
        "costModelKind": "once",
        "enumerationCallCost": 0,
        "selectionCallCost": 0,
        "primaryPerSelectedEventCost": 0,
        "secondaryPerSelectedEventCost": 0,
        "onceSecondaryCost": once_secondary,
        "primaryOnceCost": 1,
    }


# ---------------------------------------------------------------------------
# Allocation
# ---------------------------------------------------------------------------

def allocate(plan, registry, policy):
    op_by_id = {o["operationId"]: o for o in registry["operations"]}
    steps = plan.get("plannedSteps", [])
    drilldowns = plan.get("candidateDrilldowns", [])
    drilldown_by_id = {d["candidateId"]: d for d in drilldowns}

    global_budget = policy["globalHardCallBudget"]
    per_candidate = policy["perCandidateHardCallBudget"]
    samples = policy["representativeSamplesPerBranch"]
    baseline = policy["baselineSamplesPerBranch"]
    conditional_policy = policy["conditionalDeepDive"]
    positions = policy["samplingPositions"]

    steps_by_candidate = {}
    for step in steps:
        steps_by_candidate.setdefault(step["candidateId"], []).append(step)

    scheduled_atoms = []
    conditional_atoms = []
    deferred_records = {}  # (candidateId, stepId, reasonCode) -> record
    candidate_budgets = []
    used_by_candidate = {}
    conditional_reserved = {}
    total_used = [0]
    total_conditional = [0]
    atom_counter = [0]
    scheduled_steps = {}  # stepId -> selection contract info

    def add_deferred(cid, step_id, reason, phase):
        key = (cid, step_id, reason)
        if key not in deferred_records:
            deferred_records[key] = {
                "candidateId": cid, "stepId": step_id,
                "reasonCode": reason, "attemptedPhases": [],
            }
        deferred_records[key]["attemptedPhases"].append(phase)

    def new_atom(cid, step, phase, mode, invocations, operation_id):
        op = op_by_id[operation_id]
        atom_counter[0] += 1
        return {
            "atomId": "A%03d" % atom_counter[0],
            "stepId": step["stepId"],
            "candidateId": cid,
            "sourceStepId": step["stepId"],
            "operationId": operation_id,
            "mcpToolName": op["mcpToolName"],
            "executionMode": mode,
            "maxInvocations": invocations,
            "scheduledInvocations": invocations if mode != "conditional"
            else 0,
            "budgetPhase": phase,
            "autoExecute": mode != "conditional",
            "activationKey": None,
            "metricFamily": step.get("metricFamily"),
            "branchFamily": step.get("branchFamily"),
            "sourceEvidenceRefs": list(step.get("sourceEvidenceRefs", [])),
            "selectionPolicy": policy["samplingPolicy"],
        }

    def selection_contract(cid, step, sample_count):
        return {
            "stepId": step["stepId"],
            "maxSelectedEvents": sample_count,
            "selectionPolicy": policy["samplingPolicy"],
            "selectionPositions": positions.get(
                str(sample_count),
                positions.get("1", [0.5])),
            "selectionProduces": "selectedEventIds",
        }

    def spend(cid, amount):
        priority = drilldown_by_id[cid].get("investigationPriority",
                                            "medium")
        if used_by_candidate.get(cid, 0) + amount > per_candidate[priority]:
            return False
        if total_used[0] + amount > global_budget:
            return False
        used_by_candidate[cid] = used_by_candidate.get(cid, 0) + amount
        total_used[0] += amount
        return True

    def schedule_step(cid, step, phase, sample_count):
        """Schedules a step's real MCP invocation atoms. Returns
        (ok, reason). Producer steps get one enumeration atom plus
        per-event secondary atoms plus a selection contract; consumers
        get fan-out atoms."""
        if step.get("executionSupport") == "unsupported_by_current_mcp":
            return False, "UNSUPPORTED_OPERATION"
        if step.get("executionSupport") == "deferred":
            return False, "CANDIDATE_DEFERRED"
        if step.get("stepId") in scheduled_steps:
            return True, None

        model_ok, model = step_cost_model(step, registry)
        if not model_ok:
            return False, "UNSUPPORTED_OPERATION"
        if model["status"] == "unknown":
            return False, "CALL_COST_MODEL_UNKNOWN"

        is_conditional = step.get("executionSupport") == "conditional" \
            and step["evidenceType"] in ("shader", "resources",
                                         "render_targets",
                                         "representative_mesh_dispatches")

        # --- prerequisite closure --------------------------------
        fan = step.get("fanOutBinding")
        if isinstance(fan, dict):
            source = fan.get("sourceStepId")
            if source not in scheduled_steps:
                return False, "PREREQUISITE_NOT_SCHEDULED"
        for prereq in step.get("prerequisiteStepIds", []):
            if prereq not in scheduled_steps and prereq != step["stepId"]:
                return False, "PREREQUISITE_NOT_SCHEDULED"

        if is_conditional:
            key = CONDITIONAL_MAX_SAMPLES_KEY.get(
                step["evidenceType"], "maxShaderSamplesPerBranch")
            max_invocations = conditional_policy.get(key, 1)
            # per-candidate conditional reserve accumulation
            priority = drilldown_by_id[cid].get("investigationPriority",
                                                "medium")
            candidate_remaining = per_candidate[priority] - \
                (used_by_candidate.get(cid, 0)
                 + conditional_reserved.get(cid, 0))
            global_remaining = global_budget - (total_used[0]
                                                + total_conditional[0])
            allowed = min(max_invocations, max(0, candidate_remaining),
                          max(0, global_remaining))
            if allowed <= 0:
                return False, "CANDIDATE_CALL_BUDGET_EXHAUSTED" \
                    if candidate_remaining <= 0 \
                    else "GLOBAL_CALL_BUDGET_EXHAUSTED"
            # one atom per real MCP operation; each atom counts only
            # its own invocation units.
            conditional_atoms.append({
                **new_atom(cid, step, "phase4_conditional", "conditional",
                           allowed, step["operationId"]),
                "maxInvocations": allowed,
                "scheduledInvocations": 0,
                "conditionalMaxCallCost": allowed,
                "autoExecute": False,
                "activationKey": "need.%s_detail" % step["evidenceType"],
                "triggerPolicy":
                    "explicit_rule_or_user_trigger_required",
            })
            conditional_reserved[cid] = conditional_reserved.get(cid, 0) \
                + allowed
            total_conditional[0] += allowed
            for secondary in step.get("secondaryOperationIds", []):
                contract = op_by_id[secondary].get("inputContract", {})
                if contract.get("eventId") not in ("required", "optional"):
                    continue
                secondary_allowed = min(allowed, max(
                    0, per_candidate[priority]
                    - (used_by_candidate.get(cid, 0)
                       + conditional_reserved.get(cid, 0))),
                    max(0, global_budget - (total_used[0]
                                            + total_conditional[0])))
                if secondary_allowed <= 0:
                    break
                conditional_atoms.append({
                    **new_atom(cid, step, "phase4_conditional",
                               "conditional", secondary_allowed,
                               secondary),
                    "maxInvocations": secondary_allowed,
                    "scheduledInvocations": 0,
                    "conditionalMaxCallCost": secondary_allowed,
                    "autoExecute": False,
                    "activationKey": "need.%s_detail"
                    % step["evidenceType"],
                    "triggerPolicy":
                        "explicit_rule_or_user_trigger_required",
                })
                conditional_reserved[cid] = \
                    conditional_reserved.get(cid, 0) + secondary_allowed
                total_conditional[0] += secondary_allowed
            return False, "CONDITIONAL_TRIGGER_NOT_MET"

        if model["costModelKind"] == "representative_producer":
            # one enumeration call + zero-call selection + per-event
            # secondary atoms (sample_count events).
            cost = model["enumerationCallCost"] \
                + model["onceSecondaryCost"] \
                + sample_count * model["secondaryPerSelectedEventCost"]
            if not spend(cid, cost):
                return False, "GLOBAL_CALL_BUDGET_EXHAUSTED" \
                    if total_used[0] >= global_budget else \
                    "CANDIDATE_CALL_BUDGET_EXHAUSTED"
            enum_atom = new_atom(cid, step, phase, "once", 1,
                                 step["operationId"])
            enum_atom["selectionBudget"] = selection_contract(
                cid, step, sample_count)
            scheduled_atoms.append(enum_atom)
            for secondary in step.get("secondaryOperationIds", []):
                contract = op_by_id[secondary].get("inputContract", {})
                if contract.get("eventId") in ("required", "optional"):
                    scheduled_atoms.append(new_atom(
                        cid, step, phase, "per_selected_event",
                        sample_count, secondary))
                else:
                    scheduled_atoms.append(new_atom(
                        cid, step, phase, "once", 1, secondary))
            scheduled_steps[step["stepId"]] = selection_contract(
                cid, step, sample_count)
            return True, None

        if model["costModelKind"] == "fan_out_consumer":
            fan_source = fan["sourceStepId"]
            source_contract = scheduled_steps[fan_source]
            event_count = source_contract["maxSelectedEvents"]
            cost = event_count * (model["primaryPerSelectedEventCost"]
                                  + model["secondaryPerSelectedEventCost"]) \
                + model["onceSecondaryCost"]
            if not spend(cid, cost):
                return False, "GLOBAL_CALL_BUDGET_EXHAUSTED" \
                    if total_used[0] >= global_budget else \
                    "CANDIDATE_CALL_BUDGET_EXHAUSTED"
            scheduled_atoms.append(new_atom(
                cid, step, phase, "per_selected_event", event_count,
                step["operationId"]))
            for secondary in step.get("secondaryOperationIds", []):
                contract = op_by_id[secondary].get("inputContract", {})
                if contract.get("eventId") in ("required", "optional"):
                    scheduled_atoms.append(new_atom(
                        cid, step, phase, "per_selected_event",
                        event_count, secondary))
                else:
                    scheduled_atoms.append(new_atom(
                        cid, step, phase, "once", 1, secondary))
            scheduled_steps[step["stepId"]] = {
                "stepId": step["stepId"], "fanOutSource": fan_source}
            return True, None

        # once
        cost = model["primaryOnceCost"] + model["onceSecondaryCost"]
        if not spend(cid, cost):
            return False, "GLOBAL_CALL_BUDGET_EXHAUSTED" \
                if total_used[0] >= global_budget else \
                "CANDIDATE_CALL_BUDGET_EXHAUSTED"
        scheduled_atoms.append(new_atom(cid, step, phase, "once", 1,
                                        step["operationId"]))
        for secondary in step.get("secondaryOperationIds", []):
            scheduled_atoms.append(new_atom(cid, step, phase, "once", 1,
                                            secondary))
        scheduled_steps[step["stepId"]] = {"stepId": step["stepId"]}
        return True, None

    def chain_order(step):
        evidence = step.get("evidenceType")
        branch = step.get("branchFamily")
        base = {"pass_structure": 0,
                "representative_draws": 1,
                "representative_dispatches": 1,
                "representative_mesh_dispatches": 1,
                "pipeline_state": 2,
                "shader": 3, "resources": 4, "render_targets": 5}
        return (base.get(evidence, 9),
                1 if branch == "compute" else 0,
                step["targetPassId"])

    def schedule_branch_chain(cid, pass_id, branch, sample_count, phase,
                              steps_c):
        """context -> representative producer -> pipeline, gated on
        producer success."""
        context = next((s for s in steps_c
                        if s["evidenceType"] == "pass_structure"
                        and s["targetPassId"] == pass_id), None)
        if context is not None and context["stepId"] not in scheduled_steps:
            ok, reason = schedule_step(cid, context, phase, sample_count)
            if not ok:
                add_deferred(cid, context["stepId"],
                             reason or "GLOBAL_BUDGET_EXHAUSTED_DURING_"
                             "COVERAGE", phase)
                return False
        def effective_branch(step):
            return step.get("branchFamily") or (
                "draw" if step["evidenceType"] == "representative_draws"
                else "compute")
        rep = next((s for s in steps_c
                    if s["evidenceType"] in REPRESENTATIVE_EVIDENCE
                    and s["targetPassId"] == pass_id
                    and effective_branch(s) == branch), None)
        if rep is None:
            return False
        ok, reason = schedule_step(cid, rep, phase, sample_count)
        if not ok:
            add_deferred(cid, rep["stepId"],
                         reason or "GLOBAL_BUDGET_EXHAUSTED_DURING_COVERAGE",
                         phase)
            return False
        pipeline = next((s for s in steps_c
                         if s["evidenceType"] == "pipeline_state"
                         and s["targetPassId"] == pass_id
                         and effective_branch(s) == branch), None)
        if pipeline is not None:
            ok, reason = schedule_step(cid, pipeline, phase, sample_count)
            if not ok:
                add_deferred(cid, pipeline["stepId"],
                             reason or "PREREQUISITE_NOT_SCHEDULED", phase)
        return True

    # --- Phase 1: coverage floor --------------------------------
    floor_candidates = []
    for drilldown in drilldowns:
        cid = drilldown["candidateId"]
        if drilldown["drilldownStatus"] in ("deferred", "blocked"):
            continue
        steps_c = sorted(steps_by_candidate.get(cid, []),
                         key=chain_order)
        if not steps_c:
            continue
        first_pass = steps_c[0]["targetPassId"]
        first_branch = next((s.get("branchFamily") or
                             ("draw" if s["evidenceType"]
                              == "representative_draws" else "compute")
                             for s in steps_c
                             if s["evidenceType"]
                             in REPRESENTATIVE_EVIDENCE), None)
        ok_chain = schedule_branch_chain(
            cid, first_pass, first_branch, baseline,
            "phase1_coverage", steps_c)
        if ok_chain:
            floor_candidates.append(cid)
        else:
            add_deferred(cid, "coverage_floor",
                         "GLOBAL_BUDGET_EXHAUSTED_DURING_COVERAGE",
                         "phase1_coverage")

    # --- Phase 2: breadth (other pass, branch pairs) -------------
    covered_pairs = set()
    for atom in scheduled_atoms:
        for step in steps_by_candidate.get(atom["candidateId"], []):
            if step["stepId"] == atom["stepId"] \
                    and step["evidenceType"] == "pass_structure":
                branch = step.get("branchFamily")
                covered_pairs.add((step["targetPassId"], branch))
    for drilldown in drilldowns:
        cid = drilldown["candidateId"]
        if drilldown["drilldownStatus"] in ("deferred", "blocked"):
            continue
        steps_c = sorted(steps_by_candidate.get(cid, []),
                         key=chain_order)
        # representative steps define the branch pairs
        for rep in [s for s in steps_c
                    if s["evidenceType"] in REPRESENTATIVE_EVIDENCE]:
            branch = rep.get("branchFamily") or (
                "draw" if rep["evidenceType"] == "representative_draws"
                else "compute")
            pair = (rep["targetPassId"], branch)
            if pair in covered_pairs:
                continue
            schedule_branch_chain(cid, rep["targetPassId"], branch,
                                  baseline, "phase2_breadth", steps_c)
            covered_pairs.add(pair)

    # --- Phase 3: sample expansion -------------------------------
    for drilldown in drilldowns:
        cid = drilldown["candidateId"]
        if drilldown["drilldownStatus"] in ("deferred", "blocked"):
            continue
        priority = drilldown.get("investigationPriority", "medium")
        sample_budget = samples.get(priority, samples["medium"])
        if sample_budget <= baseline:
            continue
        steps_c = steps_by_candidate.get(cid, [])
        for step in sorted(steps_c, key=chain_order):
            if step["evidenceType"] not in REPRESENTATIVE_EVIDENCE:
                continue
            if step["stepId"] not in scheduled_steps:
                continue
            extra = sample_budget - baseline
            if extra <= 0:
                continue
            branch = step.get("branchFamily") or (
                "draw" if step["evidenceType"] == "representative_draws"
                else "compute")
            # Total extra cost = per-event atoms of the producer step
            # + per-event atoms of the pipeline step. The expansion is
            # all-or-nothing: partial expansion is not allowed.
            affected = [a for a in scheduled_atoms
                        if a["candidateId"] == cid
                        and a["stepId"] == step["stepId"]
                        and a["executionMode"] == "per_selected_event"]
            pipeline = next((s for s in steps_c
                             if s["evidenceType"] == "pipeline_state"
                             and s["targetPassId"] == step["targetPassId"]
                             and s.get("branchFamily") == branch), None)
            if pipeline is not None \
                    and pipeline["stepId"] in scheduled_steps:
                affected += [a for a in scheduled_atoms
                             if a["candidateId"] == cid
                             and a["stepId"] == pipeline["stepId"]]
            total_extra = extra * len(affected)
            if total_extra <= 0:
                continue
            cap = per_candidate.get(priority, per_candidate["medium"])
            if used_by_candidate.get(cid, 0) + total_extra > cap:
                continue
            if total_used[0] + total_extra > global_budget:
                continue
            # Apply (all-or-nothing).
            used_by_candidate[cid] = used_by_candidate.get(cid, 0) \
                + total_extra
            total_used[0] += total_extra
            contract = scheduled_steps[step["stepId"]]
            contract["maxSelectedEvents"] = sample_budget
            contract["selectionPositions"] = positions.get(
                str(sample_budget), positions.get("1", [0.5]))
            for atom in scheduled_atoms:
                if atom["candidateId"] == cid \
                        and atom["stepId"] == step["stepId"] \
                        and atom["operationId"] == step["operationId"]:
                    atom["selectionBudget"] = dict(contract)
                    atom["expandedInPhase"] = "phase3_sample_expansion"
            for atom in affected:
                atom["maxInvocations"] = sample_budget
                atom["scheduledInvocations"] = sample_budget
                atom["expandedInPhase"] = "phase3_sample_expansion"

    # --- Phase 4: conditional (schedule_step handles reserve) -----
    for drilldown in drilldowns:
        cid = drilldown["candidateId"]
        if drilldown["drilldownStatus"] in ("deferred", "blocked"):
            continue
        steps_c = sorted(steps_by_candidate.get(cid, []),
                         key=chain_order)
        for step in steps_c:
            if step["evidenceType"] not in ("shader", "resources",
                                            "render_targets",
                                            "representative_mesh_dispatches"):
                continue
            schedule_step(cid, step, "phase4_conditional", baseline)

    # --- candidate budget records --------------------------------
    for drilldown in drilldowns:
        cid = drilldown["candidateId"]
        priority = drilldown.get("investigationPriority", "medium")
        cap = per_candidate.get(priority, per_candidate["medium"])
        used = used_by_candidate.get(cid, 0)
        reserved = conditional_reserved.get(cid, 0)
        sched_ids = sorted({a["stepId"] for a in scheduled_atoms
                            if a["candidateId"] == cid})
        cond_ids = sorted({a["stepId"] for a in conditional_atoms
                           if a["candidateId"] == cid})
        stop_codes = []
        if drilldown["drilldownStatus"] == "deferred":
            stop_codes.append("CANDIDATE_DEFERRED")
        elif drilldown["drilldownStatus"] == "blocked":
            stop_codes.append("CANDIDATE_BLOCKED")
        if used >= cap:
            stop_codes.append("CANDIDATE_CALL_BUDGET_EXHAUSTED")
        candidate_budgets.append({
            "candidateId": cid,
            "investigationPriority": priority,
            "hardCallBudget": cap,
            "scheduledCalls": used,
            "conditionalReservedCalls": reserved,
            "remainingCandidateCalls": max(0, cap - used),
            "representativeSampleBudget": samples.get(
                priority, samples["medium"]),
            "scheduledStepIds": sched_ids,
            "conditionalStepIds": cond_ids,
            "deferredStepIds": sorted({r["stepId"] for r in
                                      deferred_records.values()
                                      if r["candidateId"] == cid}),
            "stopReasonCodes": stop_codes,
        })

    summary = {
        "globalHardCallBudget": global_budget,
        "scheduledCalls": total_used[0],
        "remainingCalls": max(0, global_budget - total_used[0]),
        "conditionalMaxAdditionalCalls": total_conditional[0],
        "readyCandidateCount": len([d for d in drilldowns
                                    if d["drilldownStatus"] == "ready"]),
        "blockedCandidateCount": len([d for d in drilldowns
                                      if d["drilldownStatus"] == "blocked"]),
        "deferredCandidateCount": len([d for d in drilldowns
                                       if d["drilldownStatus"]
                                       == "deferred"]),
        "samplingPolicy": policy["samplingPolicy"],
        "samplingPositions": dict(positions),
    }

    deferred_by_budget = list(deferred_records.values())

    return (candidate_budgets, scheduled_atoms, conditional_atoms,
            deferred_by_budget, summary, scheduled_steps)


# ---------------------------------------------------------------------------
# Runtime stop-policy contract
# ---------------------------------------------------------------------------

def build_runtime_stop_policy():
    return {
        "runtimeStopReasonCodeEnum": list(RUNTIME_STOP_REASON_CODES),
        "rules": [
            {"when": "representative enumeration returns no actions",
             "then": "NO_MATCHING_ACTIONS",
             "skip": ["pipeline_state", "shader", "resources",
                      "render_targets"]},
            {"when": "a prerequisite step failed or produced no usable "
                     "output",
             "then": "PREREQUISITE_FAILED",
             "skip": ["all dependent fan-out chains"]},
            {"when": "a symbolic binding cannot be resolved",
             "then": "BINDING_RESOLUTION_FAILED",
             "skip": ["the affected branch"]},
            {"when": "an operation is unsupported_by_current_mcp",
             "then": "UNSUPPORTED_OPERATION",
             "skip": ["that operation only"]},
            {"when": "scheduled calls reach the global hard budget",
             "then": "GLOBAL_CALL_BUDGET_EXHAUSTED",
             "skip": ["everything remaining"]},
            {"when": "a candidate reaches its own hard budget",
             "then": "CANDIDATE_CALL_BUDGET_EXHAUSTED",
             "skip": ["remaining steps of that candidate"]},
            {"when": "a conditional activation key is not triggered",
             "then": "CONDITIONAL_TRIGGER_NOT_MET",
             "skip": ["conditional atoms only"]},
        ],
        "stopIsNotPerformanceConclusion": True,
        "duplicateEventGuardrail": (
            "The same eventId counts once; actual samples may be below "
            "max and must never be padded with duplicate events."),
    }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def build_validation(plan, source_snapshot, source_plan, policy,
                     registry):
    def walk_keys(value):
        if isinstance(value, dict):
            for key, child in value.items():
                yield key
                yield from walk_keys(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk_keys(child)

    keys = list(walk_keys(plan))
    text = json.dumps(plan, ensure_ascii=False).lower()

    policy_ok, _ = validate_budget_policy(policy)
    problems = validate_source_structures(source_plan)
    summary = plan.get("budgetSummary", {})
    atoms = plan.get("executionAtoms", [])
    conditional_atoms = plan.get("conditionalAtoms", [])
    registry_ids = {o["operationId"]: o for o in registry["operations"]}

    global_ok = summary.get("scheduledCalls", 0) <= \
        summary.get("globalHardCallBudget", 0)
    candidate_ok = all(
        b.get("scheduledCalls", 0) <= b.get("hardCallBudget", 0)
        for b in plan.get("candidateBudgets", []))
    conditional_global_ok = (summary.get("scheduledCalls", 0)
                             + summary.get("conditionalMaxAdditionalCalls",
                                           0)) \
        <= summary.get("globalHardCallBudget", 0)
    conditional_candidate_ok = all(
        b.get("scheduledCalls", 0) + b.get("conditionalReservedCalls", 0)
        <= b.get("hardCallBudget", 0)
        for b in plan.get("candidateBudgets", []))
    mode_ok = all(
        (a["executionMode"] == "once"
         and a["maxInvocations"] == 1
         and a["scheduledInvocations"] in (0, 1))
        or (a["executionMode"] == "per_selected_event"
            and a["scheduledInvocations"] <= a["maxInvocations"])
        or (a["executionMode"] == "conditional"
            and a["scheduledInvocations"] == 0)
        for a in atoms + conditional_atoms)
    enum_once_ok = all(
        a["scheduledInvocations"] == 1
        for a in atoms
        if a["executionMode"] == "once" and a.get("selectionBudget"))
    # producer scheduled + consumer scheduled closure. Producer-step
    # atoms (enumeration + per-event secondary of the producer itself)
    # are exempt: the closure rule applies to consumer steps only.
    producer_steps = {a["stepId"] for a in atoms if a.get("selectionBudget")}
    step_by_id = {s["stepId"]: s for s in source_plan.get("plannedSteps",
                                                          [])}
    closure_ok = True
    for a in atoms:
        step = step_by_id.get(a["stepId"])
        if step is None:
            continue
        fan = step.get("fanOutBinding")
        if not isinstance(fan, dict):
            continue  # producer or once step: not a fan-out consumer
        source = fan.get("sourceStepId")
        if source not in producer_steps:
            closure_ok = False
    deferred_unique = len(plan.get("deferredByBudget", [])) == len({
        (r["candidateId"], r["stepId"], r["reasonCode"])
        for r in plan.get("deferredByBudget", [])})
    deferred_step_unique = all(
        len(b.get("deferredStepIds", []))
        == len(set(b.get("deferredStepIds", [])))
        for b in plan.get("candidateBudgets", []))
    # mixedBranchesIndependent: no combined-branch fields, and every
    # atom of a branch-carrying step must carry the same branchFamily
    # (no cross-branch budget merge).
    step_branch = {}
    for step in source_plan.get("plannedSteps", []):
        if step.get("branchFamily"):
            step_branch[step["stepId"]] = step["branchFamily"]
    mixed_ok = "combined" not in keys and all(
        (a.get("stepId") not in step_branch
         or a.get("branchFamily") == step_branch[a.get("stepId")])
        for a in atoms + conditional_atoms)
    trace_ok = all(
        a.get("candidateId") and a.get("sourceStepId")
        and a.get("operationId") and a.get("mcpToolName")
        and a.get("metricFamily") and a.get("budgetPhase")
        and a.get("sourceEvidenceRefs") for a in atoms + conditional_atoms)
    verified_ok = all(
        registry_ids.get(a["operationId"], {}).get("verified") is True
        for a in atoms)
    conditional_off = all(
        a.get("scheduledInvocations") == 0
        and a.get("autoExecute") is False
        for a in conditional_atoms)
    # conditional atoms: maxInvocations == conditionalMaxCallCost
    cond_cost_ok = all(
        a.get("maxInvocations", 0) == a.get("conditionalMaxCallCost", -1)
        for a in conditional_atoms)
    blocked_zero = all(
        b.get("scheduledCalls") == 0
        for b in plan.get("candidateBudgets", [])
        if "CANDIDATE_BLOCKED" in b.get("stopReasonCodes", [])
        or "CANDIDATE_DEFERRED" in b.get("stopReasonCodes", []))
    # coverage floor chain validity: every floor candidate has at
    # least one complete chain (context+producer+pipeline or
    # context+producer) — expressed as: producer step scheduled.
    floor_candidates = [b["candidateId"] for b in plan["candidateBudgets"]
                        if b["scheduledCalls"] > 0]
    floor_ok = all(
        any(a.get("selectionBudget") for a in atoms
            if a["candidateId"] == cid)
        for cid in floor_candidates)
    positions_ok = (policy.get("samplingPositions") or {}) == \
        (summary.get("samplingPositions") or {})
    sampling_consistent = positions_ok and policy.get("samplingPolicy") \
        in DETERMINISTIC_SAMPLING_POLICIES
    coverage_deterministic = all(
        atoms[i]["budgetPhase"] >= atoms[i - 1]["budgetPhase"]
        for i in range(1, len(atoms))
        if atoms[i]["budgetPhase"].startswith("phase")
        and atoms[i - 1]["budgetPhase"].startswith("phase"))

    return {
        "sourcePlanSchemaValid": validate_source_plan(source_plan, []),
        "sourceStepIdsUnique": not problems["stepIdsUnique"],
        "sourcePrerequisitesExist": not problems["prerequisitesExist"],
        "sourceCandidateRefsValid": not problems["candidateRefsValid"],
        "sourceExecutionSupportValid": not problems[
            "executionSupportValid"],
        "sourceBindingContractValid": source_plan.get(
            "validation", {}).get("bindingContractValid") is not False,
        "sourceOperationCompatibilityValid": source_plan.get(
            "validation", {}).get("operationMetricCompatibility")
            is not False,
        "budgetPolicyValid": policy_ok,
        "globalBudgetRespected": global_ok,
        "candidateBudgetsRespected": candidate_ok,
        "conditionalGlobalBudgetBounded": conditional_global_ok,
        "conditionalCandidateBudgetsBounded": conditional_candidate_ok,
        "conditionalMaxEqualsMaxInvocations": cond_cost_ok,
        "conditionalDefaultOff": conditional_off,
        "scheduledPrerequisiteClosure": closure_ok,
        "coverageFloorChainsValid": floor_ok,
        "executionModeInvocationConsistency": mode_ok,
        "representativeEnumerationOnce": enum_once_ok,
        "sampleBudgetsRespected": all(
            a.get("scheduledInvocations", 0) <= a.get("maxInvocations", 0)
            for a in atoms),
        "mixedBranchesIndependent": mixed_ok,
        "blockedDeferredCandidatesZeroCalls": blocked_zero,
        "executionAtomsTraceable": trace_ok,
        "scheduledOperationsVerified": verified_ok,
        "deferredRecordsUnique": deferred_unique,
        "deferredStepIdsUnique": deferred_step_unique,
        "samplingPolicyConsistent": sampling_consistent,
        "coverageAllocationDeterministic": coverage_deterministic,
        "noCrossFamilyRanking": not any(
            key in keys for key in ("combinedScore", "combinedWork")),
        "noPerformanceSeverityInference": not any(
            key in keys for key in FORBIDDEN_SEVERITY_KEYS),
        "stopPolicyDeterministic": not any(
            token in text for token in FORBIDDEN_RANDOM_TOKENS),
        "noMcpCalls": True,
        "sourcePlanNotMutated": source_snapshot == source_plan,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    saved = os.path.join(root, "Saved", "TAAgent")
    tools = os.path.join(root, "Tools", "TAAgent")
    return {
        "drilldown": os.path.join(saved, "renderdoc_drilldown_plan.json"),
        "registry": os.path.join(tools, "renderdoc_operation_registry.json"),
        "policy": os.path.join(tools, "renderdoc_budget_policy.json"),
        "output": os.path.join(saved, "renderdoc_execution_budget_plan.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="13.3 Tool-call Budget / Stop Conditions "
                    "(PLAN ONLY).")
    parser.add_argument("--drilldown-plan", default=defaults["drilldown"],
                        help="Path to renderdoc_drilldown_plan.json.")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to renderdoc_operation_registry.json.")
    parser.add_argument("--budget-policy", default=defaults["policy"],
                        help="Path to renderdoc_budget_policy.json.")
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path.")
    args = parser.parse_args()

    warnings = []
    policy = load_json(args.budget_policy)
    policy_ok, policy_problems = validate_budget_policy(policy)
    if not policy_ok:
        for problem in policy_problems:
            print("ERROR [BUDGET_POLICY_INVALID]: %s" % problem)
        sys.exit(1)

    registry = load_json(args.registry)
    source_plan = load_json(args.drilldown_plan)
    source_snapshot = copy.deepcopy(source_plan)

    if not validate_source_plan(source_plan, warnings):
        plan_status = "invalid"
        candidate_budgets = []
        scheduled_atoms = []
        conditional_atoms = []
        deferred_by_budget = []
        summary = {}
    else:
        (candidate_budgets, scheduled_atoms, conditional_atoms,
         deferred_by_budget, summary, _scheduled_steps) = allocate(
            source_plan, registry, policy)
        plan_status = "ready"

    budget_plan = {
        "schemaVersion": 1,
        "reportType": "renderdoc_execution_budget_plan",
        "planStatus": plan_status,
        "sourceDrilldownPlan": {
            "planStatus": source_plan.get("planStatus"),
            "plannedStepCount": len(source_plan.get("plannedSteps", [])),
            "candidateCount": len(source_plan.get(
                "candidateDrilldowns", [])),
        },
        "budgetPolicy": policy,
        "budgetSummary": summary,
        "candidateBudgets": candidate_budgets,
        "executionAtoms": scheduled_atoms,
        "conditionalAtoms": conditional_atoms,
        "runtimeStopPolicy": build_runtime_stop_policy(),
        "planningDeferReasonCodeEnum": list(PLANNING_DEFER_REASON_CODES),
        "deferredByBudget": deferred_by_budget,
        "policyWarnings": warnings,
        "validation": {},
        "executorContractNote": (
            "13.4 merges the 13.2 execution contract (inputBindings, "
            "fanOutBinding, producedBindings, prerequisites) with these "
            "13.3 budget atoms into the final executable strategy. "
            "Atoms reference the 13.2 Sxxx steps; they do not duplicate "
            "the full binding contract."),
    }
    budget_plan["validation"] = build_validation(
        budget_plan, source_snapshot, source_plan, policy, registry)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(budget_plan, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("planStatus: %s" % budget_plan["planStatus"])
    print("scheduledCalls: %d / %d (conditionalMaxAdditional: %d)"
          % (summary.get("scheduledCalls", 0),
             summary.get("globalHardCallBudget", 0),
             summary.get("conditionalMaxAdditionalCalls", 0)))
    print("executionAtoms: %d | conditionalAtoms: %d"
          % (len(scheduled_atoms), len(conditional_atoms)))
    for record in candidate_budgets:
        print("  %s [%s]: %d/%d calls (conditionalReserved %d)"
              % (record["candidateId"], record["investigationPriority"],
                 record["scheduledCalls"], record["hardCallBudget"],
                 record["conditionalReservedCalls"]))
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
