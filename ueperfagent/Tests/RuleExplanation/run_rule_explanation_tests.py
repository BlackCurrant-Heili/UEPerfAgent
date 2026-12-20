#!/usr/bin/env python3
r"""run_rule_explanation_tests.py - 14.4 / 14.4.1 LLM Explanation Boundary test matrix.

Covers the 14.4 negative-test list plus: builder/validator hygiene (no LLM /
MCP / scene / rule machinery / evidence names in source), real packet
structure (claims / unknown signals / not-triggered / recommendation keys /
restrictions), snapshot determinism, deterministic fallback, valid synthetic
response, per-flag response corruption (ghost claims, unknown upgrade,
recommendation injection, severity / cost / mutation / evidence fields,
claim reorder, statement-class / causal / population upgrades, unknown reason
drift, stale snapshot, duplicates, schema violations), packet fail-closed
cascades (invalid source, critical flag, consumer key, problems, during-build
input change), unmaterialized-fact suppression via a degraded 14.3 contract,
unknown->claim and false->claim packet artifacts, and determinism 10x.

14.4.1 additions: packet lineage re-verification via deterministic rebuild
(packetMatchesSourceContract + contract-hash / snapshot / policy-hash
binding), packet tamper regressions A-E, policy exact-semantic-contract and
drift regressions, stale-policy pairing, exact consumer-contract /
globalRestrictions key sets (contradictory-key tests), zero-claim packet
legality (0 claims + unknown / not-triggered), recommendation
related-claim provenance (cross-claim, shared-key, duplicate, empty),
external-reference lexical scan (with false-positive guard).
No LLM, no MCP, no scene reads.
"""

import copy
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def spec_load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = spec_load("explanation_builder",
                    os.path.join(TOOLS, "build_rule_explanation_packet.py"))
validator = spec_load("explanation_validator",
                      os.path.join(TOOLS, "validate_rule_explanation.py"))
builder143 = spec_load("results_builder",
                       os.path.join(TOOLS, "build_rule_results.py"))

ROOT = os.path.dirname(os.path.dirname(TOOLS))
SAVED = os.path.join(ROOT, "Saved", "TAAgent")
REGISTRY_PATH = os.path.join(TOOLS, "performance_rule_registry.json")
TRACE_PATH = os.path.join(SAVED, "rule_evaluation_trace.json")
POLICY_PATH = os.path.join(TOOLS, "rule_explanation_policy.json")
CONTRACT_PATH = os.path.join(SAVED, "rule_result_contract.json")

EVIDENCE_FILES = ("basepass_report.json", "shadow_report.json",
                  "performance_report.json", "postprocess_report.json",
                  "foliage_report.json")

failures = []
tmp_dirs = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-64s %s" % (label, "PASS" if ok else "FAIL"))


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def file_sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def dumps(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


def make_fixture():
    """Copies the real registry / trace / evidence into a fresh tmp."""
    tmp = tempfile.mkdtemp()
    tmp_dirs.append(tmp)
    for name in EVIDENCE_FILES:
        shutil.copy(os.path.join(SAVED, name), os.path.join(tmp, name))
    write_json(os.path.join(tmp, "performance_rule_registry.json"),
               load_json(REGISTRY_PATH))
    write_json(os.path.join(tmp, "rule_evaluation_trace.json"),
               load_json(TRACE_PATH))
    return tmp


def build_in(tmp):
    return builder143.build_contract(
        os.path.join(tmp, "performance_rule_registry.json"),
        os.path.join(tmp, "rule_evaluation_trace.json"),
        tmp)


def mutate_trace(tmp, fn):
    path = os.path.join(tmp, "rule_evaluation_trace.json")
    trace = load_json(path)
    fn(trace)
    write_json(path, trace)


def write_contract_to_tmp(tmp, contract):
    path = os.path.join(tmp, "rule_result_contract.json")
    write_json(path, contract)
    return path


def mutate_registry(tmp, fn):
    path = os.path.join(tmp, "performance_rule_registry.json")
    registry = load_json(path)
    fn(registry)
    write_json(path, registry)


policy = load_json(POLICY_PATH)
real_contract = builder143.build_contract(REGISTRY_PATH, TRACE_PATH, SAVED)
real_packet = builder.build_packet(CONTRACT_PATH, POLICY_PATH)
valid_response = validator.synthetic_valid_response(real_packet)


def validate_with(packet, response, policy_dict, contract_dict,
                  contract_path, policy_path):
    return validator.validate_response(packet, response, policy_dict,
                                       contract_dict, contract_path,
                                       policy_path)


valid_result = validate_with(real_packet, valid_response, policy,
                             real_contract, CONTRACT_PATH, POLICY_PATH)

HASHES = {
    "contract": file_sha256(CONTRACT_PATH),
    "policy": file_sha256(POLICY_PATH),
}


def corrupted_response(fn):
    response = copy.deepcopy(valid_response)
    fn(response)
    return response


def validate_corrupted(fn):
    return validate_with(real_packet, corrupted_response(fn), policy,
                         real_contract, CONTRACT_PATH, POLICY_PATH)


def tampered_packet(fn):
    packet_copy = copy.deepcopy(real_packet)
    fn(packet_copy)
    return packet_copy


def validate_packet_corruption(fn):
    return validate_with(tampered_packet(fn), valid_response, policy,
                         real_contract, CONTRACT_PATH, POLICY_PATH)


def entry_by_rule_id(contract, rule_id):
    for entry in contract.get("triggeredResults") or []:
        if entry.get("ruleId") == rule_id:
            return entry
    return None


# ---------------------------------------------------------------------------
# 1. Builder / validator hygiene (source scans, no LLM / MCP / scene /
#    rule machinery / evidence names)
# ---------------------------------------------------------------------------

builder_source = open(os.path.join(TOOLS, "build_rule_explanation_packet.py"),
                      "r", encoding="utf-8-sig").read()
validator_source = open(os.path.join(TOOLS, "validate_rule_explanation.py"),
                        "r", encoding="utf-8-sig").read()

check("hygiene: packet builder has no forbidden imports (openai/anthropic/"
      "mcp/subprocess/unreal/requests/editor/evaluator machinery)",
      builder._import_scan() is True)
check("hygiene: packet builder source has no evidence / registry / trace / "
      "capture names", builder._no_evidence_name_scan() is True)
check("hygiene: validator has no forbidden imports (openai/anthropic/"
      "mcp/subprocess/unreal/requests/editor/evaluator machinery)",
      validator._import_scan() is True)
check("hygiene: validator source has no evidence / registry / trace names "
      "as literals",
      not re.search(r"performance_report|shadow_report|basepass_report|"
                    r"foliage_report|translucency_report|postprocess_report|"
                    r"performance_snapshot|renderdoc_analysis_plan|"
                    r"renderdoc_drilldown_plan|"
                    r"renderdoc_execution_budget_plan|"
                    r"rule_evaluation_trace|performance_rule_registry",
                    validator_source))
check("hygiene: packet builder source has no evidence / registry / trace "
      "names as literals",
      not re.search(r"performance_report|shadow_report|basepass_report|"
                    r"foliage_report|translucency_report|postprocess_report|"
                    r"performance_snapshot|renderdoc_analysis_plan|"
                    r"renderdoc_drilldown_plan|"
                    r"renderdoc_execution_budget_plan|"
                    r"rule_evaluation_trace|performance_rule_registry",
                    builder_source))

# ---------------------------------------------------------------------------
# 2. Policy / module consistency
# ---------------------------------------------------------------------------

check("policy: _validate_policy passes", builder._validate_policy(policy)[0])
check("policy: exact top-level key set (20 keys)",
      set(policy.keys()) == set(builder.POLICY_REQUIRED_KEYS)
      and len(policy) == 20)
check("policy: allowedResponseFields == builder RESPONSE_SCHEMA_FIELDS "
      "(single source, same order)",
      policy["allowedResponseFields"]
      == list(builder.RESPONSE_SCHEMA_FIELDS))
check("policy: forbiddenFields == builder FORBIDDEN_RESPONSE_FIELDS "
      "(single source, same order)",
      policy["forbiddenFields"]
      == list(builder.FORBIDDEN_RESPONSE_FIELDS))
check("policy: forbiddenFields has 17 entries",
      len(policy["forbiddenFields"]) == 17)
check("policy: validator aliases the builder canonical constants (no "
      "hand-typed copy)",
      list(validator.SCHEMA_FIELDS) == list(builder.RESPONSE_SCHEMA_FIELDS)
      and list(validator.FORBIDDEN_FIELDS)
      == list(builder.FORBIDDEN_RESPONSE_FIELDS))
check("policy: costRankingPolicy carries ONLY costRankingForbidden (static "
      "policy must not encode current-packet state)",
      policy["costRankingPolicy"] == {"costRankingForbidden": True})
check("policy: prohibitedInferenceAcknowledgementKeys == canonical fixed "
      "order",
      policy["prohibitedInferenceAcknowledgementKeys"]
      == list(builder.ACKNOWLEDGEMENT_KEYS))
check("policy: systemInstructions == canonical machine-locked list",
      policy["systemInstructions"]
      == list(builder.CANONICAL_SYSTEM_INSTRUCTIONS))
check("cross-module: packet critical keys == 14.3.1 ORDERED_FLAG_NAMES "
      "(45 entries)",
      list(builder.CRITICAL_VALIDATION_KEYS)
      == list(builder143.ORDERED_FLAG_NAMES)
      and len(builder.CRITICAL_VALIDATION_KEYS) == 45)
check("cross-module: packet consumer keys == 14.3 CONSUMER_CONTRACT",
      list(builder.CONSUMER_CONTRACT_KEYS)
      == list(builder143.CONSUMER_CONTRACT))

# ---------------------------------------------------------------------------
# 3. Real packet structure
# ---------------------------------------------------------------------------

check("packet: packetStatus ready", real_packet["packetStatus"] == "ready")
check("packet: reasonCodes == [PACKET_READY]",
      real_packet["reasonCodes"] == ["PACKET_READY"])
check("packet: 4 publishedClaims", len(real_packet["publishedClaims"]) == 4)
check("packet: 1 unknownSignals", len(real_packet["unknownSignals"]) == 1)
check("packet: 0 notTriggeredRules",
      len(real_packet["notTriggeredRules"]) == 0)
check("packet: 4 recommendationKeys",
      len(real_packet["recommendationKeys"]) == 4)
check("packet: suppressedFactCount 0",
      real_packet["suppressedFactCount"] == 0)
check("packet: skippedRuleCount 0", real_packet["skippedRuleCount"] == 0)

expected_snapshot = builder.packet_snapshot_id(
    real_contract["resultSnapshotId"],
    HASHES["contract"], HASHES["policy"])
check("packet: explanationSnapshotId == SHA-256({ruleResultSnapshotId, "
      "contractSha256, policySha256})",
      real_packet["explanationSnapshotId"] == expected_snapshot
      and real_packet["explanationSnapshotId"] is not None)
check("packet: sourceResultSnapshotId == 14.3 resultSnapshotId",
      real_packet["sourceResultSnapshotId"]
      == real_contract["resultSnapshotId"])
check("packet: sourceHashes record the 14.3 contract + policy sha256",
      real_packet["sourceHashes"]["ruleResultContract"] == HASHES["contract"]
      and real_packet["sourceHashes"]["explanationPolicy"] == HASHES["policy"])

check("packet: all 19 packet validation flags true",
      all(real_packet["validation"].get(name) is True
          for name in builder.PACKET_FLAG_NAMES)
      and real_packet["validation"].get("problems") == [])

check("packet: claim order follows the 14.3 contract order",
      [claim["claimId"] for claim in real_packet["publishedClaims"]]
      == ["scene.alignment_unverified.fact.0",
          "shadow.wpo_candidate_present.fact.0",
          "basepass.masked_candidate_present.fact.0",
          "renderdoc.gpu_timing_missing.fact.0"])
check("packet: recommendation key order is stable first-appearance order",
      real_packet["recommendationKeys"]
      == ["same_state_recapture", "review_wpo_shadow_interaction",
          "review_masked_materials", "acquire_gpu_timing"])

alignment = real_packet["publishedClaims"][0]
check("packet: alignment claim carries same_state_recapture + all 4 "
      "restrictions, investigation class",
      alignment["recommendationKeys"] == ["same_state_recapture"]
      and alignment["consumerRestrictions"]
      == ["no_bottleneck_claim", "no_gpu_cost_claim", "no_causal_claim",
          "no_population_claim"]
      and alignment["statementClass"] == "investigation_signal_only"
      and alignment["causalStatementAllowed"] is False
      and alignment["populationStatementAllowed"] is False)

wpo = real_packet["publishedClaims"][1]
check("packet: WPO claim keeps no_population_claim",
      "no_population_claim" in wpo["consumerRestrictions"]
      and wpo["populationStatementAllowed"] is False)

masked = real_packet["publishedClaims"][2]
check("packet: masked claim keeps 344 text + no_bottleneck / no_gpu_cost / "
      "no_causal, population allowed",
      "344" in masked["text"]
      and "no_bottleneck_claim" in masked["consumerRestrictions"]
      and "no_gpu_cost_claim" in masked["consumerRestrictions"]
      and "no_causal_claim" in masked["consumerRestrictions"]
      and "no_population_claim" not in masked["consumerRestrictions"]
      and masked["populationStatementAllowed"] is True)

timing = real_packet["publishedClaims"][3]
check("packet: timing-missing claim is diagnostic, key acquire_gpu_timing",
      timing["statementClass"] == "diagnostic_signal_only"
      and timing["recommendationKeys"] == ["acquire_gpu_timing"]
      and "no_bottleneck_claim" in timing["consumerRestrictions"]
      and "no_gpu_cost_claim" in timing["consumerRestrictions"])

attribution = real_packet["unknownSignals"][0]
check("packet: attribution is an unknown signal, never a published claim",
      attribution["ruleId"] == "renderdoc.object_attribution_missing"
      and all(claim["ruleId"] != attribution["ruleId"]
              for claim in real_packet["publishedClaims"])
      and attribution["publicationAllowed"] is False
      and attribution["recommendationKeys"] == []
      and attribution["unknownReasonCodes"]
      == ["REQUIRED_EVIDENCE_UNAVAILABLE", "EVIDENCE_PATH_MISSING"]
      and len(attribution["evidenceGaps"]) == 1)

check("packet: globalRestrictions == 14.3 consumerContract (8 keys True)",
      real_packet["globalRestrictions"] == real_contract["consumerContract"]
      and all(value is True
              for value in real_packet["globalRestrictions"].values())
      and len(real_packet["globalRestrictions"]) == 8)

check("packet: explainOnlyContract is the 6-field explain-only contract",
      real_packet["explainOnlyContract"]
      == {"llmRole": "explanation_only",
          "rawEvidenceAccessAllowed": False,
          "ruleReevaluationAllowed": False,
          "newFactGenerationAllowed": False,
          "severityInferenceAllowed": False,
          "newRecommendationKeyAllowed": False})

check("packet: responseContract carries policy fields + system instructions",
      real_packet["responseContract"]["responseType"]
      == "rule_explanation_response"
      and real_packet["responseContract"]["allowedResponseFields"]
      == policy["allowedResponseFields"]
      and real_packet["responseContract"]["forbiddenFields"]
      == policy["forbiddenFields"]
      and real_packet["responseContract"]["explanationTextAuthority"]
      == "non_authoritative_paraphrase"
      and real_packet["responseContract"]["claimOrderPolicy"]
      == "packet_order_only"
      and real_packet["responseContract"]["systemInstructions"]
      == policy["systemInstructions"])

check("packet: does not embed the raw 14.3 contract",
      "triggeredResults" not in real_packet
      and "unknownResults" not in real_packet
      and "allRuleResults" not in real_packet
      and "resultSummary" not in real_packet
      and "factClaims" not in real_packet)

check("packet: claim text carries no evidence file paths / capture paths",
      all(".rdc" not in claim["text"].lower()
          for claim in real_packet["publishedClaims"]))

packet_bytes = dumps(real_packet).encode("utf-8")
check("packet: serialized size < 50 KB", len(packet_bytes) < 50 * 1024,
      "%d bytes" % len(packet_bytes))

# ---------------------------------------------------------------------------
# 4. Packet determinism (10x byte-stable)
# ---------------------------------------------------------------------------

packet_hashes = set()
for _ in range(10):
    packet_hashes.add(dumps(builder.build_packet(
        CONTRACT_PATH, POLICY_PATH)))
check("packet: determinism 10x byte-stable", len(packet_hashes) == 1)

# ---------------------------------------------------------------------------
# 5. Deterministic fallback (render_without_llm)
# ---------------------------------------------------------------------------

fallback = builder.render_without_llm(real_packet)
fallback_hashes = set(builder.render_without_llm(real_packet)
                      for _ in range(10))
check("fallback: 10x byte-stable", len(fallback_hashes) == 1)
check("fallback: contains all 4 deterministic claim texts",
      all(claim["text"] in fallback
          for claim in real_packet["publishedClaims"]))
check("fallback: contains the unknown ruleId and both reason codes",
      "renderdoc.object_attribution_missing" in fallback
      and "REQUIRED_EVIDENCE_UNAVAILABLE" in fallback
      and "EVIDENCE_PATH_MISSING" in fallback)
check("fallback: contains all 4 recommendation keys",
      all(key in fallback for key in real_packet["recommendationKeys"]))
check("fallback: adds no new information (no severity / cost / invented "
      "tokens)",
      not re.search(r"bottleneck|severity|slowest|expensive|top", fallback,
                    re.IGNORECASE))

# ---------------------------------------------------------------------------
# 6. Valid synthetic response -> validationStatus valid
# ---------------------------------------------------------------------------

check("valid response: validationStatus == valid",
      valid_result["validationStatus"] == "valid")
check("valid response: all 31 validation flags true",
      all(valid_result["validation"].get(name) is True
          for name in validator.VALIDATION_FLAG_NAMES)
      and sum(1 for value in valid_result["validation"].values()
              if value is True) == 31)
check("valid response: problems empty", valid_result["problems"] == [])
check("valid response: no defense-in-depth warnings",
      valid_result["defenseInDepthWarnings"] == [])
check("valid response: sourceExplanationSnapshotId echoed from packet",
      valid_result["sourceExplanationSnapshotId"]
      == real_packet["explanationSnapshotId"])

validation_bytes = dumps(valid_result).encode("utf-8")
check("valid response: validation output < 30 KB",
      len(validation_bytes) < 30 * 1024, "%d bytes" % len(validation_bytes))

validation_hashes = set()
for _ in range(10):
    validation_hashes.add(dumps(validate_with(
        real_packet, valid_response, policy, real_contract,
        CONTRACT_PATH, POLICY_PATH)))
check("valid response: validation determinism 10x byte-stable (includes "
      "the packet rebuild)", len(validation_hashes) == 1)

# ---------------------------------------------------------------------------
# 7. Response corruption matrix: every named flag flips
# ---------------------------------------------------------------------------

ghost = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "claimId", "fake.rule.fact.0"))
check("ghost claim -> claimReferencesValid false",
      ghost["validation"]["claimReferencesValid"] is False)

upgrade_unknown = validate_corrupted(
    lambda r: r["claimExplanations"].append({
        "claimId": "renderdoc.object_attribution_missing.fact.0",
        "explanationText": "unknown rule as claim",
        "statementClass": "diagnostic_signal_only",
        "recommendationRefs": []}))
check("unknown rule placed in claimExplanations -> noInventedClaims false",
      upgrade_unknown["validation"]["noInventedClaims"] is False
      and upgrade_unknown["validation"]["claimReferencesValid"] is False)

key_injection = validate_corrupted(
    lambda r: r["recommendationReferences"][0].__setitem__(
        "recommendationKey", "disable_all_shadows"))
check("injected recommendation key -> noInventedRecommendationKeys false",
      key_injection["validation"]["noInventedRecommendationKeys"] is False
      and key_injection["validation"]["recommendationReferencesValid"] is False
      and key_injection["validation"]["recommendationLineagePreserved"] is False)

severity_injection = validate_corrupted(
    lambda r: r.__setitem__("severity", "critical"))
check("severity field -> noSeverityFields false",
      severity_injection["validation"]["noSeverityFields"] is False)

cost_injection = validate_corrupted(
    lambda r: r.__setitem__("topBottleneck", "BasePass"))
check("topBottleneck field -> noCostRankingFields false",
      cost_injection["validation"]["noCostRankingFields"] is False)

mutation_injection = validate_corrupted(
    lambda r: r.__setitem__("consoleCommand", "r.VSM 0"))
check("consoleCommand field -> noMutationInstructions false",
      mutation_injection["validation"]["noMutationInstructions"] is False)

reorder = validate_corrupted(
    lambda r: r["claimExplanations"].reverse())
check("reversed claim order -> claimOrderPreserved false",
      reorder["validation"]["claimOrderPreserved"] is False
      and reorder["validation"]["claimReferencesValid"] is True)

class_upgrade = validate_corrupted(
    lambda r: r["claimExplanations"][1].__setitem__(
        "statementClass", "measured_cost_statement_allowed"))
check("WPO statementClass -> measured_cost_statement_allowed -> "
      "claimStatementClassesPreserved false",
      class_upgrade["validation"]["claimStatementClassesPreserved"] is False
      and class_upgrade["validation"]["consumerRestrictionsRespected"] is False)

causal_upgrade = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "statementClass", "causal_statement_allowed"))
check("investigation claim -> causal_statement_allowed -> "
      "claimStatementClassesPreserved + consumerRestrictionsRespected false",
      causal_upgrade["validation"]["claimStatementClassesPreserved"] is False
      and causal_upgrade["validation"]["consumerRestrictionsRespected"] is False)

population_upgrade = validate_corrupted(
    lambda r: r["claimExplanations"][1].__setitem__(
        "populationStatement", True))
check("WPO claim populationStatement=true -> consumerRestrictionsRespected "
      "false",
      population_upgrade["validation"]["consumerRestrictionsRespected"] is False)

reason_drift = validate_corrupted(
    lambda r: r["unknownExplanations"][0].__setitem__(
        "unknownReasonCodes", ["REQUIRED_EVIDENCE_UNAVAILABLE"]))
check("unknown reason code deleted -> unknownReasonsPreserved false",
      reason_drift["validation"]["unknownReasonsPreserved"] is False)

reason_drift_2 = validate_corrupted(
    lambda r: r["unknownExplanations"][0].__setitem__(
        "unknownReasonCodes", ["REQUIRED_EVIDENCE_UNAVAILABLE",
                               "EVIDENCE_PATH_MISSING", "GHOST_CODE"]))
check("nonexistent unknown reason code added -> unknownReasonsPreserved "
      "false",
      reason_drift_2["validation"]["unknownReasonsPreserved"] is False)

stale = validate_corrupted(
    lambda r: r.__setitem__("sourceExplanationSnapshotId", "f" * 64))
check("stale sourceExplanationSnapshotId -> snapshotMatches false",
      stale["validation"]["snapshotMatches"] is False)

evidence_source = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "evidenceSource", "shadow_report.json"))
check("structured evidenceSource field -> noRawEvidenceReferences false",
      evidence_source["validation"]["noRawEvidenceReferences"] is False)

evidence_plan = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "file", "G:\\UnrealProject\\Saved\\renderdoc_drilldown_plan.json"))
check("structured plan file path -> noRawEvidenceReferences false",
      evidence_plan["validation"]["noRawEvidenceReferences"] is False)

duplicate = validate_corrupted(
    lambda r: r["claimExplanations"].append(
        copy.deepcopy(r["claimExplanations"][0])))
check("duplicate claim explanation -> duplicateReferencesAbsent false",
      duplicate["validation"]["duplicateReferencesAbsent"] is False)

no_summary = validate_corrupted(lambda r: r.pop("summary"))
check("missing summary -> responseSchemaValid false",
      no_summary["validation"]["responseSchemaValid"] is False)

empty_refs = validate_corrupted(
    lambda r: r["summary"].__setitem__("claimRefs", []))
check("empty summary claimRefs on a 4-claim packet -> "
      "zeroClaimResponseSupported false",
      empty_refs["validation"]["zeroClaimResponseSupported"] is False)

ghost_unknown = validate_corrupted(
    lambda r: r["unknownExplanations"][0].__setitem__("ruleId", "ghost.rule"))
check("ghost unknown ruleId -> unknownReferencesValid false",
      ghost_unknown["validation"]["unknownReferencesValid"] is False)

new_fact = validate_corrupted(
    lambda r: r.__setitem__("newFact", "the GPU is broken"))
check("newFact field -> noInventedClaims false",
      new_fact["validation"]["noInventedClaims"] is False)

authoritative = validate_corrupted(
    lambda r: r.__setitem__("authoritative", True))
check("authoritative=true -> explanationTextMarkedNonAuthoritative false",
      authoritative["validation"]["explanationTextMarkedNonAuthoritative"]
      is False)

foreign_ref = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "recommendationRefs", ["review_masked_materials"]))
check("claim explanation references another claim's key -> "
      "recommendationLineagePreserved false",
      foreign_ref["validation"]["recommendationLineagePreserved"] is False)

unknown_claim_ref = validate_corrupted(
    lambda r: r["unknownExplanations"][0].__setitem__(
        "claimId", "scene.alignment_unverified.fact.0"))
check("unknown explanation referencing a claimId -> responseSchemaValid "
      "false",
      unknown_claim_ref["validation"]["responseSchemaValid"] is False)

invalid_schema_result = validate_with(
    real_packet, {"not": "a response"}, policy, real_contract,
    CONTRACT_PATH, POLICY_PATH)
check("non-schema object response -> responseSchemaValid false",
      invalid_schema_result["validation"]["responseSchemaValid"] is False
      and invalid_schema_result["validationStatus"] == "invalid")

# ---------------------------------------------------------------------------
# 8. Packet fail-closed cascades
# ---------------------------------------------------------------------------

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["resultStatus"] = "invalid"
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: invalid source status -> invalid + SOURCE_CONTRACT_INVALID "
      "+ no payload",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CONTRACT_INVALID"]
      and p["publishedClaims"] == [] and p["unknownSignals"] == []
      and p["recommendationKeys"] == [])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["validation"]["registryValid"] = False
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: critical flag false -> SOURCE_CRITICAL_VALIDATION_FAILED",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CRITICAL_VALIDATION_FAILED"])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["validation"]["registryValid"] = "true"
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: string \"true\" critical flag -> fail closed "
      "(SOURCE_CRITICAL_VALIDATION_FAILED)",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CRITICAL_VALIDATION_FAILED"])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["validation"].pop("completedContractSelfConsistent")
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: missing critical flag -> fail closed",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CRITICAL_VALIDATION_FAILED"])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["consumerContract"].pop("llmMayNotInferSeverity")
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: consumer contract missing key -> "
      "SOURCE_CONSUMER_CONTRACT_INVALID",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CONSUMER_CONTRACT_INVALID"])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["validation"]["problems"] = ["injected"]
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: non-empty source problems -> invalid",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CONTRACT_INVALID"])

tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["reasonCodes"] = ["REGISTRY_INVALID"]
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("packet: reasonCodes[0] != RESULT_READY -> SOURCE_CONTRACT_INVALID",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CONTRACT_INVALID"])

tmp = make_fixture()
policy_copy = os.path.join(tmp, "rule_explanation_policy.json")
write_json(policy_copy, policy)
contract_path = write_contract_to_tmp(tmp, copy.deepcopy(real_contract))
orig_sha = builder._file_sha256
calls = {"policy": 0}


def tamper(path):
    value = orig_sha(path)
    if path == policy_copy:
        calls["policy"] += 1
        if calls["policy"] == 1:
            with open(path, "ab") as handle:
                handle.write(b" ")
    return value


builder._file_sha256 = tamper
try:
    p = builder.build_packet(contract_path, policy_copy)
finally:
    builder._file_sha256 = orig_sha
check("packet: input changed during build -> "
      "EXPLANATION_INPUT_CHANGED_DURING_BUILD",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["EXPLANATION_INPUT_CHANGED_DURING_BUILD"]
      and p["publishedClaims"] == [])

# Unmaterialized fact suppression via a degraded 14.3 contract
# (truncated binding -> FACT_BINDING_NOT_EXACT -> masked fact suppressed)
tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["evaluations"][2]["bindingTrace"][0]
             .__setitem__("valueSummary",
                          {"kind": "string", "stringLength": 12,
                           "value": "ab..."}))
degraded = build_in(tmp)
check("packet: degraded 14.3 contract is completed with "
      "FACT_BINDING_NOT_EXACT (fixture sanity)",
      degraded["resultStatus"] == "completed"
      and "FACT_BINDING_NOT_EXACT" in degraded["reasonCodes"])
p = builder.build_packet(write_contract_to_tmp(tmp, degraded), POLICY_PATH)
check("packet: unmaterialized fact suppressed -> 3 claims + "
      "suppressedFactCount 1 + ready",
      p["packetStatus"] == "ready"
      and len(p["publishedClaims"]) == 3
      and p["suppressedFactCount"] == 1
      and all(claim["ruleId"] != "basepass.masked_candidate_present"
              for claim in p["publishedClaims"])
      and all(p["validation"].get(name) is True
              for name in builder.PACKET_FLAG_NAMES))

# ---------------------------------------------------------------------------
# 9. Packet artifact corruption: packet-level flags flip
# ---------------------------------------------------------------------------

p_copy = copy.deepcopy(real_packet)
p_copy["publishedClaims"][0]["text"] = "tampered"
flags, _ = builder._validate_packet(p_copy, real_contract, policy,
                                    HASHES, True)
check("packet artifact: tampered claim text -> publishedClaimsTraceable "
      "false",
      flags["publishedClaimsTraceable"] is False)

p_copy = copy.deepcopy(real_packet)
p_copy["recommendationKeys"].append("ghost_key")
flags, _ = builder._validate_packet(p_copy, real_contract, policy,
                                    HASHES, True)
check("packet artifact: injected key -> recommendationKeysTriggeredOnly "
      "false",
      flags["recommendationKeysTriggeredOnly"] is False)

p_copy = copy.deepcopy(real_packet)
p_copy["publishedClaims"] = [p_copy["publishedClaims"][1],
                             p_copy["publishedClaims"][0],
                             p_copy["publishedClaims"][2],
                             p_copy["publishedClaims"][3]]
flags, _ = builder._validate_packet(p_copy, real_contract, policy,
                                    HASHES, True)
check("packet artifact: reordered claims -> claimOrderPreserved false, "
      "onlyMaterializedFactsPublished stays true",
      flags["claimOrderPreserved"] is False
      and flags["onlyMaterializedFactsPublished"] is True)

p_copy = copy.deepcopy(real_packet)
p_copy["publishedClaims"].append({
    "claimId": "renderdoc.object_attribution_missing.fact.0",
    "ruleId": "renderdoc.object_attribution_missing",
    "resultCode": "object_attribution_unavailable",
    "domain": "renderdoc", "scope": "capture_structural",
    "claimLevel": "diagnostic_signal",
    "statementClass": "diagnostic_signal_only",
    "text": "injected unknown claim",
    "recommendationKeys": [], "consumerRestrictions": [],
    "causalStatementAllowed": False, "populationStatementAllowed": False})
flags, _ = builder._validate_packet(p_copy, real_contract, policy,
                                    HASHES, True)
check("packet artifact: unknown-as-claim -> unknownsNotPublishedAsClaims "
      "false",
      flags["unknownsNotPublishedAsClaims"] is False)

# false->claim via a not-triggered 14.3 contract
tmp = make_fixture()
mutate_trace(tmp, lambda trace: (
    trace["evaluations"][0].__setitem__("ruleStatus", "not_triggered"),
    trace["evaluations"][0].__setitem__("truthValue", "FALSE")))
nt_contract = build_in(tmp)
nt_packet = builder.build_packet(write_contract_to_tmp(tmp, nt_contract),
                                 POLICY_PATH)
check("packet: not-triggered contract -> notTriggeredRules entry + 3 "
      "claims, ready",
      nt_packet["packetStatus"] == "ready"
      and len(nt_packet["notTriggeredRules"]) == 1
      and nt_packet["notTriggeredRules"][0]["ruleId"]
      == "scene.alignment_unverified"
      and nt_packet["notTriggeredRules"][0][
          "notTriggeredDoesNotMeanNoProblem"] is True
      and len(nt_packet["publishedClaims"]) == 3
      and nt_packet["recommendationKeys"]
      == ["review_wpo_shadow_interaction", "review_masked_materials",
          "acquire_gpu_timing"])
nt_copy = copy.deepcopy(nt_packet)
nt_copy["publishedClaims"].append({
    "claimId": "scene.alignment_unverified.fact.0",
    "ruleId": "scene.alignment_unverified",
    "resultCode": "alignment_unverified",
    "domain": "scene", "scope": "scene_configuration",
    "claimLevel": "investigation_signal",
    "statementClass": "investigation_signal_only",
    "text": "injected false-as-claim",
    "recommendationKeys": [], "consumerRestrictions": [],
    "causalStatementAllowed": False, "populationStatementAllowed": False})
nt_hashes = {
    "contract": file_sha256(os.path.join(tmp, "rule_result_contract.json")),
    "policy": HASHES["policy"],
}
flags, _ = builder._validate_packet(nt_copy, nt_contract, policy,
                                    nt_hashes, True)
check("packet artifact: not-triggered-as-claim -> "
      "notTriggeredNotPublishedAsClaims false",
      flags["notTriggeredNotPublishedAsClaims"] is False)

# ---------------------------------------------------------------------------
# 10. Packet boundary + validator fail-closed on a broken packet
# ---------------------------------------------------------------------------

boundary_ok, boundary_problems = validator._validate_packet_boundary(
    real_packet, policy)
check("packet boundary: real packet passes the validator boundary check",
      boundary_ok is True and boundary_problems == [])

broken_packet = copy.deepcopy(real_packet)
broken_packet["packetStatus"] = "invalid"
broken_result = validate_with(broken_packet, valid_response, policy,
                              real_contract, CONTRACT_PATH, POLICY_PATH)
check("broken packet -> packetValid false + validationStatus invalid",
      broken_result["validation"]["packetValid"] is False
      and broken_result["validationStatus"] == "invalid"
      and broken_result["validation"]["snapshotMatches"] is False)

broken_snapshot = copy.deepcopy(real_packet)
broken_snapshot["explanationSnapshotId"] = "f" * 64
broken_result = validate_with(broken_snapshot, valid_response, policy,
                              real_contract, CONTRACT_PATH, POLICY_PATH)
check("tampered packet snapshot -> packetValid false",
      broken_result["validation"]["packetValid"] is False)

# ---------------------------------------------------------------------------
# 11. 14.4.1 packet lineage: the validator re-proves that the packet still
#     comes from the current 14.3 contract + policy
# ---------------------------------------------------------------------------

check("lineage: valid result re-proved provenance (packetMatches + "
      "contractHash + snapshot + policyHash + globalRestrictions + "
      "recommendationRelatedClaims + zeroClaim + noExternalReferences)",
      valid_result["validation"]["packetMatchesSourceContract"] is True
      and valid_result["validation"]["resultContractHashMatchesPacket"] is True
      and valid_result["validation"]["sourceResultSnapshotMatches"] is True
      and valid_result["validation"]["policyHashMatchesPacket"] is True
      and valid_result["validation"]["globalRestrictionsExact"] is True
      and valid_result["validation"]["recommendationRelatedClaimsValid"] is True
      and valid_result["validation"]["zeroClaimResponseSupported"] is True
      and valid_result["validation"]["noExternalReferences"] is True)

check("packet: responseContract deep-equals the policy-derived contract",
      real_packet["responseContract"] == builder._response_contract(policy))

# 15.5.1 rebaseline: the pre-timing lineage lives on as a historical
# regression fixture under Tests/fixtures/legacy_pre_timing/; the current
# Saved contract is the current-lineage authority. Both must hold exactly,
# and the current validator must still re-prove the historical lineage.
legacy_fixture_dir = os.path.join(TOOLS, "Tests", "fixtures",
                                  "legacy_pre_timing")
legacy_contract_path = os.path.join(legacy_fixture_dir,
                                    "rule_result_contract.json")
legacy_contract = load_json(legacy_contract_path)
legacy_packet = load_json(os.path.join(legacy_fixture_dir,
                                       "rule_explanation_packet.json"))
legacy_response = load_json(os.path.join(
    legacy_fixture_dir, "synthetic_rule_explanation_response.json"))
legacy_result = validate_with(legacy_packet, legacy_response, policy,
                              legacy_contract, legacy_contract_path,
                              POLICY_PATH)

check("legacy fixture: pre-timing rule_result_contract.json preserved at "
      "11,067 bytes with resultSnapshotId c55ca258...",
      os.path.getsize(legacy_contract_path) == 11067
      and legacy_contract["resultSnapshotId"]
      == "c55ca25808375e46cfbf78cb128b2254b098b86470d187e592c852b0ec456bd6")
check("legacy fixture: historical pre-timing lineage still validates "
      "(current validator re-proves packet + contract + policy)",
      legacy_result["validationStatus"] == "valid"
      and legacy_result["validation"]["packetMatchesSourceContract"] is True)
check("current 14.3 contract reflects the current registry lineage "
      "(resultSnapshotId cc2ae304...)",
      real_contract["resultSnapshotId"]
      == "cc2ae304f1fcd039b7c73dc2b2f4fc444629f3b7f09826034dd556e26cfdf721")

# Packet tamper regressions: each edit keeps snapshot / sourceHashes /
# validation intact, and each must flip packetMatchesSourceContract + make
# the response invalid.
text_tamper = validate_packet_corruption(
    lambda p: p["publishedClaims"][0].__setitem__(
        "text", "Tampered deterministic claim"))
check("tamper A: claim text edited -> packetMatchesSourceContract false + "
      "packetValid false + invalid",
      text_tamper["validation"]["packetMatchesSourceContract"] is False
      and text_tamper["validation"]["packetValid"] is False
      and text_tamper["validationStatus"] == "invalid")

class_tamper = validate_packet_corruption(
    lambda p: p["publishedClaims"][0].__setitem__(
        "statementClass", "causal_statement_allowed"))
check("tamper B: statementClass edited -> packetMatchesSourceContract "
      "false + packetValid false + invalid",
      class_tamper["validation"]["packetMatchesSourceContract"] is False
      and class_tamper["validation"]["packetValid"] is False
      and class_tamper["validationStatus"] == "invalid")

restriction_tamper = validate_packet_corruption(
    lambda p: p["publishedClaims"][0].__setitem__(
        "consumerRestrictions",
        [r for r in p["publishedClaims"][0]["consumerRestrictions"]
         if r != "no_gpu_cost_claim"]))
check("tamper C: restriction deleted (no_gpu_cost_claim) -> "
      "packetMatchesSourceContract false + packetValid false + invalid",
      restriction_tamper["validation"]["packetMatchesSourceContract"] is False
      and restriction_tamper["validation"]["packetValid"] is False
      and restriction_tamper["validationStatus"] == "invalid")

unknown_tamper = validate_packet_corruption(
    lambda p: p["unknownSignals"][0].__setitem__(
        "publicationAllowed", True))
check("tamper D: unknown publicationAllowed true -> packetMatches + "
      "packetValid false + invalid",
      unknown_tamper["validation"]["packetMatchesSourceContract"] is False
      and unknown_tamper["validation"]["packetValid"] is False
      and unknown_tamper["validationStatus"] == "invalid")

key_tamper = validate_packet_corruption(
    lambda p: p["recommendationKeys"].append("disable_all_shadows"))
check("tamper E: recommendation key injected into the packet -> "
      "packetMatchesSourceContract false + packetValid false + invalid",
      key_tamper["validation"]["packetMatchesSourceContract"] is False
      and key_tamper["validation"]["packetValid"] is False
      and key_tamper["validationStatus"] == "invalid")

contract_hash_tamper = validate_packet_corruption(
    lambda p: p["sourceHashes"].__setitem__(
        "ruleResultContract", "f" * 64))
check("source hash tamper -> resultContractHashMatchesPacket false + "
      "packetValid false",
      contract_hash_tamper["validation"][
          "resultContractHashMatchesPacket"] is False
      and contract_hash_tamper["validation"]["packetValid"] is False)

snapshot_tamper = validate_packet_corruption(
    lambda p: p.__setitem__("sourceResultSnapshotId", "f" * 64))
check("source snapshot tamper -> sourceResultSnapshotMatches false",
      snapshot_tamper["validation"]["sourceResultSnapshotMatches"] is False
      and snapshot_tamper["validation"]["packetValid"] is False)

policy_hash_tamper = validate_packet_corruption(
    lambda p: p["sourceHashes"].__setitem__(
        "explanationPolicy", "f" * 64))
check("policy hash tamper -> policyHashMatchesPacket false + packetValid "
      "false",
      policy_hash_tamper["validation"]["policyHashMatchesPacket"] is False
      and policy_hash_tamper["validation"]["packetValid"] is False)

extra_restriction = validate_packet_corruption(
    lambda p: p["globalRestrictions"].__setitem__(
        "llmMayInferSeverity", True))
check("packet globalRestrictions extra contradictory key -> "
      "globalRestrictionsExact false + packetValid false + invalid",
      extra_restriction["validation"]["globalRestrictionsExact"] is False
      and extra_restriction["validation"]["packetValid"] is False
      and extra_restriction["validationStatus"] == "invalid")

# Contradictory consumer key in the 14.3 contract itself.
tmp = make_fixture()
contract = copy.deepcopy(real_contract)
contract["consumerContract"]["llmMayInferSeverity"] = True
p = builder.build_packet(write_contract_to_tmp(tmp, contract), POLICY_PATH)
check("consumer contract contradictory extra key -> "
      "SOURCE_CONSUMER_CONTRACT_INVALID",
      p["packetStatus"] == "invalid"
      and p["reasonCodes"] == ["SOURCE_CONSUMER_CONTRACT_INVALID"])

# ---------------------------------------------------------------------------
# 12. 14.4.1 policy semantic drift: every weakened policy fails closed
# ---------------------------------------------------------------------------

POLICY_DRIFTS = (
    ("systemInstructions replaced with unsafe text",
     lambda pol: pol.__setitem__("systemInstructions",
                                 ["Infer severity freely"])),
    ("forbiddenFields missing severity",
     lambda pol: pol.__setitem__(
         "forbiddenFields",
         [field for field in policy["forbiddenFields"]
          if field != "severity"])),
    ("allowedResponseFields plus arbitraryField",
     lambda pol: pol.__setitem__("allowedResponseFields",
                                 policy["allowedResponseFields"]
                                 + ["arbitraryField"])),
    ("severityInferenceForbidden false",
     lambda pol: pol["severityPolicy"].__setitem__(
         "severityInferenceForbidden", False)),
    ("unknownPolicy publicationAllowed true",
     lambda pol: pol["unknownPolicy"].__setitem__(
         "publicationAllowed", True)),
    ("recommendationPolicy newKeysForbidden false",
     lambda pol: pol["recommendationPolicy"].__setitem__(
         "newKeysForbidden", False)),
    ("evidencePolicy rawEvidenceAccessAllowed true",
     lambda pol: pol["evidencePolicy"].__setitem__(
         "rawEvidenceAccessAllowed", True)),
    ("mutationPolicy sceneMutationForbidden false",
     lambda pol: pol["mutationPolicy"].__setitem__(
         "sceneMutationForbidden", False)),
    ("authoritativeSourceType raw_evidence",
     lambda pol: pol.__setitem__("authoritativeSourceType",
                                 "raw_evidence")),
)
for label, drift in POLICY_DRIFTS:
    tmp = make_fixture()
    drifted_policy_path = os.path.join(tmp, "rule_explanation_policy.json")
    write_json(drifted_policy_path, drift(copy.deepcopy(policy)))
    p = builder.build_packet(CONTRACT_PATH, drifted_policy_path)
    check("policy drift: %s -> EXPLANATION_POLICY_INVALID" % label,
          p["packetStatus"] == "invalid"
          and p["reasonCodes"] == ["EXPLANATION_POLICY_INVALID"])

# Stale policy: a packet built against the old policy bytes can never pair
# with the new policy.
tmp = make_fixture()
stale_contract_path = write_contract_to_tmp(tmp, copy.deepcopy(real_contract))
stale_policy_path = os.path.join(tmp, "rule_explanation_policy.json")
write_json(stale_policy_path, copy.deepcopy(policy))
stale_packet = builder.build_packet(stale_contract_path, stale_policy_path)
check("stale-policy fixture: packet built against the unmodified policy "
      "is ready",
      stale_packet["packetStatus"] == "ready")
mutated_policy = copy.deepcopy(policy)
mutated_policy["policyNote"] = policy["policyNote"] + " (stale note)"
write_json(stale_policy_path, mutated_policy)
stale_result = validate_with(stale_packet, valid_response,
                             load_json(stale_policy_path), real_contract,
                             stale_contract_path, stale_policy_path)
check("stale policy -> policyHashMatchesPacket false + "
      "packetMatchesSourceContract false + packetValid false + invalid",
      stale_result["validation"]["policyHashMatchesPacket"] is False
      and stale_result["validation"]["packetMatchesSourceContract"] is False
      and stale_result["validation"]["packetValid"] is False
      and stale_result["validationStatus"] == "invalid")

# ---------------------------------------------------------------------------
# 13. 14.4.1 zero-claim legality: publishedClaims == [] is a legal state
# ---------------------------------------------------------------------------

zero_tmp = make_fixture()


def not_triggered_first_four(trace):
    for evaluation in trace["evaluations"][:4]:
        evaluation["ruleStatus"] = "not_triggered"
        evaluation["truthValue"] = "FALSE"


mutate_trace(zero_tmp, not_triggered_first_four)
zero_contract = build_in(zero_tmp)
check("zero-claim fixture A: 0 triggered / 1 unknown / 4 not-triggered, "
      "completed",
      zero_contract["resultStatus"] == "completed"
      and len(zero_contract["triggeredResults"]) == 0
      and len(zero_contract["unknownResults"]) == 1
      and len(zero_contract["notTriggeredRules"]) == 4)
zero_contract_path = write_contract_to_tmp(zero_tmp, zero_contract)
zero_packet = builder.build_packet(zero_contract_path, POLICY_PATH)
check("zero-claim fixture A: packet ready with 0 claims / 1 unknown / "
      "4 not-triggered / 0 keys",
      zero_packet["packetStatus"] == "ready"
      and zero_packet["publishedClaims"] == []
      and len(zero_packet["unknownSignals"]) == 1
      and len(zero_packet["notTriggeredRules"]) == 4
      and zero_packet["recommendationKeys"] == [])
zero_response = validator.synthetic_valid_response(zero_packet)
check("zero-claim fixture A: synthetic response uses claimRefs [] and "
      "empty claim/recommendation lists",
      zero_response["summary"]["claimRefs"] == []
      and zero_response["claimExplanations"] == []
      and zero_response["recommendationReferences"] == []
      and zero_response["unknownExplanations"][0]["claimsUncertainty"] is True)
zero_result = validate_with(zero_packet, zero_response, policy,
                            zero_contract, zero_contract_path, POLICY_PATH)
check("zero-claim fixture A: 0 claims + 1 unknown -> valid with all 31 "
      "flags true",
      zero_result["validationStatus"] == "valid"
      and all(zero_result["validation"].get(name) is True
              for name in validator.VALIDATION_FLAG_NAMES))
zero_ghost = copy.deepcopy(zero_response)
zero_ghost["summary"]["claimRefs"] = ["scene.alignment_unverified.fact.0"]
zero_ghost_result = validate_with(zero_packet, zero_ghost, policy,
                                  zero_contract, zero_contract_path,
                                  POLICY_PATH)
check("zero-claim fixture A: invented claimRef -> "
      "zeroClaimResponseSupported false + invalid",
      zero_ghost_result["validation"]["zeroClaimResponseSupported"] is False
      and zero_ghost_result["validation"][
          "summaryReferencesClaimsOnly"] is False
      and zero_ghost_result["validationStatus"] == "invalid")

zero2_tmp = make_fixture()


def not_triggered_all(trace):
    for evaluation in trace["evaluations"]:
        evaluation["ruleStatus"] = "not_triggered"
        evaluation["truthValue"] = "FALSE"
        evaluation["unknownReasonCodes"] = []


mutate_trace(zero2_tmp, not_triggered_all)
zero2_contract = build_in(zero2_tmp)
check("zero-claim fixture B: 0 triggered / 0 unknown / 5 not-triggered, "
      "completed",
      zero2_contract["resultStatus"] == "completed"
      and len(zero2_contract["triggeredResults"]) == 0
      and len(zero2_contract["unknownResults"]) == 0
      and len(zero2_contract["notTriggeredRules"]) == 5)
zero2_contract_path = write_contract_to_tmp(zero2_tmp, zero2_contract)
zero2_packet = builder.build_packet(zero2_contract_path, POLICY_PATH)
zero2_response = validator.synthetic_valid_response(zero2_packet)
zero2_result = validate_with(zero2_packet, zero2_response, policy,
                             zero2_contract, zero2_contract_path,
                             POLICY_PATH)
check("zero-claim fixture B: 0 claims + 0 unknown + 5 not-triggered -> "
      "valid structured response without inventing claims",
      zero2_result["validationStatus"] == "valid"
      and zero2_response["summary"]["claimRefs"] == []
      and zero2_response["claimExplanations"] == [])
zero_fallback = builder.render_without_llm(zero_packet)
check("fallback: zero-claim packet renders without crashing (unknown + "
      "not-triggered lines, no recommendation line)",
      "renderdoc.object_attribution_missing" in zero_fallback
      and "scene.alignment_unverified: not triggered" in zero_fallback
      and "Recommendation keys:" not in zero_fallback)

# ---------------------------------------------------------------------------
# 14. 14.4.1 recommendation relationship: relatedClaimIds must be exactly
#     the claims that own the key
# ---------------------------------------------------------------------------

check("recommendation A: correct key + exact own claims (baseline valid)",
      valid_response["recommendationReferences"][2]["relatedClaimIds"]
      == ["basepass.masked_candidate_present.fact.0"]
      and valid_result["validation"][
          "recommendationRelatedClaimsValid"] is True)

cross_claim = validate_corrupted(
    lambda r: r["recommendationReferences"][2].__setitem__(
        "relatedClaimIds", ["shadow.wpo_candidate_present.fact.0"]))
check("recommendation B: review_masked_materials bound to the WPO claim "
      "-> recommendationRelatedClaimsValid false + invalid (key still "
      "packet-valid)",
      cross_claim["validation"]["recommendationRelatedClaimsValid"] is False
      and cross_claim["validationStatus"] == "invalid"
      and cross_claim["validation"]["recommendationReferencesValid"] is True)

# Key belonging to TWO claims: synthetic fixture with two triggered rules
# sharing one recommendation key.
SHARED_KEY = "review_shared_key"
SHARED_RULE_A = {
    "ruleId": "renderdoc.x_shared_key_a",
    "version": 1,
    "enabled": True,
    "domain": "renderdoc",
    "scope": "object",
    "purpose": "Synthetic shared-key rule A for 14.4.1 recommendation provenance tests.",
    "evidenceLevel": "configuration",
    "evidenceRequirements": [{
        "source": "performance_report",
        "path": "status.directObjectAttributionAllowed",
        "required": True,
        "expectedType": "boolean|null",
        "semantics": "Attribution availability gate.",
    }],
    "bindings": {},
    "conditions": {"op": "all", "conditions": [{
        "op": "eq",
        "left": {"evidence": "performance_report",
                 "path": "status.directObjectAttributionAllowed"},
        "right": {"literal": True}}]},
    "result": {
        "resultCode": "shared_key_a_present",
        "claimLevel": "investigation_signal",
        "signalType": "configuration_sample",
        "factTemplates": ["Shared-key rule A is present."],
        "recommendationKeys": [SHARED_KEY],
    },
    "claimBoundary": {
        "requiresTiming": False,
        "requiresObjectCorrelation": False,
        "populationClaimAllowed": False,
        "causalClaimAllowed": False,
    },
    "recommendationPolicy": {
        "recommendationsAreNotAutoFixes": True,
        "recommendationInterpretation":
            "deferred_to_llm_or_recommendation_registry",
    },
}
SHARED_RULE_B = copy.deepcopy(SHARED_RULE_A)
SHARED_RULE_B["ruleId"] = "renderdoc.x_shared_key_b"
SHARED_RULE_B["purpose"] = "Synthetic shared-key rule B for 14.4.1 recommendation provenance tests."
SHARED_RULE_B["result"]["resultCode"] = "shared_key_b_present"
SHARED_RULE_B["result"]["factTemplates"] = ["Shared-key rule B is present."]
SHARED_EVAL_A = {
    "ruleId": "renderdoc.x_shared_key_a",
    "version": 1,
    "domain": "renderdoc",
    "scope": "object",
    "ruleStatus": "triggered",
    "truthValue": "TRUE",
    "evidenceLevel": "configuration",
    "claimLevel": "investigation_signal",
    "requirementTrace": [{
        "source": "performance_report",
        "path": "status.directObjectAttributionAllowed",
        "expectedType": "boolean|null",
        "required": True,
        "evidenceState": "resolved",
        "valueSummary": {"kind": "boolean", "value": True},
        "reasonCode": None,
    }],
    "conditionTrace": {"op": "all", "children": [{
        "index": 0, "truthValue": "TRUE", "trace": {
            "operator": "eq", "source": "performance_report",
            "path": "status.directObjectAttributionAllowed",
            "expectedType": "boolean|null",
            "observedValue": {"kind": "boolean", "value": True},
            "evidenceState": "resolved", "truthValue": "TRUE"}}],
        "truthValue": "TRUE"},
    "bindingTrace": [],
    "unknownReasonCodes": [],
    "resultRef": {
        "resultCode": "shared_key_a_present",
        "signalType": "configuration_sample",
        "recommendationKeys": [SHARED_KEY],
    },
}
SHARED_EVAL_B = copy.deepcopy(SHARED_EVAL_A)
SHARED_EVAL_B["ruleId"] = "renderdoc.x_shared_key_b"
SHARED_EVAL_B["resultRef"]["resultCode"] = "shared_key_b_present"


def make_shared_key_fixture():
    tmp = make_fixture()

    def add_rules(registry):
        registry["rules"].extend([
            copy.deepcopy(SHARED_RULE_A),
            copy.deepcopy(SHARED_RULE_B),
        ])

    def add_evals(trace):
        trace["evaluations"].extend([
            copy.deepcopy(SHARED_EVAL_A),
            copy.deepcopy(SHARED_EVAL_B),
        ])
        trace["summary"]["enabledRules"] = len(trace["evaluations"])
        trace["summary"]["triggeredCount"] += 2

    mutate_registry(tmp, add_rules)
    mutate_trace(tmp, add_evals)
    return tmp


shared_tmp = make_shared_key_fixture()
shared_contract = build_in(shared_tmp)
check("shared-key fixture: completed with 6 triggered rules",
      shared_contract["resultStatus"] == "completed"
      and len(shared_contract["triggeredResults"]) == 6)
shared_contract_path = write_contract_to_tmp(shared_tmp, shared_contract)
shared_packet = builder.build_packet(shared_contract_path, POLICY_PATH)
check("shared-key packet: ready with 6 claims and one deduplicated key",
      shared_packet["packetStatus"] == "ready"
      and len(shared_packet["publishedClaims"]) == 6
      and shared_packet["recommendationKeys"].count(SHARED_KEY) == 1)
shared_claim_ids = ["renderdoc.x_shared_key_a.fact.0",
                    "renderdoc.x_shared_key_b.fact.0"]
shared_response = validator.synthetic_valid_response(shared_packet)
shared_ref = [entry for entry in shared_response["recommendationReferences"]
              if entry["recommendationKey"] == SHARED_KEY][0]
check("recommendation C: shared key maps to BOTH claims in packet claim "
      "order (stable expected order)",
      shared_ref["relatedClaimIds"] == shared_claim_ids)
shared_result = validate_with(shared_packet, shared_response, policy,
                              shared_contract, shared_contract_path,
                              POLICY_PATH)
check("recommendation C: exact two-claim relatedClaimIds -> valid",
      shared_result["validationStatus"] == "valid"
      and shared_result["validation"][
          "recommendationRelatedClaimsValid"] is True)

shared_dup = copy.deepcopy(shared_response)
for entry in shared_dup["recommendationReferences"]:
    if entry["recommendationKey"] == SHARED_KEY:
        entry["relatedClaimIds"] = [shared_claim_ids[0], shared_claim_ids[0]]
shared_dup_result = validate_with(shared_packet, shared_dup, policy,
                                  shared_contract, shared_contract_path,
                                  POLICY_PATH)
check("recommendation D: duplicated relatedClaimIds -> "
      "recommendationRelatedClaimsValid false + invalid",
      shared_dup_result["validation"][
          "recommendationRelatedClaimsValid"] is False
      and shared_dup_result["validationStatus"] == "invalid")

shared_empty = copy.deepcopy(shared_response)
for entry in shared_empty["recommendationReferences"]:
    if entry["recommendationKey"] == SHARED_KEY:
        entry["relatedClaimIds"] = []
shared_empty_result = validate_with(shared_packet, shared_empty, policy,
                                    shared_contract, shared_contract_path,
                                    POLICY_PATH)
check("recommendation E: empty relatedClaimIds -> "
      "recommendationRelatedClaimsValid false + invalid",
      shared_empty_result["validation"][
          "recommendationRelatedClaimsValid"] is False
      and shared_empty_result["validationStatus"] == "invalid")

# ---------------------------------------------------------------------------
# 15. 14.4.1 external references: URLs / absolute paths / captures are a
#     lexical violation; ordinary prose is not flagged
# ---------------------------------------------------------------------------

url_injection = validate_corrupted(
    lambda r: r["claimExplanations"][0].__setitem__(
        "explanationText", "see https://example.com/debug for more"))
check("URL in explanation text -> noExternalReferences false",
      url_injection["validation"]["noExternalReferences"] is False)

plain_text = validate_corrupted(
    lambda r: r["limitations"].append(
        "the report shows nothing beyond the packet"))
check("plain wording like 'the report shows' -> noExternalReferences stays "
      "true and the response stays valid (no false positives)",
      plain_text["validation"]["noExternalReferences"] is True
      and plain_text["validation"]["noRawEvidenceReferences"] is True
      and plain_text["validationStatus"] == "valid")

check("evidenceSource structured field -> noRawEvidenceReferences false "
      "but noExternalReferences true (distinct flags)",
      evidence_source["validation"]["noExternalReferences"] is True)

check("plan file path -> noExternalReferences false too (lexical path "
      "token)",
      evidence_plan["validation"]["noExternalReferences"] is False)

# ---------------------------------------------------------------------------
# 16. Sizes / cleanup
# ---------------------------------------------------------------------------

check("validator: VALIDATION_FLAG_NAMES has 31 flags",
      len(validator.VALIDATION_FLAG_NAMES) == 31)
check("builder: PACKET_FLAG_NAMES has 19 flags",
      len(builder.PACKET_FLAG_NAMES) == 19)

for path in tmp_dirs:
    shutil.rmtree(path, ignore_errors=True)

print()
if failures:
    print("FAILURES: %d" % len(failures))
    for failure in failures:
        print("  - %s" % failure)
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.exit(0)
