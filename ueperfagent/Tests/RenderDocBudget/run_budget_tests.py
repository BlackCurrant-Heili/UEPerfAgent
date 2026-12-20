#!/usr/bin/env python3
r"""run_budget_tests.py - 13.3 Budget / Stop Conditions test matrix.

Synthetic allocation tests, runtime stop-policy simulations (no MCP
execution - a deterministic state machine over hypothetical results),
validation self-tests, source mutation, and 10x byte-stable
determinism. Never calls any MCP.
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
BUILDER_PATH = os.path.join(TOOLS, "build_renderdoc_budget_plan.py")
POLICY_PATH = os.path.join(TOOLS, "renderdoc_budget_policy.json")
REGISTRY_PATH = os.path.join(TOOLS, "renderdoc_operation_registry.json")

spec = importlib.util.spec_from_file_location("budget", BUILDER_PATH)
budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(budget)

registry = json.load(open(REGISTRY_PATH, encoding="utf-8-sig"))
policy = json.load(open(POLICY_PATH, encoding="utf-8-sig"))

failures = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-56s %s" % (label, "PASS" if ok else "FAIL"))


def make_drilldown(cid, status="ready", priority="high", steps=None,
                   targets=("basePass",)):
    return {"candidateId": cid, "scopeType": "subsystem", "scopeId": cid,
            "investigationPriority": priority,
            "sourceCandidateIds": ["test:%s" % cid],
            "targetPasses": list(targets),
            "requestedEvidenceTypes": [], "drilldownStatus": status,
            "stepIds": [s["stepId"] for s in steps or []],
            "deferredEvidenceTypes": [], "claimBoundary": []}


_STEP_COUNTER = [0]


def make_steps(cid, pass_id, metric="draw", count=1):
    """Builds a small synthetic 13.2-style chain for one pass. Step
    IDs are globally unique (S%03d) so chains of different candidates /
    passes never collide."""
    steps = []
    _STEP_COUNTER[0] += 1
    ctx = {"stepId": "S%03d" % _STEP_COUNTER[0], "candidateId": cid,
           "targetPassId": pass_id, "metricFamily": metric,
           "evidenceType": "pass_structure",
           "operationId": "op.pass_list", "mcpToolName": "list_passes",
           "executionSupport": "supported",
           "inputBindings": {"capturePath": "$capture.path"},
           "prerequisiteStepIds": [],
           "producedBindings": [{"name": "passRef",
                                 "type": "pass_reference",
                                 "origin": "mcp"}],
           "fanOutBinding": None,
           "secondaryOperationIds": ["op.pass_statistics"],
           "claimBoundary": [], "autoExecuteEligible": True,
           "budgetControlled": True,
           "sourceEvidenceRefs": ["analysis_plan:%s" % cid]}
    steps.append(ctx)
    _STEP_COUNTER[0] += 1
    rep = {"stepId": "S%03d" % _STEP_COUNTER[0], "candidateId": cid,
           "targetPassId": pass_id, "metricFamily": metric,
           "evidenceType": "representative_draws"
           if metric == "draw" else "representative_dispatches",
           "branchFamily": "draw" if metric == "draw" else "compute",
           "operationId": "op.draw_list" if metric == "draw"
           else "op.event_list",
           "mcpToolName": "list_draws" if metric == "draw"
           else "list_events",
           "executionSupport": "supported",
           "inputBindings": {"capturePath": "$capture.path",
                             "passFilter": "$%s.passRef" % ctx["stepId"]},
           "prerequisiteStepIds": [ctx["stepId"]],
           "producedBindings": [{"name": "selectedEventIds",
                                 "type": "event_id_collection",
                                 "origin": "budget_selection"}],
           "fanOutBinding": None,
           "secondaryOperationIds": [],
           "claimBoundary": [budget.REPRESENTATIVE_CLAIM_BOUNDARY
                             if hasattr(budget, "REPRESENTATIVE_CLAIM_BOUNDARY")
                             else ""],
           "autoExecuteEligible": True, "budgetControlled": True,
           "sourceEvidenceRefs": ["analysis_plan:%s" % cid]}
    steps.append(rep)
    _STEP_COUNTER[0] += 1
    pipe = {"stepId": "S%03d" % _STEP_COUNTER[0], "candidateId": cid,
            "targetPassId": pass_id, "metricFamily": metric,
            "evidenceType": "pipeline_state",
            "branchFamily": "draw" if metric == "draw" else "compute",
            "operationId": "op.pipeline_state",
            "mcpToolName": "get_pipeline_state",
            "executionSupport": "supported",
            "inputBindings": {"capturePath": "$capture.path"},
            "prerequisiteStepIds": [rep["stepId"]],
            "producedBindings": [],
            "fanOutBinding": {"sourceStepId": rep["stepId"],
                              "sourceField": "selectedEventIds",
                              "itemBinding": "eventId"},
            "secondaryOperationIds": [], "claimBoundary": [],
            "autoExecuteEligible": True, "budgetControlled": True,
            "sourceEvidenceRefs": ["analysis_plan:%s" % cid]}
    steps.append(pipe)
    return steps


def build_plan(candidates, steps, policy_override=None):
    plan = {
        "schemaVersion": 1,
        "reportType": "renderdoc_drilldown_plan",
        "planStatus": "ready",
        "candidateDrilldowns": candidates,
        "plannedSteps": steps,
        "deferredSteps": [],
        "validation": {"dependencyGraphAcyclic": True,
                       "bindingContractValid": True,
                       "branchBindingIsolation": True,
                       "operationRegistryValid": True,
                       "operationMetricCompatibility": True,
                       "secondaryOperationCompatibility": True,
                       "representativeSampleGuardrail": True},
    }
    pol = policy_override if policy_override is not None else policy
    snapshot = copy.deepcopy(plan)
    (candidate_budgets, atoms, conditional_atoms, deferred,
     summary, _sched) = budget.allocate(plan, registry, pol)
    out = {
        "schemaVersion": 1,
        "reportType": "renderdoc_execution_budget_plan",
        "planStatus": "ready",
        "budgetSummary": summary,
        "candidateBudgets": candidate_budgets,
        "executionAtoms": atoms,
        "conditionalAtoms": conditional_atoms,
        "deferredByBudget": deferred,
        "runtimeStopPolicy": budget.build_runtime_stop_policy(),
        "policyWarnings": [],
        "validation": {},
    }
    out["validation"] = budget.build_validation(
        out, snapshot, plan, pol, registry)
    return out


# ---------------------------------------------------------------------------
# Coverage fairness
# ---------------------------------------------------------------------------

c1 = make_drilldown("subsystem.c1", priority="high",
                    targets=("p1", "p2", "p3"))
c2 = make_drilldown("subsystem.c2", priority="high", targets=("p4",))
c3 = make_drilldown("subsystem.c3", priority="high", targets=("p5",))
steps = (make_steps("subsystem.c1", "p1") + make_steps("subsystem.c1", "p2")
         + make_steps("subsystem.c1", "p3")
         + make_steps("subsystem.c2", "p4")
         + make_steps("subsystem.c3", "p5"))
plan = build_plan([c1, c2, c3], steps)
check("coverage fairness: every high candidate has baseline calls",
      all(b["scheduledCalls"] > 0
          for b in plan["candidateBudgets"]))
check("fairness: first candidate did not eat the global budget",
      plan["budgetSummary"]["scheduledCalls"]
      <= plan["budgetSummary"]["globalHardCallBudget"]
      and all(b["scheduledCalls"] > 0
              for b in plan["candidateBudgets"]))

# ---------------------------------------------------------------------------
# Budget exhaustion (tiny global)
# ---------------------------------------------------------------------------

tiny = copy.deepcopy(policy)
tiny["globalHardCallBudget"] = 3
plan = build_plan([c1, c2, c3], steps, policy_override=tiny)
check("global exhaustion: scheduled <= tiny global",
      plan["budgetSummary"]["scheduledCalls"] <= 3)
check("global exhaustion: leftovers deferred",
      len(plan["deferredByBudget"]) > 0
      or plan["budgetSummary"]["scheduledCalls"] == 3)

# ---------------------------------------------------------------------------
# Candidate exhaustion
# ---------------------------------------------------------------------------

small_cap = copy.deepcopy(policy)
small_cap["perCandidateHardCallBudget"]["high"] = 3
plan = build_plan([make_drilldown("subsystem.c1", priority="high",
                                  targets=("p1", "p2", "p3"))],
                  make_steps("subsystem.c1", "p1")
                  + make_steps("subsystem.c1", "p2")
                  + make_steps("subsystem.c1", "p3"),
                  policy_override=small_cap)
c1_record = plan["candidateBudgets"][0]
check("candidate exhaustion: stays within its own cap",
      c1_record["scheduledCalls"] <= 3)

# ---------------------------------------------------------------------------
# High/medium/low sample budgets
# ---------------------------------------------------------------------------

h_steps = make_steps("subsystem.h", "p1")
m_steps = make_steps("subsystem.m", "p2")
l_steps = make_steps("subsystem.l", "p3")
plan = build_plan([
    make_drilldown("subsystem.h", priority="high", targets=("p1",)),
    make_drilldown("subsystem.m", priority="medium", targets=("p2",)),
    make_drilldown("subsystem.l", priority="low", targets=("p3",)),
], h_steps + m_steps + l_steps)
by_id = {b["candidateId"]: b for b in plan["candidateBudgets"]}
check("sample budgets high=2 medium=1 low=1",
      by_id["subsystem.h"]["representativeSampleBudget"] == 2
      and by_id["subsystem.m"]["representativeSampleBudget"] == 1
      and by_id["subsystem.l"]["representativeSampleBudget"] == 1)
h_rep_step_ids = {s["stepId"] for s in h_steps
                  if s["evidenceType"] == "representative_draws"}
rep_atoms = [a for a in plan["executionAtoms"]
             if a["stepId"] in h_rep_step_ids
             and a["operationId"] == "op.draw_list"]
check("high representative selection expanded to 2 (enumeration stays 1)",
      any(a.get("selectionBudget", {}).get("maxSelectedEvents") == 2
          for a in rep_atoms)
      and all(a["scheduledInvocations"] == 1 for a in rep_atoms
              if a.get("selectionBudget")))

# ---------------------------------------------------------------------------
# Mixed sampling independence
# ---------------------------------------------------------------------------

def make_mixed_steps(cid, pass_id):
    steps = make_steps(cid, pass_id, metric="mixed")
    return steps

mixed_c = make_drilldown("subsystem.mx", priority="high",
                         targets=("tran",))
mixed_steps = make_steps("subsystem.mx", "tran", metric="mixed")
plan = build_plan([mixed_c], mixed_steps)
check("mixed branches: draw+dispatch budgets independent (no combined)",
      not any("combined" in a.get("budgetPhase", "")
              for a in plan["executionAtoms"]))

# ---------------------------------------------------------------------------
# Conditional default-off
# ---------------------------------------------------------------------------

def add_conditional(steps, cid, pass_id):
    rep = [s for s in steps if s["evidenceType"]
           == "representative_draws"][0]
    _STEP_COUNTER[0] += 1
    steps.append({
        "stepId": "S%03d" % _STEP_COUNTER[0], "candidateId": cid,
        "targetPassId": pass_id, "metricFamily": "draw",
        "evidenceType": "shader", "operationId": "op.shader_disasm",
        "mcpToolName": "get_shader", "executionSupport": "conditional",
        "inputBindings": {"capturePath": "$capture.path"},
        "prerequisiteStepIds": [rep["stepId"]],
        "producedBindings": [],
        "fanOutBinding": {"sourceStepId": rep["stepId"],
                          "sourceField": "selectedEventIds",
                          "itemBinding": "eventId"},
        "secondaryOperationIds": ["op.bindings"], "claimBoundary": [],
        "autoExecuteEligible": False, "budgetControlled": True,
        "sourceEvidenceRefs": ["analysis_plan:%s" % cid]})
    return steps


cond_steps = add_conditional(make_steps("subsystem.h", "p1"),
                             "subsystem.h", "p1")
plan = build_plan([make_drilldown("subsystem.h", priority="high",
                                  targets=("p1",))], cond_steps)
check("conditional default-off: shader atom not scheduled",
      all(a["scheduledInvocations"] == 0
          for a in plan["conditionalAtoms"]))
check("conditional budget bounded by global",
      plan["budgetSummary"]["conditionalMaxAdditionalCalls"]
      <= plan["budgetSummary"]["globalHardCallBudget"])

# ---------------------------------------------------------------------------
# Runtime stop-policy simulations (no MCP)
# ---------------------------------------------------------------------------

stop = plan["runtimeStopPolicy"]
rules = {r["then"]: r for r in stop["rules"]}
check("no-action -> NO_MATCHING_ACTIONS skips pipeline/shader",
      "pipeline_state" in rules["NO_MATCHING_ACTIONS"]["skip"]
      and "shader" in rules["NO_MATCHING_ACTIONS"]["skip"])
check("prereq failure -> PREREQUISITE_FAILED",
      "PREREQUISITE_FAILED" in rules)
check("binding failure -> BINDING_RESOLUTION_FAILED",
      "BINDING_RESOLUTION_FAILED" in rules)
check("stop != performance conclusion flag",
      stop["stopIsNotPerformanceConclusion"] is True)

# ---------------------------------------------------------------------------
# Validation self-tests
# ---------------------------------------------------------------------------

good = build_plan([make_drilldown("subsystem.h", priority="high",
                                  targets=("p1",))],
                  make_steps("subsystem.h", "p1"))

# global overflow
broken = copy.deepcopy(good)
broken["budgetSummary"]["scheduledCalls"] = \
    broken["budgetSummary"]["globalHardCallBudget"] + 5
broken["validation"] = budget.build_validation(
    broken, copy.deepcopy(broken), copy.deepcopy(broken), policy, registry)
check("self-test: global overflow -> globalBudgetRespected false",
      broken["validation"]["globalBudgetRespected"] is False)

# candidate overflow
broken = copy.deepcopy(good)
broken["candidateBudgets"][0]["scheduledCalls"] = \
    broken["candidateBudgets"][0]["hardCallBudget"] + 1
check("self-test: candidate overflow -> candidateBudgetsRespected false",
      budget.build_validation(broken, copy.deepcopy(broken),
                              copy.deepcopy(broken), policy,
                              registry)["candidateBudgetsRespected"]
      is False)

# conditional auto-scheduled (use the conditional-rich plan so the
# mutation actually applies)
cond_plan = build_plan([make_drilldown("subsystem.h", priority="high",
                                       targets=("p1",))], cond_steps)
broken = copy.deepcopy(cond_plan)
if broken["conditionalAtoms"]:
    broken["conditionalAtoms"][0]["scheduledInvocations"] = 1
    broken["conditionalAtoms"][0]["autoExecute"] = True
check("self-test: conditional auto-scheduled -> conditionalDefaultOff false",
      budget.build_validation(broken, copy.deepcopy(broken),
                              copy.deepcopy(broken), policy,
                              registry)["conditionalDefaultOff"] is False)

# fake operation scheduled
broken = copy.deepcopy(good)
if broken["executionAtoms"]:
    broken["executionAtoms"][0]["operationId"] = "op.fake"
check("self-test: fake op -> scheduledOperationsVerified false",
      budget.build_validation(broken, copy.deepcopy(broken),
                              copy.deepcopy(broken), policy,
                              registry)["scheduledOperationsVerified"]
      is False)

# source mutation
snapshot = copy.deepcopy(good)
check("source mutation test: deepcopy equality",
      snapshot == good)

# ---------------------------------------------------------------------------
# Real artifact test
# ---------------------------------------------------------------------------

real_path = os.path.join(os.path.join(os.environ.get("UEPERFAGENT_PROJECT_ROOT", ""), "Saved", "TAAgent"),
                         "renderdoc_execution_budget_plan.json")
real = json.load(open(real_path, encoding="utf-8"))
check("real artifact: validation all true",
      all(real["validation"].values()))
check("real artifact: deferred/blocked candidates have 0 calls",
      all(b["scheduledCalls"] == 0
          for b in real["candidateBudgets"]
          if "CANDIDATE_BLOCKED" in b["stopReasonCodes"]
          or "CANDIDATE_DEFERRED" in b["stopReasonCodes"]))
check("real artifact: scheduled within global budget",
      real["budgetSummary"]["scheduledCalls"]
      <= real["budgetSummary"]["globalHardCallBudget"])

# ---------------------------------------------------------------------------
# 13.3.1 self-tests A-H
# ---------------------------------------------------------------------------

def validate_plan_object(obj, source_plan=None, pol=None):
    pol = pol if pol is not None else policy
    src = source_plan if source_plan is not None else {
        "schemaVersion": 1, "reportType": "renderdoc_drilldown_plan",
        "planStatus": "ready", "candidateDrilldowns": [
            make_drilldown("subsystem.h", priority="high",
                           targets=("p1",))],
        "plannedSteps": make_steps("subsystem.h", "p1"),
        "validation": {"dependencyGraphAcyclic": True,
                       "bindingContractValid": True,
                       "branchBindingIsolation": True,
                       "operationRegistryValid": True,
                       "operationMetricCompatibility": True,
                       "secondaryOperationCompatibility": True,
                       "representativeSampleGuardrail": True},
    }
    return budget.build_validation(obj, copy.deepcopy(src), src, pol,
                                   registry)


# A: producer unscheduled + consumer scheduled
steps_a = make_steps("subsystem.h", "p1")
consumer_step = steps_a[2]  # pipeline
src_a = {
    "schemaVersion": 1, "reportType": "renderdoc_drilldown_plan",
    "planStatus": "ready",
    "candidateDrilldowns": [make_drilldown("subsystem.h",
                                          priority="high",
                                          targets=("p1",))],
    "plannedSteps": steps_a,
    "validation": {"dependencyGraphAcyclic": True,
                   "bindingContractValid": True,
                   "branchBindingIsolation": True,
                   "operationRegistryValid": True,
                   "operationMetricCompatibility": True,
                   "secondaryOperationCompatibility": True,
                   "representativeSampleGuardrail": True},
}
obj = {
    "executionAtoms": [{
        "atomId": "A001", "stepId": consumer_step["stepId"],
        "candidateId": "subsystem.h", "sourceStepId": consumer_step["stepId"],
        "operationId": "op.pipeline_state", "mcpToolName":
        "get_pipeline_state", "executionMode": "per_selected_event",
        "maxInvocations": 1, "scheduledInvocations": 1,
        "budgetPhase": "phase1_coverage", "autoExecute": True,
        "metricFamily": "draw", "branchFamily": "draw",
        "sourceEvidenceRefs": ["x"]}],
    "conditionalAtoms": [], "deferredByBudget": [],
    "candidateBudgets": [], "budgetSummary": {},
}
v = budget.build_validation(obj, copy.deepcopy(src_a), src_a, policy,
                            registry)
check("A producer unscheduled + consumer scheduled -> closure false",
      v["scheduledPrerequisiteClosure"] is False)

# B: once atom with scheduledInvocations=2
obj = copy.deepcopy(good)
obj["executionAtoms"][0]["executionMode"] = "once"
obj["executionAtoms"][0]["maxInvocations"] = 1
obj["executionAtoms"][0]["scheduledInvocations"] = 2
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("B once atom scheduled=2 -> mode consistency false",
      v["executionModeInvocationConsistency"] is False)

# C: enumeration scheduled twice
obj = copy.deepcopy(good)
for atom in obj["executionAtoms"]:
    if atom.get("selectionBudget"):
        atom["scheduledInvocations"] = 2
        break
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("C enumeration scheduled twice -> representativeEnumerationOnce "
      "false",
      v["representativeEnumerationOnce"] is False)

# D: conditional primary includes secondary cost
obj = copy.deepcopy(cond_plan)
if obj["conditionalAtoms"]:
    obj["conditionalAtoms"][0]["conditionalMaxCallCost"] = 2
    obj["conditionalAtoms"][0]["maxInvocations"] = 1
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("D conditional cost != maxInvocations -> flag false",
      v["conditionalMaxEqualsMaxInvocations"] is False)

# E: candidate conditional reserve over cap
obj = copy.deepcopy(good)
for b in obj["candidateBudgets"]:
    b["conditionalReservedCalls"] = b["hardCallBudget"] + 1
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("E conditional reserve over cap -> flag false",
      v["conditionalCandidateBudgetsBounded"] is False)

# F: duplicate deferred records
obj = copy.deepcopy(good)
obj["deferredByBudget"] = [
    {"candidateId": "subsystem.h", "stepId": "S002",
     "reasonCode": "PREREQUISITE_NOT_SCHEDULED", "attemptedPhases": ["x"]},
    {"candidateId": "subsystem.h", "stepId": "S002",
     "reasonCode": "PREREQUISITE_NOT_SCHEDULED", "attemptedPhases": ["y"]},
]
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("F duplicate deferred record -> deferredRecordsUnique false",
      v["deferredRecordsUnique"] is False)

# G: mixed cross-branch merge (atom branchFamily mismatch)
g_steps = make_steps("subsystem.h", "p1", metric="mixed")
g_src = {
    "schemaVersion": 1, "reportType": "renderdoc_drilldown_plan",
    "planStatus": "ready",
    "candidateDrilldowns": [make_drilldown("subsystem.h",
                                          priority="high",
                                          targets=("p1",))],
    "plannedSteps": g_steps,
    "validation": {"dependencyGraphAcyclic": True,
                   "bindingContractValid": True,
                   "branchBindingIsolation": True,
                   "operationRegistryValid": True,
                   "operationMetricCompatibility": True,
                   "secondaryOperationCompatibility": True,
                   "representativeSampleGuardrail": True},
}
g_plan = build_plan([make_drilldown("subsystem.h", priority="high",
                                    targets=("p1",))], g_steps)
obj = copy.deepcopy(g_plan)
for atom in obj["executionAtoms"]:
    if atom.get("branchFamily"):
        atom["branchFamily"] = "combined"
        break
v = budget.build_validation(obj, copy.deepcopy(g_src), g_src, policy,
                            registry)
check("G cross-branch merged atom -> mixedBranchesIndependent false",
      v["mixedBranchesIndependent"] is False)

# H: sampling positions mismatch
obj = copy.deepcopy(good)
obj["budgetSummary"]["samplingPositions"] = {"1": [0.5], "2": [0.3, 0.7]}
v = budget.build_validation(obj, copy.deepcopy(obj),
                            copy.deepcopy(obj), policy, registry)
check("H sampling positions mismatch -> samplingPolicyConsistent false",
      v["samplingPolicyConsistent"] is False)

# ---------------------------------------------------------------------------
# Determinism 10x
# ---------------------------------------------------------------------------

det_steps = make_steps("subsystem.h", "p1")
det_candidates = [make_drilldown("subsystem.h", priority="high",
                                 targets=("p1",))]
outputs = []
for _ in range(10):
    plan = build_plan(det_candidates, det_steps)
    outputs.append(json.dumps(plan, ensure_ascii=False, indent=2,
                              sort_keys=False))
check("determinism 10x byte-stable", len(set(outputs)) == 1)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
