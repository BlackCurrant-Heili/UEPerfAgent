#!/usr/bin/env python3
r"""build_rule_results.py - 14.3 Evidence -> Rule Result Contract.

14.2 evaluation trace + validated registry -> deterministic rule
result contract. 100% Python, no LLM, no MCP, no scene reads, and no
evidence re-evaluation.

Contract notes:
  - 14.3 never re-runs condition evaluation and never parses evidence
    content. The 14.2 rule_evaluation_trace is the single truth
    source for truth values / statuses / binding values / evidence
    states. Evaluation internals are never consumed.
  - Evidence provenance is locked by raw-byte sha256 rechecks of the
    exact sources the trace already recorded; a changed or newly
    appeared source makes the whole batch invalid
    (EVALUATION_EVIDENCE_STALE).
  - Result metadata (resultCode / signalType / recommendationKeys /
    claimBoundary / factTemplates / claimLevel) is re-taken from the
    freshly validated registry, never trusted from the trace's
    resultRef. A tampered evaluation cannot inject a recommendation.
  - Facts are deterministic materializations of registry-authored
    templates with exact scalar bindings from the binding trace
    only. Non-exact / array / object / missing bindings degrade that
    fact claim, never the rule (safe degradation, not re-UNKNOWN).
  - No severity / bottleneck / cost / causal / population
    escalation: every published claim is bounded by the registry
    claim contract.
  - resultSnapshotId = sha256(canonical {registrySha256,
    evaluationTraceSha256}); no timestamp / UUID / random.
  - 14.3.1 claim-axis hardening: measured cost and causal
    attribution are independent axes; only measured_cost_signal
    drops no_bottleneck_claim / no_gpu_cost_claim, causal_signal
    never does. Contract problems fail closed - a completed
    contract must have every validation flag true and an empty
    problems list.
"""

import argparse
import copy
import hashlib
import importlib.util
import json
import math
import os
import re
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_PATH = os.path.join(TOOLS_DIR, "rule_engine.py")

spec = importlib.util.spec_from_file_location("rule_engine", ENGINE_PATH)
rule_engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rule_engine)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TRUE = "TRUE"
FALSE = "FALSE"
UNKNOWN = "UNKNOWN"

REASON_CODES = (
    "RESULT_READY",
    "REGISTRY_INVALID",
    "EVALUATION_TRACE_INVALID",
    "EVALUATION_VALIDATION_FAILED",
    "RULE_RESULT_LINEAGE_MISMATCH",
    "RULE_STATUS_MAPPING_INVALID",
    "EVALUATION_EVIDENCE_STALE",
    "RESULT_INPUT_CHANGED_DURING_BUILD",
    "RESULT_CONTRACT_VALIDATION_FAILED",
    "FACT_BINDING_UNAVAILABLE",
    "FACT_BINDING_NOT_EXACT",
    "FACT_BINDING_NON_SCALAR",
)

# 14.2.1 final trace.validation keys that must be strictly True
# (fail closed on missing / null / false / wrong type).
CRITICAL_VALIDATION_KEYS = (
    "registryValid",
    "enabledRulesEvaluated",
    "ruleOrderPreserved",
    "evidenceAliasCoverageComplete",
    "evidenceSourceWhitelistRespected",
    "renderDocBundleLazyLoaded",
    "renderDocBundleGenerationUsed",
    "renderDocArtifactHashesVerified",
    "bundleStabilityVerified",
    "missingNullSeparated",
    "strictTypesEnforced",
    "strictEqualityEnforced",
    "threeValueLogicCorrect",
    "requiredEvidenceEnforced",
    "operatorSemanticsPreserved",
    "conditionTraceComplete",
    "bindingsResolvedDeterministically",
    "reasonCodesValid",
    "unknownNotConvertedToFalse",
    "unknownNotConvertedToNotTriggered",
    "ruleStatusMappingValid",
    "evidenceSourcesStable",
    "evidenceNotMutated",
    "noRuleIdSpecialCases",
    "noExecutableExpressions",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
)

# Static alias -> file name resolution, identical to 14.2's own
# mapping. 14.3 only derives paths to re-hash raw bytes; it never
# parses the files.
EVIDENCE_ALIAS_FILE = {
    "performance_report": "performance_report.json",
    "performance_snapshot": "performance_snapshot.json",
    "shadow_report": "shadow_report.json",
    "foliage_report": "foliage_report.json",
    "basepass_report": "basepass_report.json",
    "translucency_report": "translucency_report.json",
    "postprocess_report": "postprocess_report.json",
    "measured_timing_evidence": "measured_timing_rule_evidence.json",
}

RENDERDOC_CHILD_FILES = {
    "renderdoc_analysis_plan": "renderdoc_analysis_plan.json",
    "renderdoc_drilldown_plan": "renderdoc_drilldown_plan.json",
    "renderdoc_execution_budget_plan":
        "renderdoc_execution_budget_plan.json",
}

STATUS_TRUTH = {"triggered": TRUE, "not_triggered": FALSE,
                "unknown": UNKNOWN}

ALLOWED_STATEMENT_CLASS = {
    "fact": "factual_statement_only",
    "investigation_signal": "investigation_signal_only",
    "diagnostic_signal": "diagnostic_signal_only",
    "measured_cost_signal": "measured_cost_statement_allowed",
    "causal_signal": "causal_statement_allowed",
}

CONSUMER_CONTRACT = {
    "llmMayExplainOnlyPublishedClaims": True,
    "llmMayNotReevaluateRules": True,
    "llmMayNotUpgradeUnknown": True,
    "llmMayNotTreatNotTriggeredAsNoProblem": True,
    "llmMayNotInventRecommendationKeys": True,
    "llmMayNotInferSeverity": True,
    "llmMayNotInferCausalityBeyondClaimLevel": True,
    "unmaterializedFactsMustNotBeReconstructed": True,
}

FACT_REASON_CODES = {
    "binding_unavailable": "FACT_BINDING_UNAVAILABLE",
    "binding_not_exact": "FACT_BINDING_NOT_EXACT",
    "non_scalar_binding": "FACT_BINDING_NON_SCALAR",
}

# 14.3.1: reason codes legal for an invalid contract.
INVALID_REASON_CODES = (
    "REGISTRY_INVALID",
    "EVALUATION_TRACE_INVALID",
    "EVALUATION_VALIDATION_FAILED",
    "RULE_RESULT_LINEAGE_MISMATCH",
    "RULE_STATUS_MAPPING_INVALID",
    "EVALUATION_EVIDENCE_STALE",
    "RESULT_INPUT_CHANGED_DURING_BUILD",
    "RESULT_CONTRACT_VALIDATION_FAILED",
)

# 14.3.1: flags computed on the final artifact after resultStatus /
# reasonCodes / problems are finalized (not in _validate_contract).
GATED_FLAG_NAMES = (
    "reasonCodesValid",
    "completedHasNoValidationProblems",
    "invalidPublishesNoClaims",
    "completedContractSelfConsistent",
)

FORBIDDEN_OUTPUT_FIELDS = (
    "severity", "performanceSeverity", "bottleneckScore",
    "performanceScore", "confidence", "estimatedGpuCost")

PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")

# 14.3 validation flag names in canonical emission order.
ORDERED_FLAG_NAMES = (
    "registryValid",
    "evaluationTraceValid",
    "evaluationCriticalValidationPassed",
    "registryEvaluationLineageValid",
    "ruleMetadataPreserved",
    "ruleOrderPreserved",
    "ruleStatusMappingValid",
    "triggeredOnlyPublishClaims",
    "unknownHasNoClaims",
    "unknownHasNoRecommendations",
    "notTriggeredHasNoClaims",
    "notTriggeredHasNoRecommendations",
    "claimBoundaryPreserved",
    "factTemplateLineageValid",
    "factBindingsFromTraceOnly",
    "factMaterializationSafe",
    "recommendationLineageValid",
    "noSeverityFields",
    "noCostEscalation",
    "noCausalEscalation",
    "noPopulationEscalation",
    "evaluationEvidenceStable",
    "inputArtifactsStable",
    "resultSnapshotDeterministic",
    "consumerContractComplete",
    "noEvidenceReevaluation",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
    "resultMetadataPreserved",
    "allRuleResultsOrderValid",
    "resultRefsValid",
    "resultClassPartitionValid",
    "skippedRulesValid",
    "unknownReasonLineageValid",
    "evidenceGapLineageValid",
    "claimPrerequisiteGapValid",
    "evidenceRefsLineageValid",
    "statementContractValid",
    "consumerRestrictionsValid",
    "resultSummaryArithmeticValid",
    "reasonCodesValid",
    "completedHasNoValidationProblems",
    "invalidPublishesNoClaims",
    "completedContractSelfConsistent",
)

CONTRACT_FLAG_NAMES = (
    "triggeredOnlyPublishClaims",
    "unknownHasNoClaims",
    "unknownHasNoRecommendations",
    "notTriggeredHasNoClaims",
    "notTriggeredHasNoRecommendations",
    "claimBoundaryPreserved",
    "factTemplateLineageValid",
    "factBindingsFromTraceOnly",
    "factMaterializationSafe",
    "recommendationLineageValid",
    "noSeverityFields",
    "noCostEscalation",
    "noCausalEscalation",
    "noPopulationEscalation",
    "resultSnapshotDeterministic",
    "consumerContractComplete",
    "resultMetadataPreserved",
    "allRuleResultsOrderValid",
    "resultRefsValid",
    "resultClassPartitionValid",
    "skippedRulesValid",
    "unknownReasonLineageValid",
    "evidenceGapLineageValid",
    "claimPrerequisiteGapValid",
    "evidenceRefsLineageValid",
    "statementContractValid",
    "consumerRestrictionsValid",
    "resultSummaryArithmeticValid",
)


# ---------------------------------------------------------------------------
# File helpers (raw bytes only, no parsing)
# ---------------------------------------------------------------------------

def _read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def _file_sha256(path):
    raw = _read_bytes(path)
    if raw is None:
        return None
    return hashlib.sha256(raw).hexdigest()


def _json_parse(raw):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None


def result_snapshot_id(registry_sha256, evaluation_trace_sha256):
    """Deterministic snapshot id over the two input hashes only."""
    canonical = json.dumps(
        {"registrySha256": registry_sha256,
         "evaluationTraceSha256": evaluation_trace_sha256},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Trace contract + critical validation
# ---------------------------------------------------------------------------

def _validate_trace_contract(trace):
    checks = [
        ("schemaVersion==1", trace.get("schemaVersion") == 1),
        ("reportType==rule_evaluation_trace",
         trace.get("reportType") == "rule_evaluation_trace"),
        ("evaluationStatus==completed",
         trace.get("evaluationStatus") == "completed"),
        ("registry.registryValid==true",
         isinstance(trace.get("registry"), dict)
         and trace["registry"].get("registryValid") is True),
        ("evaluations is list", isinstance(trace.get("evaluations"),
                                           list)),
        ("skippedRules is list", isinstance(trace.get("skippedRules"),
                                            list)),
        ("summary is object", isinstance(trace.get("summary"), dict)),
        ("validation is object",
         isinstance(trace.get("validation"), dict)),
    ]
    problems = ["trace contract: %s" % name
                for name, passed in checks if not passed]
    return not problems, problems


def _validate_trace_critical(trace):
    validation = trace.get("validation") or {}
    problems = ["critical validation: %s not strictly true" % key
                for key in CRITICAL_VALIDATION_KEYS
                if validation.get(key) is not True]
    return not problems, problems


# ---------------------------------------------------------------------------
# Lineage / metadata / status mapping
# ---------------------------------------------------------------------------

def _check_lineage(registry, trace):
    """Enabled rules (ruleId, version) must exactly match evaluations
    in order; disabled rules must exactly match skippedRules with
    RULE_DISABLED."""
    problems = []
    enabled = [(r["ruleId"], r.get("version"))
               for r in registry["rules"] if r.get("enabled") is True]
    disabled = [(r["ruleId"], r.get("version"))
                for r in registry["rules"]
                if r.get("enabled") is not True]
    evaluated = [(e.get("ruleId"), e.get("version"))
                 for e in trace.get("evaluations", [])]
    ok = evaluated == enabled
    if not ok:
        problems.append("evaluation ruleId/version sequence does not "
                        "exactly match enabled registry rules")
    skipped = trace.get("skippedRules") or []
    skipped_ok = ([s.get("ruleId") for s in skipped]
                  == [item[0] for item in disabled]
                  and all(s.get("reasonCode") == "RULE_DISABLED"
                          for s in skipped))
    if not skipped_ok:
        problems.append("skippedRules does not exactly match disabled "
                        "registry rules (RULE_DISABLED)")
    return ok and skipped_ok, problems


def _check_metadata(registry, trace):
    """Trace evaluation metadata must equal the registry exactly;
    any drift is a lineage mismatch."""
    problems = []
    rules_by_id = {r["ruleId"]: r for r in registry.get("rules", [])}
    ok = True
    for evaluation in trace.get("evaluations", []):
        rule = rules_by_id.get(evaluation.get("ruleId"))
        if rule is None:
            ok = False
            problems.append("%s: evaluation without registry rule"
                            % evaluation.get("ruleId"))
            continue
        result = rule.get("result") or {}
        ref = evaluation.get("resultRef") or {}
        checks = [
            ("version", evaluation.get("version"), rule.get("version")),
            ("domain", evaluation.get("domain"), rule.get("domain")),
            ("scope", evaluation.get("scope"), rule.get("scope")),
            ("evidenceLevel", evaluation.get("evidenceLevel"),
             rule.get("evidenceLevel")),
            ("claimLevel", evaluation.get("claimLevel"),
             result.get("claimLevel")),
            ("resultCode", ref.get("resultCode"),
             result.get("resultCode")),
            ("signalType", ref.get("signalType"),
             result.get("signalType")),
            ("recommendationKeys", ref.get("recommendationKeys"),
             list(result.get("recommendationKeys", []))),
        ]
        for name, actual, expected in checks:
            if actual != expected:
                ok = False
                problems.append("%s: %s drift (trace=%r, registry=%r)"
                                % (evaluation.get("ruleId"), name,
                                   actual, expected))
    return ok, problems


def _check_status_mapping(trace):
    """TRUE <-> triggered, FALSE <-> not_triggered,
    UNKNOWN <-> unknown. An invalid ruleStatus invalidates the batch."""
    problems = []
    ok = True
    for evaluation in trace.get("evaluations", []):
        status = evaluation.get("ruleStatus")
        expected = STATUS_TRUTH.get(status)
        if expected is None:
            ok = False
            problems.append("%s: illegal ruleStatus %r"
                            % (evaluation.get("ruleId"), status))
        elif evaluation.get("truthValue") != expected:
            ok = False
            problems.append("%s: ruleStatus/truthValue mapping violated"
                            % evaluation.get("ruleId"))
    return ok, problems


# ---------------------------------------------------------------------------
# Evidence provenance recheck (raw bytes only, no content parsing)
# ---------------------------------------------------------------------------

def _resolve_source_path(alias, entry, saved_dir):
    """Derives the on-disk path for a trace provenance alias. The
    trace stores symbolic resolvedPath values (14.2 emission), so the
    canonical path comes from the static alias table; renderdoc
    generation sources resolve through the trace's own
    strategySnapshotId (never the canonical alias copy)."""
    if alias in EVIDENCE_ALIAS_FILE:
        return os.path.join(saved_dir, EVIDENCE_ALIAS_FILE[alias])
    if alias == "renderdoc_strategy_bundle":
        return os.path.join(saved_dir, "renderdoc_strategy_bundle.json")
    if alias in RENDERDOC_CHILD_FILES:
        snapshot = entry.get("strategySnapshotId")
        if not isinstance(snapshot, str) or not snapshot:
            return None
        return os.path.join(saved_dir, ".strategy_generations",
                            snapshot, RENDERDOC_CHILD_FILES[alias])
    return None


def _check_evidence_stability(trace, saved_dir):
    """Locks the evaluation snapshot: every recorded source must keep
    its exact raw-byte hash, and sources recorded missing must still
    be missing. Only the sources the trace actually referenced are
    locked; everything else is out of scope."""
    problems = []
    for alias, entry in (trace.get("evidenceSources") or {}).items():
        path = _resolve_source_path(alias, entry, saved_dir)
        if path is None:
            continue
        status = entry.get("sourceStatus")
        recorded = entry.get("sha256")
        exists = os.path.isfile(path)
        if status == "missing":
            if exists:
                problems.append("%s: recorded missing at evaluation "
                                "time but present now" % alias)
            continue
        if recorded is None:
            continue
        if not exists:
            problems.append("%s: recorded at evaluation time but "
                            "missing now" % alias)
            continue
        if _file_sha256(path) != recorded:
            problems.append("%s: hash changed since evaluation" % alias)
    return not problems, problems


# ---------------------------------------------------------------------------
# Fact materialization (deterministic, binding-exact, never guesses)
# ---------------------------------------------------------------------------

def _extract_placeholder_names(template):
    return [match.group(0)[1:-1]
            for match in PLACEHOLDER_RE.finditer(template)]


def _render_scalar(summary):
    """Returns (rendered_text, failure_status). Only exact provable
    scalars render: boolean, finite number, short exact string."""
    kind = summary.get("kind")
    if kind == "boolean":
        value = summary.get("value")
        if isinstance(value, bool):
            return ("true" if value else "false"), None
        return None, "binding_not_exact"
    if kind == "number":
        value = summary.get("value")
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            return None, "binding_not_exact"
        return str(value), None
    if kind == "string":
        value = summary.get("value")
        string_length = summary.get("stringLength")
        # stringLength > 80 means 14.2 truncated the stored value;
        # len(value) != stringLength means the stored value is not the
        # original. Neither renders.
        if not isinstance(value, str) \
                or not isinstance(string_length, int) \
                or len(value) != string_length \
                or string_length > 80:
            return None, "binding_not_exact"
        return value, None
    if kind in ("array", "object"):
        return None, "non_scalar_binding"
    return None, "binding_unavailable"


def materialize_fact(template, binding_trace, claim_level):
    """Registry-authored template + trace binding values -> fact
    claim. A template without placeholders is published as-is
    (registry-authored text, not an LLM conclusion). Any unsafe
    binding degrades this fact only (text stays unpublished)."""
    placeholders = _extract_placeholder_names(template)
    if not placeholders:
        return {
            "template": template,
            "materializationStatus": "no_bindings",
            "text": template,
            "bindingRefs": [],
            "claimLevel": claim_level,
        }
    bindings = {b.get("bindingName"): b for b in binding_trace}
    rendered = {}
    failure = None
    for name in placeholders:
        entry = bindings.get(name)
        if entry is None or entry.get("resolutionStatus") != "resolved":
            if failure is None:
                failure = "binding_unavailable"
            continue
        value, code = _render_scalar(entry.get("valueSummary") or {})
        if value is None:
            if failure is None:
                failure = code
            continue
        rendered[name] = value
    if failure is not None:
        return {
            "template": template,
            "materializationStatus": failure,
            "text": None,
            "bindingRefs": placeholders,
            "claimLevel": claim_level,
        }
    text = template
    for name, value in rendered.items():
        text = text.replace("{" + name + "}", value)
    return {
        "template": template,
        "materializationStatus": "materialized",
        "text": text,
        "bindingRefs": placeholders,
        "claimLevel": claim_level,
    }


# ---------------------------------------------------------------------------
# Result entry builders
# ---------------------------------------------------------------------------

def _derive_evidence_refs(evaluation):
    """Triggered evidenceRefs are exactly the evaluation's
    requirementTrace entries (source / path / evidenceState)."""
    return [{"source": item["source"], "path": item["path"],
             "evidenceState": item.get("evidenceState")}
            for item in evaluation.get("requirementTrace", [])]


def _derive_evidence_gaps(evaluation):
    """UNKNOWN evidenceGaps come only from requirementTrace entries
    whose evidenceState is a gap state; source / path / state /
    reasonCode are carried through exactly."""
    return [{"source": item["source"], "path": item["path"],
             "state": item.get("evidenceState"),
             "reasonCode": item.get("reasonCode")}
            for item in evaluation.get("requirementTrace", [])
            if item.get("evidenceState") in ("missing_source",
                                             "invalid_source",
                                             "missing_path",
                                             "type_mismatch")]


def _derive_claim_prerequisite_gaps(boundary, evidence_level):
    """Claim prerequisite gaps are derived deterministically from the
    registry claimBoundary versus the rule's evidenceLevel only; no
    free-form text is ever generated."""
    gaps = []
    if boundary.get("requiresTiming") is True \
            and evidence_level != "measured_timing":
        gaps.append({"prerequisite": "requiresTiming",
                     "state": "unmet"})
    if boundary.get("requiresObjectCorrelation") is True \
            and evidence_level not in ("correlated", "measured_timing"):
        gaps.append({"prerequisite": "requiresObjectCorrelation",
                     "state": "unmet"})
    return gaps

def _consumer_restrictions(claim_level, boundary):
    """Deterministic machine restrictions from the registry claim
    contract only; never from current numeric evidence. Claim axes
    are independent: only measured_cost_signal may drop the
    cost/bottleneck restrictions; causal_signal never does (an
    attribution statement is not a cost statement)."""
    restrictions = []
    if claim_level != "measured_cost_signal":
        restrictions.append("no_bottleneck_claim")
        restrictions.append("no_gpu_cost_claim")
    if boundary.get("causalClaimAllowed") is not True:
        restrictions.append("no_causal_claim")
    if boundary.get("populationClaimAllowed") is not True:
        restrictions.append("no_population_claim")
    return restrictions


def _build_triggered(rule, evaluation, registry_index):
    result_meta = rule["result"]
    boundary = rule["claimBoundary"]
    claim_level = result_meta["claimLevel"]
    facts = [materialize_fact(template, evaluation.get("bindingTrace",
                                                       []), claim_level)
             for template in result_meta["factTemplates"]]
    evidence_refs = _derive_evidence_refs(evaluation)
    causal_allowed = claim_level == "causal_signal" \
        and boundary.get("causalClaimAllowed") is True
    population_allowed = boundary.get("populationClaimAllowed") is True
    return {
        "registryIndex": registry_index,
        "ruleId": rule["ruleId"],
        "version": rule["version"],
        "domain": rule["domain"],
        "scope": rule["scope"],
        "resultCode": result_meta["resultCode"],
        "signalType": result_meta["signalType"],
        "claimLevel": claim_level,
        "evidenceLevel": rule["evidenceLevel"],
        "claimBoundary": copy.deepcopy(boundary),
        "statementContract": {
            "allowedStatementClass": ALLOWED_STATEMENT_CLASS[
                claim_level],
            "causalStatementAllowed": causal_allowed,
            "populationStatementAllowed": population_allowed,
        },
        "factClaims": facts,
        "recommendationKeys": list(result_meta["recommendationKeys"]),
        "evidenceRefs": evidence_refs,
        "consumerRestrictions": _consumer_restrictions(claim_level,
                                                       boundary),
    }


def _build_unknown(rule, evaluation, registry_index):
    boundary = rule["claimBoundary"]
    gaps = _derive_evidence_gaps(evaluation)
    prereq_gaps = _derive_claim_prerequisite_gaps(
        boundary, rule.get("evidenceLevel"))
    return {
        "registryIndex": registry_index,
        "ruleId": rule["ruleId"],
        "version": rule["version"],
        "domain": rule["domain"],
        "scope": rule["scope"],
        "resultCode": rule["result"]["resultCode"],
        "truthValue": UNKNOWN,
        "unknownReasonCodes": list(evaluation.get("unknownReasonCodes",
                                                 [])),
        "evidenceGaps": gaps,
        "claimPrerequisiteGaps": prereq_gaps,
        "claimPublicationAllowed": False,
        "recommendationKeys": [],
    }


def _build_not_triggered(rule, registry_index):
    return {
        "registryIndex": registry_index,
        "ruleId": rule["ruleId"],
        "version": rule["version"],
        "resultCode": rule["result"]["resultCode"],
        "truthValue": FALSE,
        "negativeConclusionAllowed": False,
        "notTriggeredDoesNotMeanNoProblem": True,
    }


# ---------------------------------------------------------------------------
# Contract materialization + self validation
# ---------------------------------------------------------------------------

def _skeleton(snapshot_id, registry_sha, trace_sha, registry_raw,
              trace_raw):
    return {
        "schemaVersion": 1,
        "reportType": "rule_result_contract",
        "resultStatus": None,
        "resultSnapshotId": snapshot_id,
        "registrySnapshot": {
            "sha256": registry_sha,
            "byteSize": len(registry_raw) if registry_raw is not None
            else None,
            "ruleCount": None,
            "enabledRuleCount": None,
        },
        "evaluationSnapshot": {
            "sha256": trace_sha,
            "byteSize": len(trace_raw) if trace_raw is not None else None,
            "evaluationStatus": None,
            "enabledRulesEvaluated": None,
        },
        "triggeredResults": [],
        "unknownResults": [],
        "notTriggeredRules": [],
        "skippedRules": [],
        "allRuleResults": [],
        "resultSummary": {
            "totalEnabledRules": 0,
            "triggeredCount": 0,
            "unknownCount": 0,
            "notTriggeredCount": 0,
            "skippedCount": 0,
            "materializedFactCount": 0,
            "unmaterializedFactCount": 0,
            "recommendationKeyCount": 0,
        },
        "consumerContract": copy.deepcopy(CONSUMER_CONTRACT),
        "validation": {},
        "reasonCodes": [],
    }


def _materialize_contract(registry, trace, snapshot_id, registry_sha,
                          trace_sha, registry_raw, trace_raw):
    contract = _skeleton(snapshot_id, registry_sha, trace_sha,
                         registry_raw, trace_raw)
    triggered, unknown, not_triggered = [], [], []
    skipped = [{"registryIndex": index, "ruleId": rule["ruleId"],
                "version": rule["version"],
                "reasonCode": "RULE_DISABLED"}
               for index, rule in enumerate(registry["rules"])
               if rule.get("enabled") is not True]
    enabled = [(index, rule)
               for index, rule in enumerate(registry["rules"])
               if rule.get("enabled") is True]
    for (index, rule), evaluation in zip(enabled,
                                         trace["evaluations"]):
        status = evaluation["ruleStatus"]
        if status == "triggered":
            result_class = "triggered"
            entry = _build_triggered(rule, evaluation, index)
            result_ref = "triggered:%d" % len(triggered)
            triggered.append(entry)
        elif status == "unknown":
            result_class = "unknown"
            entry = _build_unknown(rule, evaluation, index)
            result_ref = "unknown:%d" % len(unknown)
            unknown.append(entry)
        else:
            result_class = "not_triggered"
            entry = _build_not_triggered(rule, index)
            result_ref = "not_triggered:%d" % len(not_triggered)
            not_triggered.append(entry)
        contract["allRuleResults"].append({
            "registryIndex": index, "ruleId": rule["ruleId"],
            "resultClass": result_class, "resultRef": result_ref})

    materialized = 0
    unmaterialized = 0
    for entry in triggered:
        for fact in entry["factClaims"]:
            if fact["materializationStatus"] in ("materialized",
                                                 "no_bindings"):
                materialized += 1
            else:
                unmaterialized += 1

    contract["registrySnapshot"]["ruleCount"] = len(registry["rules"])
    contract["registrySnapshot"]["enabledRuleCount"] = len(enabled)
    contract["evaluationSnapshot"]["evaluationStatus"] = \
        trace.get("evaluationStatus")
    contract["evaluationSnapshot"]["enabledRulesEvaluated"] = \
        (trace.get("summary") or {}).get("enabledRules")
    contract["triggeredResults"] = triggered
    contract["unknownResults"] = unknown
    contract["notTriggeredRules"] = not_triggered
    contract["skippedRules"] = skipped
    contract["resultSummary"] = {
        "totalEnabledRules": len(enabled),
        "triggeredCount": len(triggered),
        "unknownCount": len(unknown),
        "notTriggeredCount": len(not_triggered),
        "skippedCount": len(skipped),
        "materializedFactCount": materialized,
        "unmaterializedFactCount": unmaterialized,
        "recommendationKeyCount": sum(
            len(entry["recommendationKeys"]) for entry in triggered),
    }
    return contract


def _contains_forbidden_fields(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in FORBIDDEN_OUTPUT_FIELDS \
                    or _contains_forbidden_fields(child):
                return True
    elif isinstance(value, list):
        for child in value:
            if _contains_forbidden_fields(child):
                return True
    return False


def _no_cost_escalation(triggered):
    """Cost tokens in published fact text are legal only on the
    measured-cost axis; causal_signal never licenses them."""
    for entry in triggered:
        allowed = entry.get("claimLevel") == "measured_cost_signal"
        for fact in entry.get("factClaims") or []:
            text = fact.get("text")
            if not isinstance(text, str):
                continue
            lower = text.lower()
            if any(token in lower
                   for token in rule_engine.COST_SIGNAL_TOKENS) \
                    and not allowed:
                return False
    return True


def _validate_contract(contract, registry, trace):
    """Re-computes every consumer-facing validation flag from the
    built contract itself (not from build-time locals), so synthetic
    corruption of the contract flips the corresponding flag. 14.3.1:
    every false flag is also mirrored into problems so the build
    gating fails closed."""
    flags = {name: True for name in CONTRACT_FLAG_NAMES}
    problems = []
    rules_by_id = {r["ruleId"]: r for r in registry.get("rules", [])}
    evals_by_id = {e["ruleId"]: e for e in trace.get("evaluations", [])}
    triggered = contract.get("triggeredResults") or []
    unknown = contract.get("unknownResults") or []
    not_triggered = contract.get("notTriggeredRules") or []

    # publish gating
    flags["unknownHasNoClaims"] = all(
        "factClaims" not in entry for entry in unknown)
    flags["unknownHasNoRecommendations"] = all(
        entry.get("recommendationKeys") == []
        and entry.get("claimPublicationAllowed") is False
        for entry in unknown)
    flags["notTriggeredHasNoClaims"] = all(
        "factClaims" not in entry for entry in not_triggered)
    flags["notTriggeredHasNoRecommendations"] = all(
        "recommendationKeys" not in entry for entry in not_triggered)
    flags["triggeredOnlyPublishClaims"] = (
        flags["unknownHasNoClaims"]
        and flags["notTriggeredHasNoClaims"]
        and all(isinstance(entry.get("factClaims"), list)
                for entry in triggered))

    # severity / cost / escalation boundaries
    flags["noSeverityFields"] = not _contains_forbidden_fields(contract)
    flags["noCostEscalation"] = _no_cost_escalation(triggered)
    causal_ok = True
    population_ok = True
    for entry in triggered:
        boundary = entry.get("claimBoundary") or {}
        statement = entry.get("statementContract") or {}
        restrictions = entry.get("consumerRestrictions") or []
        expected_causal = entry.get("claimLevel") == "causal_signal" \
            and boundary.get("causalClaimAllowed") is True
        if statement.get("causalStatementAllowed") != expected_causal:
            causal_ok = False
        if not expected_causal and "no_causal_claim" not in restrictions:
            causal_ok = False
        expected_population = \
            boundary.get("populationClaimAllowed") is True
        if statement.get("populationStatementAllowed") \
                != expected_population:
            population_ok = False
        if not expected_population \
                and "no_population_claim" not in restrictions:
            population_ok = False
    flags["noCausalEscalation"] = causal_ok
    flags["noPopulationEscalation"] = population_ok

    # claim boundary / recommendations are registry-exact
    flags["claimBoundaryPreserved"] = all(
        rules_by_id.get(entry.get("ruleId")) is not None
        and entry.get("claimBoundary")
        == rules_by_id[entry["ruleId"]]["claimBoundary"]
        for entry in triggered)
    flags["recommendationLineageValid"] = all(
        rules_by_id.get(entry.get("ruleId")) is not None
        and entry.get("recommendationKeys")
        == list(rules_by_id[entry["ruleId"]]["result"]
                ["recommendationKeys"])
        for entry in triggered)

    # facts: template lineage / trace-only bindings / safe rendering
    template_ok = True
    bindings_ok = True
    safety_ok = True
    for entry in triggered:
        rule = rules_by_id.get(entry.get("ruleId"))
        evaluation = evals_by_id.get(entry.get("ruleId"))
        if rule is None or evaluation is None:
            template_ok = False
            bindings_ok = False
            safety_ok = False
            continue
        templates = list(rule["result"]["factTemplates"])
        facts = entry.get("factClaims")
        if not isinstance(facts, list) \
                or [f.get("template") for f in facts] != templates:
            template_ok = False
        if not isinstance(facts, list):
            bindings_ok = False
            safety_ok = False
            continue
        for template, fact in zip(templates, facts):
            expected = materialize_fact(
                template, evaluation.get("bindingTrace", []),
                rule["result"]["claimLevel"])
            if fact.get("text") != expected["text"] \
                    or fact.get("bindingRefs") \
                    != expected["bindingRefs"]:
                bindings_ok = False
            if fact.get("materializationStatus") \
                    != expected["materializationStatus"]:
                safety_ok = False
            status = fact.get("materializationStatus")
            text = fact.get("text")
            if text is not None \
                    and status not in ("materialized", "no_bindings"):
                safety_ok = False
            if text is None and status not in (
                    "binding_unavailable", "binding_not_exact",
                    "non_scalar_binding"):
                safety_ok = False
    flags["factTemplateLineageValid"] = template_ok
    flags["factBindingsFromTraceOnly"] = bindings_ok
    flags["factMaterializationSafe"] = safety_ok

    # snapshot determinism
    reg_snapshot = contract.get("registrySnapshot") or {}
    eval_snapshot = contract.get("evaluationSnapshot") or {}
    if reg_snapshot.get("sha256") is None \
            or eval_snapshot.get("sha256") is None:
        flags["resultSnapshotDeterministic"] = \
            contract.get("resultSnapshotId") is None
    else:
        flags["resultSnapshotDeterministic"] = (
            result_snapshot_id(reg_snapshot["sha256"],
                               eval_snapshot["sha256"])
            == contract.get("resultSnapshotId"))

    # consumer contract must equal the fixed machine contract exactly
    consumer = contract.get("consumerContract")
    flags["consumerContractComplete"] = consumer == CONSUMER_CONTRACT

    # --- 14.3.1 hardening: named flags for structure / metadata /
    # lineage / summary; every check recomputed from the artifact ---

    enabled_rules = [r for r in registry.get("rules", [])
                     if r.get("enabled") is True]
    enabled_ids = [r["ruleId"] for r in enabled_rules]
    enabled_indices = [index for index, r in enumerate(
        registry.get("rules", [])) if r.get("enabled") is True]
    index_by_id = {r["ruleId"]: index for index, r in enumerate(
        registry.get("rules", [])) if r.get("enabled") is True}

    # result entry metadata must be registry-exact per result class
    meta_ok = True
    for entry in triggered:
        rule = rules_by_id.get(entry.get("ruleId"))
        result = rule.get("result") if rule is not None else None
        if rule is None or result is None \
                or entry.get("version") != rule.get("version") \
                or entry.get("domain") != rule.get("domain") \
                or entry.get("scope") != rule.get("scope") \
                or entry.get("resultCode") != result.get("resultCode") \
                or entry.get("signalType") != result.get("signalType") \
                or entry.get("claimLevel") != result.get("claimLevel") \
                or entry.get("evidenceLevel") \
                != rule.get("evidenceLevel") \
                or entry.get("registryIndex") \
                != index_by_id.get(entry.get("ruleId")):
            meta_ok = False
    for entry in unknown:
        rule = rules_by_id.get(entry.get("ruleId"))
        result = rule.get("result") if rule is not None else None
        if rule is None or result is None \
                or entry.get("version") != rule.get("version") \
                or entry.get("domain") != rule.get("domain") \
                or entry.get("scope") != rule.get("scope") \
                or entry.get("resultCode") != result.get("resultCode") \
                or entry.get("registryIndex") \
                != index_by_id.get(entry.get("ruleId")):
            meta_ok = False
    for entry in not_triggered:
        rule = rules_by_id.get(entry.get("ruleId"))
        result = rule.get("result") if rule is not None else None
        if rule is None or result is None \
                or entry.get("version") != rule.get("version") \
                or entry.get("resultCode") != result.get("resultCode") \
                or entry.get("registryIndex") \
                != index_by_id.get(entry.get("ruleId")):
            meta_ok = False
    flags["resultMetadataPreserved"] = meta_ok

    # allRuleResults order / resultRefs / class partition / skipped
    all_results = contract.get("allRuleResults") or []
    flags["allRuleResultsOrderValid"] = (
        len(all_results) == len(enabled_ids)
        and [item.get("ruleId") for item in all_results] == enabled_ids
        and [item.get("registryIndex") for item in all_results]
        == enabled_indices)
    group_map = {"triggered": triggered, "unknown": unknown,
                 "not_triggered": not_triggered}
    refs_ok = True
    for item in all_results:
        ref = item.get("resultRef") or ""
        if ":" not in ref:
            refs_ok = False
            continue
        group, index_text = ref.split(":", 1)
        entries = group_map.get(group)
        if entries is None or not index_text.isdigit() \
                or int(index_text) >= len(entries) \
                or entries[int(index_text)].get("ruleId") \
                != item.get("ruleId") \
                or item.get("resultClass") != group:
            refs_ok = False
    flags["resultRefsValid"] = refs_ok
    group_of = {}
    partition_ok = True
    for group_name, entries in (("triggered", triggered),
                                ("unknown", unknown),
                                ("not_triggered", not_triggered)):
        for entry in entries:
            rule_id = entry.get("ruleId")
            if rule_id in group_of:
                partition_ok = False
            group_of[rule_id] = group_name
    if len(group_of) != len(enabled_ids) \
            or set(group_of) != set(enabled_ids):
        partition_ok = False
    for item in all_results:
        if item.get("resultClass") != group_of.get(item.get("ruleId")):
            partition_ok = False
    flags["resultClassPartitionValid"] = partition_ok
    skipped = contract.get("skippedRules") or []
    disabled = [(index, r) for index, r in enumerate(
        registry.get("rules", [])) if r.get("enabled") is not True]
    flags["skippedRulesValid"] = (
        len(skipped) == len(disabled)
        and all(s.get("reasonCode") == "RULE_DISABLED"
                and s.get("ruleId") == rule["ruleId"]
                and s.get("version") == rule["version"]
                and s.get("registryIndex") == index
                for s, (index, rule) in zip(skipped, disabled)))

    # unknown lineage: reasons / evidence gaps / prerequisite gaps
    unknown_reason_ok = True
    gap_ok = True
    prereq_ok = True
    for entry in unknown:
        rule = rules_by_id.get(entry.get("ruleId"))
        evaluation = evals_by_id.get(entry.get("ruleId"))
        if rule is None or evaluation is None:
            unknown_reason_ok = False
            gap_ok = False
            prereq_ok = False
            continue
        if entry.get("unknownReasonCodes") \
                != list(evaluation.get("unknownReasonCodes", [])):
            unknown_reason_ok = False
        if entry.get("evidenceGaps") \
                != _derive_evidence_gaps(evaluation):
            gap_ok = False
        if entry.get("claimPrerequisiteGaps") \
                != _derive_claim_prerequisite_gaps(
                    rule["claimBoundary"], rule.get("evidenceLevel")):
            prereq_ok = False
    flags["unknownReasonLineageValid"] = unknown_reason_ok
    flags["evidenceGapLineageValid"] = gap_ok
    flags["claimPrerequisiteGapValid"] = prereq_ok

    # triggered evidenceRefs lineage
    refs_lineage_ok = True
    for entry in triggered:
        evaluation = evals_by_id.get(entry.get("ruleId"))
        if evaluation is None \
                or entry.get("evidenceRefs") \
                != _derive_evidence_refs(evaluation):
            refs_lineage_ok = False
    flags["evidenceRefsLineageValid"] = refs_lineage_ok

    # statement contract + fact claimLevel must be registry-exact
    statement_ok = True
    for entry in triggered:
        rule = rules_by_id.get(entry.get("ruleId"))
        if rule is None:
            statement_ok = False
            continue
        boundary = rule["claimBoundary"]
        claim_level = rule["result"]["claimLevel"]
        expected = {
            "allowedStatementClass":
                ALLOWED_STATEMENT_CLASS[claim_level],
            "causalStatementAllowed":
                claim_level == "causal_signal"
                and boundary.get("causalClaimAllowed") is True,
            "populationStatementAllowed":
                boundary.get("populationClaimAllowed") is True,
        }
        facts = entry.get("factClaims")
        if entry.get("statementContract") != expected:
            statement_ok = False
        if not isinstance(facts, list) or any(
                fact.get("claimLevel") != claim_level
                for fact in facts):
            statement_ok = False
    flags["statementContractValid"] = statement_ok

    # consumer restrictions must equal the deterministic recompute
    flags["consumerRestrictionsValid"] = all(
        rules_by_id.get(entry.get("ruleId")) is not None
        and entry.get("consumerRestrictions")
        == _consumer_restrictions(
            rules_by_id[entry["ruleId"]]["result"]["claimLevel"],
            rules_by_id[entry["ruleId"]]["claimBoundary"])
        for entry in triggered)

    # result summary arithmetic (recomputed from the artifact)
    materialized = 0
    unmaterialized = 0
    key_count = 0
    for entry in triggered:
        key_count += len(entry.get("recommendationKeys") or [])
        for fact in entry.get("factClaims") or []:
            if fact.get("materializationStatus") in ("materialized",
                                                     "no_bindings"):
                materialized += 1
            else:
                unmaterialized += 1
    expected_summary = {
        "totalEnabledRules": len(enabled_ids),
        "triggeredCount": len(triggered),
        "unknownCount": len(unknown),
        "notTriggeredCount": len(not_triggered),
        "skippedCount": len(skipped),
        "materializedFactCount": materialized,
        "unmaterializedFactCount": unmaterialized,
        "recommendationKeyCount": key_count,
    }
    arithmetic = contract.get("resultSummary") == expected_summary
    if len(enabled_ids) + len(skipped) \
            != len(registry.get("rules", [])):
        arithmetic = False
    if len(triggered) + len(unknown) + len(not_triggered) \
            != len(enabled_ids):
        arithmetic = False
    flags["resultSummaryArithmeticValid"] = arithmetic

    # every false contract flag is also reported as a problem so the
    # build gating (all flags and not problems) fails closed on it
    for name in CONTRACT_FLAG_NAMES:
        if flags[name] is False:
            problems.append("contract flag %s is false" % name)
    return flags, problems


def _reason_codes_valid(result_status, codes):
    """Top-level reasonCodes legality: all codes known; completed
    contracts start with RESULT_READY and only append FACT_BINDING_*
    degradations; invalid contracts carry failure codes only and
    never RESULT_READY / FACT_BINDING_*."""
    if not isinstance(codes, list) or not codes:
        return False
    if any(code not in REASON_CODES for code in codes):
        return False
    fact_codes = set(FACT_REASON_CODES.values())
    if result_status == "completed":
        if codes[0] != "RESULT_READY":
            return False
        for code in codes[1:]:
            if code not in fact_codes:
                return False
    elif result_status == "invalid":
        if "RESULT_READY" in codes \
                or any(code in fact_codes for code in codes) \
                or any(code not in INVALID_REASON_CODES
                       for code in codes):
            return False
    else:
        return False
    return True


def _status_gated_flags(contract, problems, content_flags):
    """Result-status-gated invariants, computed on the final artifact
    after resultStatus / reasonCodes / problems are finalized. These
    are not in _validate_contract (which runs before finalization)."""
    flags = {}
    result_status = contract.get("resultStatus")
    flags["reasonCodesValid"] = _reason_codes_valid(
        result_status, contract.get("reasonCodes"))
    completed = result_status == "completed"
    flags["completedHasNoValidationProblems"] = not (
        completed and problems)
    publishes = [contract.get(key) for key in (
        "triggeredResults", "unknownResults", "notTriggeredRules",
        "allRuleResults")]
    flags["invalidPublishesNoClaims"] = not (
        result_status == "invalid" and any(publishes))
    if completed:
        others = {name: content_flags.get(name)
                  for name in ORDERED_FLAG_NAMES
                  if name not in GATED_FLAG_NAMES}
        flags["completedContractSelfConsistent"] = (
            all(others.values()) and not problems
            and flags["reasonCodesValid"])
    else:
        flags["completedContractSelfConsistent"] = True
    return flags


# ---------------------------------------------------------------------------
# Builder self scans
# ---------------------------------------------------------------------------

def _builder_source():
    with open(__file__, "r", encoding="utf-8-sig") as handle:
        return handle.read()


def _builder_source_scan():
    forbidden_imports = ("openai", "anthropic", "mcp", "subprocess",
                         "unreal", "requests", "editor")
    for line in _builder_source().splitlines():
        stripped = line.strip()
        if stripped.startswith("import ") \
                or stripped.startswith("from "):
            for token in forbidden_imports:
                if token in stripped:
                    return False
    return True


def _no_reevaluation_scan():
    """The builder must never reach into 14.2's evidence machinery.
    Word-boundary match so this builder's own helper names cannot
    trip the scan."""
    source = _builder_source()
    return not re.search(r"\bEvidenceManager\(|\bevaluate_rule\("
                         r"|\bresolve_path\(", source)


# ---------------------------------------------------------------------------
# Main build
# ---------------------------------------------------------------------------

def build_contract(registry_path, trace_path, saved_dir):
    flags = {}
    problems = []

    flags["noLlmCalls"] = _builder_source_scan()
    flags["noMcpCalls"] = _builder_source_scan()
    flags["noSceneReads"] = _builder_source_scan()
    flags["noEvidenceReevaluation"] = _no_reevaluation_scan()

    before_registry = _file_sha256(registry_path)
    before_trace = _file_sha256(trace_path)
    snapshot_id = result_snapshot_id(before_registry, before_trace) \
        if before_registry is not None and before_trace is not None \
        else None

    registry_raw = _read_bytes(registry_path)
    trace_raw = _read_bytes(trace_path)

    # 1. registry re-validation (authoritative)
    registry = _json_parse(registry_raw) if registry_raw is not None \
        else None
    registry_ok = False
    if registry is None:
        problems.append("registry file missing or not parseable")
    else:
        reg_flags, reg_problems = rule_engine.validate_registry(registry)
        registry_ok = all(reg_flags.values()) and not reg_problems
        if not registry_ok:
            problems.append("registry validation failed (%d problems)"
                            % len(reg_problems))
            problems.extend("registry: %s" % problem
                            for problem in reg_problems[:10])
    flags["registryValid"] = registry_ok

    # 2. trace contract + critical validation
    trace = _json_parse(trace_raw) if trace_raw is not None else None
    trace_ok = False
    critical_ok = False
    if trace is None:
        problems.append("evaluation trace missing or not parseable")
    else:
        trace_ok, trace_problems = _validate_trace_contract(trace)
        problems.extend(trace_problems)
        if trace_ok:
            critical_ok, critical_problems = \
                _validate_trace_critical(trace)
            problems.extend(critical_problems)
    flags["evaluationTraceValid"] = trace_ok
    flags["evaluationCriticalValidationPassed"] = critical_ok

    # 3. lineage / metadata / order / status mapping
    lineage_ok = False
    metadata_ok = False
    order_ok = False
    status_ok = False
    if registry_ok and trace_ok and critical_ok:
        lineage_ok, lineage_problems = _check_lineage(registry, trace)
        problems.extend(lineage_problems)
        metadata_ok, metadata_problems = _check_metadata(registry, trace)
        problems.extend(metadata_problems)
        enabled_ids = [r["ruleId"] for r in registry["rules"]
                       if r.get("enabled") is True]
        order_ok = [e.get("ruleId")
                    for e in trace["evaluations"]] == enabled_ids
        if not order_ok:
            problems.append("evaluation order does not match registry "
                            "order")
        status_ok, status_problems = _check_status_mapping(trace)
        problems.extend(status_problems)
    flags["registryEvaluationLineageValid"] = lineage_ok
    flags["ruleMetadataPreserved"] = metadata_ok
    flags["ruleOrderPreserved"] = order_ok
    flags["ruleStatusMappingValid"] = status_ok

    # 4. evidence provenance recheck (raw bytes only)
    stable_ok = False
    if trace is not None:
        stable_ok, stable_problems = \
            _check_evidence_stability(trace, saved_dir)
        problems.extend(stable_problems)
    flags["evaluationEvidenceStable"] = stable_ok

    preflight = (registry_ok and trace_ok and critical_ok
                 and lineage_ok and metadata_ok and order_ok
                 and status_ok and stable_ok)

    if preflight:
        contract = _materialize_contract(
            registry, trace, snapshot_id, before_registry, before_trace,
            registry_raw, trace_raw)
        contract_flags, contract_problems = \
            _validate_contract(contract, registry, trace)
        flags.update(contract_flags)
        problems.extend(contract_problems)
        contract_ok = all(contract_flags.values()) \
            and not contract_problems
    else:
        for name in CONTRACT_FLAG_NAMES:
            flags[name] = False
        problems.append("result contract not materialized (preflight "
                        "failed)")
        contract_ok = False
        contract = _skeleton(snapshot_id, before_registry, before_trace,
                             registry_raw, trace_raw)

    # 5. input artifact stability (before/after re-hash)
    after_registry = _file_sha256(registry_path)
    after_trace = _file_sha256(trace_path)
    input_stable = after_registry == before_registry \
        and after_trace == before_trace
    flags["inputArtifactsStable"] = input_stable
    if not input_stable:
        problems.append("registry or trace changed during build")

    # 6. snapshot determinism self-check
    reg_snapshot = contract.get("registrySnapshot") or {}
    eval_snapshot = contract.get("evaluationSnapshot") or {}
    if reg_snapshot.get("sha256") is not None \
            and eval_snapshot.get("sha256") is not None:
        flags["resultSnapshotDeterministic"] = (
            result_snapshot_id(reg_snapshot["sha256"],
                               eval_snapshot["sha256"])
            == contract.get("resultSnapshotId"))
    else:
        flags["resultSnapshotDeterministic"] = \
            contract.get("resultSnapshotId") is None

    # final status + reason codes (fail closed)
    if not registry_ok:
        result_status, reason_codes = "invalid", ["REGISTRY_INVALID"]
    elif not trace_ok:
        result_status, reason_codes = "invalid", \
            ["EVALUATION_TRACE_INVALID"]
    elif not critical_ok:
        result_status, reason_codes = "invalid", \
            ["EVALUATION_VALIDATION_FAILED"]
    elif not (lineage_ok and metadata_ok and order_ok):
        result_status, reason_codes = "invalid", \
            ["RULE_RESULT_LINEAGE_MISMATCH"]
    elif not status_ok:
        result_status, reason_codes = "invalid", \
            ["RULE_STATUS_MAPPING_INVALID"]
    elif not stable_ok:
        result_status, reason_codes = "invalid", \
            ["EVALUATION_EVIDENCE_STALE"]
    elif not input_stable:
        result_status, reason_codes = "invalid", \
            ["RESULT_INPUT_CHANGED_DURING_BUILD"]
    elif not contract_ok:
        result_status, reason_codes = "invalid", \
            ["RESULT_CONTRACT_VALIDATION_FAILED"]
    else:
        result_status = "completed"
        reason_codes = ["RESULT_READY"]
        degraded = []
        for entry in contract["triggeredResults"]:
            for fact in entry["factClaims"]:
                code = FACT_REASON_CODES.get(
                    fact["materializationStatus"])
                if code and code not in degraded:
                    degraded.append(code)
        reason_codes.extend(sorted(degraded,
                                   key=REASON_CODES.index))

    if result_status == "invalid":
        contract = _skeleton(snapshot_id, before_registry, before_trace,
                             registry_raw, trace_raw)

    contract["resultStatus"] = result_status
    contract["reasonCodes"] = reason_codes
    # result-status-gated invariants, computed on the final artifact
    flags.update(_status_gated_flags(contract, problems, flags))
    validation = {name: flags[name] for name in ORDERED_FLAG_NAMES}
    validation["problems"] = problems
    contract["validation"] = validation
    return contract


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    return {
        "registry": os.path.join(root, "Tools", "TAAgent",
                                 "performance_rule_registry.json"),
        "trace": os.path.join(root, "Saved", "TAAgent",
                              "rule_evaluation_trace.json"),
        "saved": os.path.join(root, "Saved", "TAAgent"),
        "output": os.path.join(root, "Saved", "TAAgent",
                               "rule_result_contract.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="14.3 Evidence -> Rule Result Contract: validated "
                    "registry + evaluation trace -> deterministic "
                    "result contract (no LLM, no MCP, no evidence "
                    "re-evaluation).")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to performance_rule_registry.json.")
    parser.add_argument("--trace", default=defaults["trace"],
                        help="Path to rule_evaluation_trace.json.")
    parser.add_argument("--saved-dir", default=defaults["saved"],
                        help="TAAgent Saved directory (provenance "
                             "recheck only).")
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path for rule_result_contract.json.")
    args = parser.parse_args()

    contract = build_contract(args.registry, args.trace, args.saved_dir)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(contract, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("resultStatus: %s" % contract["resultStatus"])
    print("resultSnapshotId: %s" % contract["resultSnapshotId"])
    for item in contract["allRuleResults"]:
        print("  %-40s %-14s %s"
              % (item["ruleId"], item["resultClass"], item["resultRef"]))
    print("summary: %s" % json.dumps(contract["resultSummary"],
                                     ensure_ascii=False))
    print("reasonCodes: %s" % json.dumps(contract["reasonCodes"],
                                         ensure_ascii=False))
    validation = contract["validation"]
    print("validationProblems: %d" % len(validation.get("problems", [])))
    for problem in validation.get("problems", []):
        print("  %s" % problem)
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
