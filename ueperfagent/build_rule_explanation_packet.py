"""Stage 14.4 - LLM Explanation Boundary: explanation packet builder.

Deterministic boundary between the frozen Rule Engine (14.2/14.3) and any
future LLM explanation layer.

Inputs (read ONLY):
  - the 14.3 rule result contract (Saved/TAAgent/rule_result_contract.json)
  - this stage's static policy (Tools/TAAgent/rule_explanation_policy.json)

Never read: the 14.1 registry, the 14.2 evaluation artifact, or any evidence
report / capture file. Never re-evaluate rules. Never call an LLM provider,
MCP tool, or scene/RDC API (all calls = 0 by construction).

Output: Saved/TAAgent/rule_explanation_packet.json - the only payload an LLM
explanation layer may ever receive. A source contract that fails any of the
14.3.1 validation flags (strict `is True`) fails closed: packetStatus becomes
"invalid" and no LLM-sendable payload is produced.

Also exposes render_without_llm(packet): a pure deterministic fallback
summary that adds no information beyond the packet itself.
"""

import argparse
import copy
import hashlib
import json
import os
import re
import sys

REPORT_TYPE = "rule_explanation_packet"
PACKET_SCHEMA_VERSION = 1
POLICY_TYPE = "rule_explanation_policy"

PACKET_REASON_CODES = (
    "PACKET_READY",
    "SOURCE_CONTRACT_INVALID",
    "SOURCE_CRITICAL_VALIDATION_FAILED",
    "SOURCE_CONSUMER_CONTRACT_INVALID",
    "EXPLANATION_POLICY_INVALID",
    "PACKET_SELF_VALIDATION_FAILED",
    "EXPLANATION_INPUT_CHANGED_DURING_BUILD",
)

# 14.3.1 final artifact flags: the 29 original contract flags plus the 16
# hardening flags. Every one must be the Python boolean True (missing / null /
# false / the string "true" all fail closed) for the source contract to be
# explainable.
CRITICAL_VALIDATION_KEYS = (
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

CONSUMER_CONTRACT_KEYS = (
    "llmMayExplainOnlyPublishedClaims",
    "llmMayNotReevaluateRules",
    "llmMayNotUpgradeUnknown",
    "llmMayNotTreatNotTriggeredAsNoProblem",
    "llmMayNotInventRecommendationKeys",
    "llmMayNotInferSeverity",
    "llmMayNotInferCausalityBeyondClaimLevel",
    "unmaterializedFactsMustNotBeReconstructed",
)

PACKET_FLAG_NAMES = (
    "sourceResultContractValid",
    "sourceCriticalValidationPassed",
    "sourceConsumerContractValid",
    "publishedClaimsTraceable",
    "onlyMaterializedFactsPublished",
    "unknownsNotPublishedAsClaims",
    "notTriggeredNotPublishedAsClaims",
    "recommendationKeysTriggeredOnly",
    "claimRestrictionsPreserved",
    "claimOrderPreserved",
    "resultSnapshotBound",
    "inputArtifactsStable",
    "noRawEvidenceRead",
    "noRuleReevaluation",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
    "policySemanticContractValid",
    "consumerContractExact",
)

# ---------------------------------------------------------------------------
# 14.4.1 canonical contract constants (single source of truth).
# The policy file and the response validator must consume these exact values;
# nothing may maintain a second hand-written copy that could drift.
# ---------------------------------------------------------------------------

RESPONSE_TOP_KEYS = (
    "schemaVersion",
    "responseType",
    "sourceExplanationSnapshotId",
    "summary",
    "claimExplanations",
    "unknownExplanations",
    "recommendationReferences",
    "limitations",
    "prohibitedInferenceAcknowledgement",
)
SUMMARY_KEYS = ("claimRefs", "text")
CLAIM_EXPLANATION_KEYS = ("claimId", "explanationText", "statementClass", "recommendationRefs")
UNKNOWN_EXPLANATION_KEYS = ("ruleId", "unknownReasonCodes", "explanationText", "claimsUncertainty")
RECOMMENDATION_REFERENCE_KEYS = ("recommendationKey", "relatedClaimIds")

# Flattened allowed-field list; the policy allowedResponseFields must equal
# this list exactly, same order.
RESPONSE_SCHEMA_FIELDS = (
    "schemaVersion",
    "responseType",
    "sourceExplanationSnapshotId",
    "summary",
    "summary.claimRefs",
    "summary.text",
    "claimExplanations",
    "claimExplanations.claimId",
    "claimExplanations.explanationText",
    "claimExplanations.statementClass",
    "claimExplanations.recommendationRefs",
    "unknownExplanations",
    "unknownExplanations.ruleId",
    "unknownExplanations.unknownReasonCodes",
    "unknownExplanations.explanationText",
    "unknownExplanations.claimsUncertainty",
    "recommendationReferences",
    "recommendationReferences.recommendationKey",
    "recommendationReferences.relatedClaimIds",
    "limitations",
    "prohibitedInferenceAcknowledgement",
)

SEVERITY_FIELDS = (
    "severity",
    "performanceSeverity",
    "confidence",
    "priority",
    "bottleneckScore",
    "performanceScore",
    "estimatedGpuCost",
)
COST_RANKING_FIELDS = ("topBottleneck", "slowestPass", "mostExpensive", "gpuCostRanking")
MUTATION_FIELDS = ("consoleCommand", "autoFix", "sceneMutation", "assetMutation")
INVENTION_FIELDS = ("newFact", "inferredFact")
# The policy forbiddenFields must equal this list exactly, same order.
FORBIDDEN_RESPONSE_FIELDS = SEVERITY_FIELDS + COST_RANKING_FIELDS + MUTATION_FIELDS + INVENTION_FIELDS

ACKNOWLEDGEMENT_KEYS = (
    "severityInferenceNotPerformed",
    "costRankingNotPerformed",
    "newFactsNotGenerated",
    "rulesNotReevaluated",
)

# Machine-locked explanation-layer instructions. The policy systemInstructions
# must equal this list exactly; arbitrary user-written instructions must not
# validate.
CANONICAL_SYSTEM_INSTRUCTIONS = (
    "You are an explanation layer over a deterministic rule-result contract.",
    "Use only the publishedClaims, unknownSignals, and recommendationKeys provided in the packet.",
    "Do not re-evaluate rules or re-interpret evidence.",
    "Do not infer severity, priority, cost ranking, or bottleneck conclusions.",
    "Do not invent facts, claims, or recommendation keys.",
    "Do not turn UNKNOWN signals into positive or negative claims.",
    "Do not turn not-triggered rules into statements that no problem exists.",
    "Do not infer causal or population statements where the claim contract prohibits them.",
    "Keep explanation text as a non-authoritative paraphrase of the deterministic claim text.",
    "Return structured JSON only, matching the response contract exactly.",
)

# Exact scalar values the policy must carry.
POLICY_SCALARS = {
    "schemaVersion": 1,
    "policyType": POLICY_TYPE,
    "llmRole": "explanation_only",
    "responseType": "rule_explanation_response",
    "authoritativeSourceType": "deterministic_claim_text",
    "explanationTextAuthority": "non_authoritative_paraphrase",
    "claimOrderPolicy": "packet_order_only",
}

# Exact nested policy objects (no missing keys, no extra keys, exact values).
# costRankingPolicy deliberately carries ONLY costRankingForbidden: a static
# policy must not encode any current-packet-specific result state.
POLICY_EXACT_OBJECTS = {
    "unknownPolicy": {
        "publicationAllowed": False,
        "claimReferencesAllowed": False,
        "recommendationKeysAllowed": False,
        "claimsUncertaintyRequired": True,
    },
    "notTriggeredPolicy": {
        "negativeConclusionsAllowed": False,
        "notTriggeredDoesNotMeanNoProblem": True,
    },
    "skippedRulePolicy": {
        "notInExplanationContext": True,
    },
    "recommendationPolicy": {
        "referenceOnly": True,
        "newKeysForbidden": True,
        "autoFixForbidden": True,
        "keysAreInvestigationDirectionsNotActions": True,
    },
    "severityPolicy": {
        "severityInferenceForbidden": True,
    },
    "costRankingPolicy": {
        "costRankingForbidden": True,
    },
    "evidencePolicy": {
        "rawEvidenceAccessAllowed": False,
        "evidenceSourceFieldsForbidden": True,
        "externalUrlForbidden": True,
    },
    "mutationPolicy": {
        "sceneMutationForbidden": True,
        "assetMutationForbidden": True,
        "consoleCommandForbidden": True,
    },
}

# Exact top-level key set. policyNote is free content but its key must exist.
POLICY_REQUIRED_KEYS = tuple(sorted(
    ("policyNote", "allowedResponseFields", "forbiddenFields",
     "prohibitedInferenceAcknowledgementKeys", "systemInstructions")
    + tuple(POLICY_SCALARS.keys()) + tuple(POLICY_EXACT_OBJECTS.keys())
))

# Artifact names the boundary must never touch. Built by joining split
# literals so that no joined name ever appears in this module's own source
# text (the self-scan below would otherwise flag this module).
_EVIDENCE_NAMES = tuple(
    left + right
    for left, right in (
        ("performance_", "report"),
        ("performance_", "snapshot"),
        ("shadow_", "report"),
        ("foliage_", "report"),
        ("basepass_", "report"),
        ("translucency_", "report"),
        ("postprocess_", "report"),
        ("renderdoc_analysis_", "plan"),
        ("renderdoc_drilldown_", "plan"),
        ("renderdoc_execution_budget_", "plan"),
    )
)
_TRACE_NAME = "rule_evaluation_" + "trace"
_REGISTRY_NAME = "performance_rule_" + "registry"
_CAPTURE_EXT = ".r" + "dc"
_EVALUATOR_TOKENS = (
    "rule_" + "engine",
    "evaluate_performance_" + "rules",
    "build_rule_" + "results",
)


def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return {
        "contract": os.path.join(root, "Saved", "TAAgent", "rule_result_contract.json"),
        "policy": os.path.join(root, "Tools", "TAAgent", "rule_explanation_policy.json"),
        "output": os.path.join(root, "Saved", "TAAgent", "rule_explanation_packet.json"),
    }


def _read_bytes(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def _file_sha256(path):
    data = _read_bytes(path)
    if data is None:
        return None
    return hashlib.sha256(data).hexdigest()


def _json_parse(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def packet_snapshot_id(result_snapshot_id, contract_sha256, policy_sha256):
    """Deterministic snapshot: hash of {ruleResultSnapshotId, ruleResultContractSha256, explanationPolicySha256}. No timestamp, no UUID, no randomness."""
    if not result_snapshot_id or not contract_sha256 or not policy_sha256:
        return None
    canonical = json.dumps(
        {
            "ruleResultSnapshotId": result_snapshot_id,
            "ruleResultContractSha256": contract_sha256,
            "explanationPolicySha256": policy_sha256,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Self-scan hygiene: this module must contain no evaluator machinery, no
# evidence-artifact names, and no LLM / MCP / scene integration.
# ---------------------------------------------------------------------------


def _builder_source():
    with open(os.path.abspath(__file__), "r", encoding="utf-8") as handle:
        return handle.read()


def _import_scan():
    source = _builder_source()
    forbidden = (
        "openai",
        "anthropic",
        "mcp",
        "subprocess",
        "unreal",
        "requests",
        "editor",
    ) + _EVALUATOR_TOKENS
    for line in source.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*(import|from)\s", line):
            for token in forbidden:
                if token in line:
                    return False
    return True


def _no_evidence_name_scan():
    source = _builder_source().lower()
    names = _EVIDENCE_NAMES + (_TRACE_NAME, _REGISTRY_NAME, _CAPTURE_EXT)
    for name in names:
        if name in source:
            return False
    return True


# ---------------------------------------------------------------------------
# Source contract validation (fail closed on strict Python True).
# ---------------------------------------------------------------------------


def _validate_source_shape(contract):
    problems = []
    if not isinstance(contract, dict):
        return False, ["source contract invalid: not an object"]
    if contract.get("schemaVersion") != 1:
        problems.append("source contract invalid: schemaVersion != 1")
    if contract.get("reportType") != "rule_result_contract":
        problems.append("source contract invalid: reportType is not rule_result_contract")
    if contract.get("resultStatus") != "completed":
        problems.append("source contract invalid: resultStatus != completed")
    codes = contract.get("reasonCodes")
    if not isinstance(codes, list) or not codes or codes[0] != "RESULT_READY":
        problems.append("source contract invalid: reasonCodes[0] != RESULT_READY")
    if not isinstance(contract.get("resultSnapshotId"), str) or not contract["resultSnapshotId"]:
        problems.append("source contract invalid: resultSnapshotId missing or empty")
    validation = contract.get("validation")
    if not isinstance(validation, dict):
        problems.append("source contract invalid: validation object missing")
    elif validation.get("problems") != []:
        problems.append("source contract invalid: validation.problems is not empty")
    for field in ("triggeredResults", "unknownResults", "notTriggeredRules", "skippedRules"):
        if not isinstance(contract.get(field), list):
            problems.append("source contract invalid: %s is not a list" % field)
    return not problems, problems


def _validate_source_critical(contract):
    problems = []
    if not isinstance(contract, dict):
        return False, ["critical validation failed: contract is not an object"]
    validation = contract.get("validation")
    if not isinstance(validation, dict):
        return False, ["critical validation failed: validation object missing"]
    for name in CRITICAL_VALIDATION_KEYS:
        if validation.get(name) is not True:
            problems.append(
                "critical validation failed: flag %r is missing or not the boolean True (fail closed)" % name
            )
    return not problems, problems


def _consumer_contract_ok(contract):
    problems = []
    if not isinstance(contract, dict):
        return False, ["consumer contract invalid: missing"]
    consumer = contract.get("consumerContract")
    if not isinstance(consumer, dict):
        return False, ["consumer contract invalid: missing"]
    actual_keys = set(consumer.keys())
    if actual_keys != set(CONSUMER_CONTRACT_KEYS):
        missing = sorted(set(CONSUMER_CONTRACT_KEYS) - actual_keys)
        extra = sorted(actual_keys - set(CONSUMER_CONTRACT_KEYS))
        problems.append(
            "consumer contract invalid: key set must exactly match the canonical consumer contract keys "
            "(missing: %s, extra: %s)" % (missing, extra)
        )
        return False, problems
    for key in CONSUMER_CONTRACT_KEYS:
        if consumer.get(key) is not True:
            problems.append(
                "consumer contract invalid: key %r is missing or not the boolean True (fail closed)" % key
            )
    return not problems, problems


# ---------------------------------------------------------------------------
# Policy validation.
# ---------------------------------------------------------------------------


def _validate_policy(policy):
    """Exact semantic contract: the policy must be the canonical 14.4.1 policy.

    Every top-level key set, scalar, nested object, and list is compared
    against the canonical constants above. A policy that only "looks similar"
    (missing key, extra key, drifted list, unsafe instruction, weakened flag)
    fails closed.
    """
    problems = []
    if not isinstance(policy, dict):
        return False, ["policy invalid: not an object"]
    actual_keys = set(policy.keys())
    if actual_keys != set(POLICY_REQUIRED_KEYS):
        missing = sorted(set(POLICY_REQUIRED_KEYS) - actual_keys)
        extra = sorted(actual_keys - set(POLICY_REQUIRED_KEYS))
        problems.append(
            "policy invalid: top-level key set must exactly match the canonical policy schema "
            "(missing: %s, extra: %s)" % (missing, extra)
        )
    for key, expected in POLICY_SCALARS.items():
        if policy.get(key) != expected:
            problems.append("policy invalid: %s must exactly equal %r" % (key, expected))
    if policy.get("allowedResponseFields") != list(RESPONSE_SCHEMA_FIELDS):
        problems.append(
            "policy invalid: allowedResponseFields must exactly match the canonical response schema fields (same order)"
        )
    if policy.get("forbiddenFields") != list(FORBIDDEN_RESPONSE_FIELDS):
        problems.append(
            "policy invalid: forbiddenFields must exactly match the canonical forbidden fields (same order)"
        )
    for key, expected in POLICY_EXACT_OBJECTS.items():
        if policy.get(key) != expected:
            problems.append("policy invalid: %s must exactly equal the canonical %s object" % (key, key))
    if policy.get("prohibitedInferenceAcknowledgementKeys") != list(ACKNOWLEDGEMENT_KEYS):
        problems.append(
            "policy invalid: prohibitedInferenceAcknowledgementKeys must exactly match the canonical "
            "acknowledgement keys (fixed order)"
        )
    if policy.get("systemInstructions") != list(CANONICAL_SYSTEM_INSTRUCTIONS):
        problems.append(
            "policy invalid: systemInstructions must exactly match the canonical machine-locked instruction list"
        )
    return not problems, problems


# ---------------------------------------------------------------------------
# Contract derivation helpers (shared with the response validator).
# ---------------------------------------------------------------------------


def _explain_only_contract(policy):
    return {
        "llmRole": "explanation_only",
        "rawEvidenceAccessAllowed": False,
        "ruleReevaluationAllowed": False,
        "newFactGenerationAllowed": False,
        "severityInferenceAllowed": False,
        "newRecommendationKeyAllowed": False,
    }


def _response_contract(policy):
    return {
        "responseType": "rule_explanation_response",
        "allowedResponseFields": list(policy.get("allowedResponseFields") or []),
        "forbiddenFields": list(policy.get("forbiddenFields") or []),
        "explanationTextAuthority": policy.get("explanationTextAuthority"),
        "claimOrderPolicy": policy.get("claimOrderPolicy"),
        "authoritativeSourceType": policy.get("authoritativeSourceType"),
        "prohibitedInferenceAcknowledgementKeys": list(policy.get("prohibitedInferenceAcknowledgementKeys") or []),
        "systemInstructions": list(policy.get("systemInstructions") or []),
    }


def _aggregate_keys(contract):
    keys = []
    for entry in contract.get("triggeredResults") or []:
        for key in entry.get("recommendationKeys") or []:
            if key not in keys:
                keys.append(key)
    return keys


# ---------------------------------------------------------------------------
# Packet materialization.
# ---------------------------------------------------------------------------


def _packet_skeleton(snapshot_id, source_result_snapshot_id, hashes):
    return {
        "schemaVersion": PACKET_SCHEMA_VERSION,
        "reportType": REPORT_TYPE,
        "packetStatus": None,
        "explanationSnapshotId": snapshot_id,
        "sourceHashes": {
            "ruleResultContract": hashes.get("contract"),
            "explanationPolicy": hashes.get("policy"),
        },
        "sourceResultSnapshotId": source_result_snapshot_id,
        "publishedClaims": [],
        "unknownSignals": [],
        "notTriggeredRules": [],
        "suppressedFactCount": 0,
        "skippedRuleCount": 0,
        "recommendationKeys": [],
        "globalRestrictions": {},
        "explainOnlyContract": {},
        "responseContract": {},
        "validation": {},
        "reasonCodes": [],
    }


def _materialize_packet(contract, policy, snapshot_id, hashes):
    packet = _packet_skeleton(snapshot_id, contract.get("resultSnapshotId"), hashes)
    suppressed = 0
    for entry in contract.get("triggeredResults") or []:
        statement = entry.get("statementContract") or {}
        for fact_index, fact in enumerate(entry.get("factClaims") or []):
            status = fact.get("materializationStatus")
            text = fact.get("text")
            if status in ("materialized", "no_bindings") and isinstance(text, str) and text:
                packet["publishedClaims"].append(
                    {
                        "claimId": "%s.fact.%d" % (entry["ruleId"], fact_index),
                        "ruleId": entry["ruleId"],
                        "resultCode": entry["resultCode"],
                        "domain": entry["domain"],
                        "scope": entry["scope"],
                        "claimLevel": entry["claimLevel"],
                        "statementClass": statement.get("allowedStatementClass"),
                        "text": text,
                        "recommendationKeys": list(entry.get("recommendationKeys") or []),
                        "consumerRestrictions": list(entry.get("consumerRestrictions") or []),
                        "causalStatementAllowed": statement.get("causalStatementAllowed") is True,
                        "populationStatementAllowed": statement.get("populationStatementAllowed") is True,
                    }
                )
            else:
                suppressed += 1
    packet["suppressedFactCount"] = suppressed
    packet["skippedRuleCount"] = len(contract.get("skippedRules") or [])
    packet["unknownSignals"] = [
        {
            "ruleId": entry["ruleId"],
            "resultCode": entry["resultCode"],
            "unknownReasonCodes": list(entry.get("unknownReasonCodes") or []),
            "evidenceGaps": copy.deepcopy(entry.get("evidenceGaps") or []),
            "publicationAllowed": False,
            "recommendationKeys": [],
        }
        for entry in contract.get("unknownResults") or []
    ]
    packet["notTriggeredRules"] = [
        {
            "ruleId": entry["ruleId"],
            "resultCode": entry["resultCode"],
            "notTriggeredDoesNotMeanNoProblem": True,
        }
        for entry in contract.get("notTriggeredRules") or []
    ]
    packet["recommendationKeys"] = _aggregate_keys(contract)
    packet["globalRestrictions"] = copy.deepcopy(contract.get("consumerContract") or {})
    packet["explainOnlyContract"] = _explain_only_contract(policy)
    packet["responseContract"] = _response_contract(policy)
    return packet


# ---------------------------------------------------------------------------
# Packet self-validation: every flag recomputed from the built artifact so a
# synthetic corruption flips the named flag.
# ---------------------------------------------------------------------------


def _validate_packet(packet, contract, policy, hashes, input_stable):
    flags = {name: True for name in PACKET_FLAG_NAMES}
    problems = []

    shape_ok, shape_problems = _validate_source_shape(contract)
    flags["sourceResultContractValid"] = shape_ok
    critical_ok, critical_problems = _validate_source_critical(contract)
    flags["sourceCriticalValidationPassed"] = critical_ok
    consumer_ok, consumer_problems = _consumer_contract_ok(contract)
    flags["sourceConsumerContractValid"] = consumer_ok
    flags["consumerContractExact"] = consumer_ok
    policy_ok, policy_problems = _validate_policy(policy)
    flags["policySemanticContractValid"] = policy_ok
    problems.extend(shape_problems)
    problems.extend(critical_problems)
    problems.extend(consumer_problems)
    if not policy_ok:
        problems.extend(policy_problems)
    contract_ok = shape_ok and critical_ok and consumer_ok

    expected = []
    if contract_ok:
        for entry in contract["triggeredResults"]:
            statement = entry.get("statementContract") or {}
            for fact_index, fact in enumerate(entry.get("factClaims") or []):
                status = fact.get("materializationStatus")
                text = fact.get("text")
                if status in ("materialized", "no_bindings") and isinstance(text, str) and text:
                    expected.append((entry, fact_index, text, statement))

    published = packet.get("publishedClaims")
    if not isinstance(published, list):
        flags["publishedClaimsTraceable"] = False
        flags["onlyMaterializedFactsPublished"] = False
        flags["claimOrderPreserved"] = False
        flags["unknownsNotPublishedAsClaims"] = False
        flags["notTriggeredNotPublishedAsClaims"] = False
        flags["claimRestrictionsPreserved"] = False
    else:
        expected_ids = ["%s.fact.%d" % (entry["ruleId"], index) for entry, index, _, _ in expected]
        actual_ids = [claim.get("claimId") for claim in published]
        flags["onlyMaterializedFactsPublished"] = set(actual_ids) == set(expected_ids)
        flags["claimOrderPreserved"] = actual_ids == expected_ids

        by_id = {
            "%s.fact.%d" % (entry["ruleId"], index): (entry, text, statement)
            for entry, index, text, statement in expected
        }
        traceable = True
        for claim in published:
            match = by_id.get(claim.get("claimId"))
            if match is None:
                traceable = False
                continue
            entry, text, statement = match
            if claim.get("ruleId") != entry["ruleId"]:
                traceable = False
            if claim.get("resultCode") != entry["resultCode"]:
                traceable = False
            if claim.get("domain") != entry.get("domain"):
                traceable = False
            if claim.get("scope") != entry.get("scope"):
                traceable = False
            if claim.get("claimLevel") != entry.get("claimLevel"):
                traceable = False
            if claim.get("statementClass") != statement.get("allowedStatementClass"):
                traceable = False
            if claim.get("text") != text:
                traceable = False
            if claim.get("recommendationKeys") != list(entry.get("recommendationKeys") or []):
                traceable = False
            if claim.get("consumerRestrictions") != list(entry.get("consumerRestrictions") or []):
                traceable = False
            if claim.get("causalStatementAllowed") != (statement.get("causalStatementAllowed") is True):
                traceable = False
            if claim.get("populationStatementAllowed") != (statement.get("populationStatementAllowed") is True):
                traceable = False
        flags["publishedClaimsTraceable"] = traceable

        restrictions_preserved = traceable
        if packet.get("globalRestrictions") != copy.deepcopy(contract.get("consumerContract") or {}):
            restrictions_preserved = False
        if packet.get("explainOnlyContract") != _explain_only_contract(policy):
            restrictions_preserved = False
        if packet.get("responseContract") != _response_contract(policy):
            restrictions_preserved = False
        flags["claimRestrictionsPreserved"] = restrictions_preserved

        unknown_ids = [entry.get("ruleId") for entry in (contract.get("unknownResults") or [])]
        not_triggered_ids = [entry.get("ruleId") for entry in (contract.get("notTriggeredRules") or [])]
        flags["unknownsNotPublishedAsClaims"] = all(
            claim.get("ruleId") not in unknown_ids for claim in published
        )
        flags["notTriggeredNotPublishedAsClaims"] = all(
            claim.get("ruleId") not in not_triggered_ids for claim in published
        )

    keys = packet.get("recommendationKeys")
    if isinstance(keys, list) and contract_ok:
        flags["recommendationKeysTriggeredOnly"] = keys == _aggregate_keys(contract)
    else:
        flags["recommendationKeysTriggeredOnly"] = False

    snapshot_ok = True
    if packet.get("sourceResultSnapshotId") != (contract.get("resultSnapshotId") if contract_ok else None):
        snapshot_ok = False
    source_hashes = packet.get("sourceHashes")
    if not isinstance(source_hashes, dict):
        snapshot_ok = False
    else:
        if source_hashes.get("ruleResultContract") != hashes.get("contract"):
            snapshot_ok = False
        if source_hashes.get("explanationPolicy") != hashes.get("policy"):
            snapshot_ok = False
    if hashes.get("contract") and hashes.get("policy") and packet.get("sourceResultSnapshotId"):
        expected_snapshot = packet_snapshot_id(
            packet["sourceResultSnapshotId"], hashes["contract"], hashes["policy"]
        )
        if packet.get("explanationSnapshotId") != expected_snapshot:
            snapshot_ok = False
    flags["resultSnapshotBound"] = snapshot_ok

    flags["inputArtifactsStable"] = input_stable is True
    flags["noRawEvidenceRead"] = _no_evidence_name_scan()
    flags["noRuleReevaluation"] = _import_scan() and _no_evidence_name_scan()
    flags["noLlmCalls"] = _import_scan()
    flags["noMcpCalls"] = _import_scan()
    flags["noSceneReads"] = _import_scan()

    for name in PACKET_FLAG_NAMES:
        if flags[name] is not True:
            problems.append("packet flag %s is false" % name)
    return flags, problems


# ---------------------------------------------------------------------------
# Build entry point (fail-closed cascade).
# ---------------------------------------------------------------------------


def _finalize_invalid(packet, flags, problems, code):
    packet["packetStatus"] = "invalid"
    packet["publishedClaims"] = []
    packet["unknownSignals"] = []
    packet["notTriggeredRules"] = []
    packet["suppressedFactCount"] = 0
    packet["skippedRuleCount"] = 0
    packet["recommendationKeys"] = []
    packet["reasonCodes"] = [code]
    packet["validation"] = {name: flags.get(name, False) for name in PACKET_FLAG_NAMES}
    packet["validation"]["problems"] = list(problems)
    return packet


def build_packet(contract_path, policy_path):
    problems = []
    before_contract = _file_sha256(contract_path)
    before_policy = _file_sha256(policy_path)
    contract = _json_parse(_read_bytes(contract_path))
    policy = _json_parse(_read_bytes(policy_path))
    hashes = {"contract": before_contract, "policy": before_policy}

    snapshot_id = None
    if contract is not None and policy is not None and before_contract and before_policy:
        snapshot_id = packet_snapshot_id(contract.get("resultSnapshotId"), before_contract, before_policy)
    packet = _packet_skeleton(snapshot_id, contract.get("resultSnapshotId") if contract else None, hashes)

    policy_ok, policy_problems = _validate_policy(policy)
    problems.extend(policy_problems)
    if not policy_ok:
        return _finalize_invalid(packet, {}, problems, "EXPLANATION_POLICY_INVALID")

    shape_ok, shape_problems = _validate_source_shape(contract)
    problems.extend(shape_problems)
    if not shape_ok:
        return _finalize_invalid(packet, {"sourceResultContractValid": False}, problems, "SOURCE_CONTRACT_INVALID")

    critical_ok, critical_problems = _validate_source_critical(contract)
    problems.extend(critical_problems)
    if not critical_ok:
        return _finalize_invalid(
            packet,
            {"sourceResultContractValid": True, "sourceCriticalValidationPassed": False},
            problems,
            "SOURCE_CRITICAL_VALIDATION_FAILED",
        )

    consumer_ok, consumer_problems = _consumer_contract_ok(contract)
    problems.extend(consumer_problems)
    if not consumer_ok:
        return _finalize_invalid(
            packet,
            {"sourceResultContractValid": True, "sourceCriticalValidationPassed": True, "sourceConsumerContractValid": False},
            problems,
            "SOURCE_CONSUMER_CONTRACT_INVALID",
        )

    packet = _materialize_packet(contract, policy, snapshot_id, hashes)
    artifact_flags, artifact_problems = _validate_packet(packet, contract, policy, hashes, input_stable=True)
    problems.extend(artifact_problems)

    after_contract = _file_sha256(contract_path)
    after_policy = _file_sha256(policy_path)
    stable = after_contract == before_contract and after_policy == before_policy
    artifact_flags["inputArtifactsStable"] = stable
    if not stable:
        problems.append("input artifact changed during build (before/after hash mismatch)")
        return _finalize_invalid(packet, artifact_flags, problems, "EXPLANATION_INPUT_CHANGED_DURING_BUILD")

    if not all(artifact_flags.values()) or artifact_problems:
        return _finalize_invalid(packet, artifact_flags, problems, "PACKET_SELF_VALIDATION_FAILED")

    packet["packetStatus"] = "ready"
    packet["reasonCodes"] = ["PACKET_READY"]
    packet["validation"] = {name: artifact_flags[name] for name in PACKET_FLAG_NAMES}
    packet["validation"]["problems"] = []
    return packet


# ---------------------------------------------------------------------------
# Deterministic fallback: renders the packet with no LLM at all.
# Adds no information beyond the packet (exact claim text, rule ids, reason
# codes, recommendation keys) and is byte-stable for the same packet.
# ---------------------------------------------------------------------------


def render_without_llm(packet):
    lines = ["Deterministic rule-result summary (rendered without LLM)."]
    for claim in packet.get("publishedClaims") or []:
        lines.append("- %s" % claim.get("text"))
    for signal in packet.get("unknownSignals") or []:
        lines.append("- %s: %s" % (signal.get("ruleId"), ", ".join(signal.get("unknownReasonCodes") or [])))
    for rule in packet.get("notTriggeredRules") or []:
        lines.append("- %s: not triggered (notTriggeredDoesNotMeanNoProblem=true)" % rule.get("ruleId"))
    keys = packet.get("recommendationKeys") or []
    if keys:
        lines.append("Recommendation keys: " + ", ".join(keys))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------


def main(argv=None):
    defaults = default_paths()
    parser = argparse.ArgumentParser(description="Build the 14.4 LLM explanation packet from the 14.3 rule result contract.")
    parser.add_argument("--contract", default=defaults["contract"])
    parser.add_argument("--policy", default=defaults["policy"])
    parser.add_argument("--output", default=defaults["output"])
    args = parser.parse_args(argv)

    packet = build_packet(args.contract, args.policy)
    payload = json.dumps(packet, sort_keys=True, ensure_ascii=False, indent=2)
    with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)
        handle.write("\n")

    print("explanation packet -> %s" % args.output)
    print("packetStatus: %s" % packet.get("packetStatus"))
    print("explanationSnapshotId: %s" % (packet.get("explanationSnapshotId") or "-"))
    print("publishedClaims: %d" % len(packet.get("publishedClaims") or []))
    print("unknownSignals: %d" % len(packet.get("unknownSignals") or []))
    print("notTriggeredRules: %d" % len(packet.get("notTriggeredRules") or []))
    print("recommendationKeys: %d" % len(packet.get("recommendationKeys") or []))
    print("reasonCodes: %s" % ", ".join(packet.get("reasonCodes") or []))
    print("validation problems: %d" % len((packet.get("validation") or {}).get("problems") or []))
    return 0 if packet.get("packetStatus") == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
