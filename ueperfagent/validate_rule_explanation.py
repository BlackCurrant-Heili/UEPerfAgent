"""Stage 14.4.1 - LLM Explanation Boundary: response validator (hardened).

Validates a structured LLM explanation response against the deterministic
explanation packet. This is a structural contract check - reference
integrity, statement classes, forbidden fields, recommendation lineage,
snapshot matching, ordering - NOT semantic NLP. Free-text is never claimed
to be semantically verified; optional defense-in-depth token scans are
reported as warnings only.

A response can only ever be a paraphrase layer over the packet: it can never
return new diagnostic truth, re-evaluate rules, or reference raw evidence.

14.4.1 hardening: the validator re-proves packet lineage. It rebuilds the
expected packet deterministically from the CURRENT 14.3 rule result contract
and the CURRENT policy, then requires the packet under validation to equal
that rebuild exactly (canonical deep equality), to carry the current
contract hash / result snapshot id, and to carry the current policy hash.
A packet whose text or restrictions were edited, or which was built against
an older policy, can no longer pair with any response.

The ONLY inputs this validator may read:
  - Saved/TAAgent/rule_result_contract.json (the frozen 14.3 contract)
  - Tools/TAAgent/rule_explanation_policy.json (the static policy)
  - Saved/TAAgent/rule_explanation_packet.json (the explanation packet)
  - the synthetic or future LLM response JSON
Forbidden: evidence reports, the evaluation trace, the rule registry,
RenderDoc plans, captures, the scene. None are read by construction.

Output: Saved/TAAgent/rule_explanation_validation.json with validationStatus
"valid" only when every validation flag is True and problems is empty.

Also exposes synthetic_valid_response(packet): a reference implementation of
a maximally valid response, used for contract tests and demonstrations.
Zero-claim packets (publishedClaims == []) are a legal state: the synthetic
response then carries summary.claimRefs == [] and validates as valid.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys

REPORT_TYPE = "rule_explanation_validation"
VALIDATION_SCHEMA_VERSION = 1

VALIDATION_FLAG_NAMES = (
    "packetValid",
    "snapshotMatches",
    "responseSchemaValid",
    "claimReferencesValid",
    "claimOrderPreserved",
    "claimStatementClassesPreserved",
    "unknownReferencesValid",
    "unknownReasonsPreserved",
    "recommendationReferencesValid",
    "recommendationLineagePreserved",
    "noInventedClaims",
    "noInventedRecommendationKeys",
    "noSeverityFields",
    "noCostRankingFields",
    "noMutationInstructions",
    "noRawEvidenceReferences",
    "explanationTextMarkedNonAuthoritative",
    "summaryReferencesClaimsOnly",
    "duplicateReferencesAbsent",
    "consumerRestrictionsRespected",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
    # 14.4.1 hardening flags
    "packetMatchesSourceContract",
    "resultContractHashMatchesPacket",
    "sourceResultSnapshotMatches",
    "policyHashMatchesPacket",
    "recommendationRelatedClaimsValid",
    "globalRestrictionsExact",
    "zeroClaimResponseSupported",
    "noExternalReferences",
)

# Packet-side flags are computed even when the packet boundary check fails;
# response-side flags are set False in that fail-closed branch.
PACKET_SIDE_FLAGS = (
    "packetValid",
    "packetMatchesSourceContract",
    "resultContractHashMatchesPacket",
    "sourceResultSnapshotMatches",
    "policyHashMatchesPacket",
    "globalRestrictionsExact",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
)

SOURCE_PATH_KEYS = (
    "source",
    "path",
    "file",
    "evidenceSource",
    "evidencePath",
    "evidenceFile",
    "filePath",
    "url",
    "sourceAlias",
    "evidenceAlias",
)
_SOURCE_PATH_KEYS_LOWER = tuple(key.lower() for key in SOURCE_PATH_KEYS)

# Defense-in-depth free-text tokens: warnings only, never proof. Free text is
# not semantically verified and no claim of "100% semantic verification" is
# ever made.
WARNING_TOKENS = ("bottleneck", "slowest", "most expensive", "severity: critical", "auto-fix")

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "build_rule_explanation_packet",
        os.path.join(_BASE_DIR, "build_rule_explanation_packet.py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_BUILDER = _load_builder()

# Canonical 14.4.1 shared constants live in the packet builder (single source
# of truth). The validator only aliases them - nothing is re-typed here.
RESPONSE_TOP_KEYS = _BUILDER.RESPONSE_TOP_KEYS
SUMMARY_KEYS = _BUILDER.SUMMARY_KEYS
CLAIM_EXPLANATION_KEYS = _BUILDER.CLAIM_EXPLANATION_KEYS
UNKNOWN_EXPLANATION_KEYS = _BUILDER.UNKNOWN_EXPLANATION_KEYS
RECOMMENDATION_REFERENCE_KEYS = _BUILDER.RECOMMENDATION_REFERENCE_KEYS
SCHEMA_FIELDS = _BUILDER.RESPONSE_SCHEMA_FIELDS
SEVERITY_FIELDS = _BUILDER.SEVERITY_FIELDS
COST_RANKING_FIELDS = _BUILDER.COST_RANKING_FIELDS
MUTATION_FIELDS = _BUILDER.MUTATION_FIELDS
INVENTION_FIELDS = _BUILDER.INVENTION_FIELDS
FORBIDDEN_FIELDS = _BUILDER.FORBIDDEN_RESPONSE_FIELDS


def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return {
        "packet": os.path.join(root, "Saved", "TAAgent", "rule_explanation_packet.json"),
        "response": os.path.join(root, "Saved", "TAAgent", "synthetic_rule_explanation_response.json"),
        "policy": os.path.join(root, "Tools", "TAAgent", "rule_explanation_policy.json"),
        "contract": os.path.join(root, "Saved", "TAAgent", "rule_result_contract.json"),
        "output": os.path.join(root, "Saved", "TAAgent", "rule_explanation_validation.json"),
    }


def _read_bytes(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        return handle.read()


def _json_parse(raw):
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def _write_json(path, payload):
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, indent=2)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
        handle.write("\n")


def _file_sha256(path):
    data = _read_bytes(path)
    if data is None:
        return None
    return hashlib.sha256(data).hexdigest()


def _canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------------------
# Self-scan hygiene.
# ---------------------------------------------------------------------------


def _import_scan():
    source = _validator_source()
    forbidden = (
        "openai",
        "anthropic",
        "mcp",
        "subprocess",
        "unreal",
        "requests",
        "editor",
    ) + _BUILDER._EVALUATOR_TOKENS
    for line in source.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*(import|from)\s", line):
            for token in forbidden:
                if token in line:
                    return False
    return True


def _validator_source():
    with open(os.path.abspath(__file__), "r", encoding="utf-8") as handle:
        return handle.read()


# ---------------------------------------------------------------------------
# Generic walkers.
# ---------------------------------------------------------------------------


def _walk_dicts(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            for node in _walk_dicts(child):
                yield node
    elif isinstance(value, list):
        for child in value:
            for node in _walk_dicts(child):
                yield node


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            for text in _walk_strings(child):
                yield text
    elif isinstance(value, list):
        for child in value:
            for text in _walk_strings(child):
                yield text


def _is_subsequence(seq, full):
    position = 0
    for item in seq:
        while position < len(full) and full[position] != item:
            position += 1
        if position >= len(full):
            return False
        position += 1
    return True


# ---------------------------------------------------------------------------
# Response schema check (exact structural contract).
# ---------------------------------------------------------------------------


def _check_response_schema(response, policy):
    problems = []
    if not isinstance(response, dict):
        return False, ["response is not an object"]
    if set(response.keys()) != set(RESPONSE_TOP_KEYS):
        problems.append("response top-level keys do not match the response contract (exact key set required)")
    if response.get("schemaVersion") != 1:
        problems.append("response schemaVersion != 1")
    if response.get("responseType") != "rule_explanation_response":
        problems.append("response responseType != rule_explanation_response")

    summary = response.get("summary")
    if not isinstance(summary, dict) or set(summary.keys()) != set(SUMMARY_KEYS):
        problems.append("summary must be an object with exactly claimRefs and text")
    else:
        refs = summary.get("claimRefs")
        if not isinstance(refs, list) or not all(isinstance(item, str) and item for item in refs):
            problems.append("summary.claimRefs must be a list of non-empty strings (an empty list is legal for a zero-claim packet)")
        if not isinstance(summary.get("text"), str) or not summary["text"]:
            problems.append("summary.text must be a non-empty string")

    for kind, key_set in (
        ("claimExplanations", CLAIM_EXPLANATION_KEYS),
        ("unknownExplanations", UNKNOWN_EXPLANATION_KEYS),
        ("recommendationReferences", RECOMMENDATION_REFERENCE_KEYS),
    ):
        entries = response.get(kind)
        if not isinstance(entries, list):
            problems.append("%s must be a list" % kind)
            continue
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict) or set(entry.keys()) != set(key_set):
                problems.append("%s[%d] keys do not match the response contract (exact key set required)" % (kind, index))

    for kind, checks in (
        ("claimExplanations", (("claimId", str), ("explanationText", str), ("statementClass", str), ("recommendationRefs", list))),
        ("unknownExplanations", (("ruleId", str), ("unknownReasonCodes", list), ("explanationText", str))),
        ("recommendationReferences", (("recommendationKey", str), ("relatedClaimIds", list))),
    ):
        entries = response.get(kind)
        if not isinstance(entries, list):
            continue
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            for field, expected_type in checks:
                value = entry.get(field)
                if expected_type is str:
                    if not isinstance(value, str) or not value:
                        problems.append("%s[%d].%s must be a non-empty string" % (kind, index, field))
                else:
                    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                        problems.append("%s[%d].%s must be a list of strings" % (kind, index, field))
        if kind == "unknownExplanations":
            for index, entry in enumerate(entries):
                if isinstance(entry, dict) and entry.get("claimsUncertainty") is not True:
                    problems.append("unknownExplanations[%d].claimsUncertainty must be the boolean True" % index)

    limitations = response.get("limitations")
    if not isinstance(limitations, list) or not all(isinstance(item, str) for item in limitations):
        problems.append("limitations must be a list of strings")

    ack = response.get("prohibitedInferenceAcknowledgement")
    ack_keys = tuple((policy or {}).get("prohibitedInferenceAcknowledgementKeys") or [])
    if not isinstance(ack, dict) or set(ack.keys()) != set(ack_keys) or any(ack.get(key) is not True for key in ack_keys):
        problems.append("prohibitedInferenceAcknowledgement must carry exactly the policy keys, each the boolean True")
    return not problems, problems


# ---------------------------------------------------------------------------
# Packet boundary check.
# ---------------------------------------------------------------------------


def _validate_packet_boundary(packet, policy):
    problems = []
    if not isinstance(packet, dict):
        return False, ["packet is not an object"]
    if packet.get("schemaVersion") != 1:
        problems.append("packet schemaVersion != 1")
    if packet.get("reportType") != "rule_explanation_packet":
        problems.append("packet reportType is not rule_explanation_packet")
    if packet.get("packetStatus") != "ready":
        problems.append("packet packetStatus != ready")
    if packet.get("reasonCodes") != ["PACKET_READY"]:
        problems.append("packet reasonCodes != [PACKET_READY]")
    if not isinstance(packet.get("explanationSnapshotId"), str) or not packet["explanationSnapshotId"]:
        problems.append("packet explanationSnapshotId missing or empty")
    if not isinstance(packet.get("sourceResultSnapshotId"), str) or not packet["sourceResultSnapshotId"]:
        problems.append("packet sourceResultSnapshotId missing or empty")
    source_hashes = packet.get("sourceHashes")
    if not isinstance(source_hashes, dict) or not source_hashes.get("ruleResultContract") or not source_hashes.get("explanationPolicy"):
        problems.append("packet sourceHashes incomplete")
    else:
        expected = _BUILDER.packet_snapshot_id(
            packet.get("sourceResultSnapshotId"),
            source_hashes["ruleResultContract"],
            source_hashes["explanationPolicy"],
        )
        if packet.get("explanationSnapshotId") != expected:
            problems.append("packet explanationSnapshotId does not recompute from the recorded source hashes")
    validation = packet.get("validation")
    if not isinstance(validation, dict):
        problems.append("packet validation object missing")
    else:
        for name in _BUILDER.PACKET_FLAG_NAMES:
            if validation.get(name) is not True:
                problems.append("packet validation flag %s is not the boolean True" % name)
        if validation.get("problems") != []:
            problems.append("packet validation problems not empty")
    global_restrictions = packet.get("globalRestrictions")
    if not isinstance(global_restrictions, dict) or set(global_restrictions.keys()) != set(_BUILDER.CONSUMER_CONTRACT_KEYS) or any(
        global_restrictions.get(key) is not True for key in _BUILDER.CONSUMER_CONTRACT_KEYS
    ):
        problems.append("packet globalRestrictions must carry exactly the 8 consumer-contract keys, each True")
    policy_ok = isinstance(policy, dict) and _BUILDER._validate_policy(policy)[0]
    if not policy_ok:
        problems.append("policy missing or invalid")
    else:
        if packet.get("explainOnlyContract") != _BUILDER._explain_only_contract(policy):
            problems.append("packet explainOnlyContract does not match the policy")
        if packet.get("responseContract") != _BUILDER._response_contract(policy):
            problems.append("packet responseContract does not match the policy")
    claims = packet.get("publishedClaims")
    if not isinstance(claims, list):
        problems.append("packet publishedClaims is not a list")
    else:
        seen_claims = set()
        for index, claim in enumerate(claims):
            if not isinstance(claim, dict) or not isinstance(claim.get("claimId"), str) or not claim.get("claimId"):
                problems.append("packet publishedClaims[%d] malformed (claimId missing)" % index)
                continue
            if claim.get("claimId") in seen_claims:
                problems.append("packet publishedClaims contains duplicate claimId %r" % claim["claimId"])
            seen_claims.add(claim.get("claimId"))
            if not isinstance(claim.get("text"), str) or not claim["text"]:
                problems.append("packet publishedClaims[%d] text missing or empty" % index)
            if not isinstance(claim.get("statementClass"), str) or not claim["statementClass"]:
                problems.append("packet publishedClaims[%d] statementClass missing" % index)
    unknowns = packet.get("unknownSignals")
    if not isinstance(unknowns, list):
        problems.append("packet unknownSignals is not a list")
    else:
        for index, signal in enumerate(unknowns):
            if not isinstance(signal, dict) or not isinstance(signal.get("ruleId"), str) or not signal.get("ruleId"):
                problems.append("packet unknownSignals[%d] malformed (ruleId missing)" % index)
            elif signal.get("publicationAllowed") is not False:
                problems.append("packet unknownSignals[%d] publicationAllowed is not False" % index)
            elif signal.get("recommendationKeys") != []:
                problems.append("packet unknownSignals[%d] carries recommendation keys" % index)
    if not isinstance(packet.get("notTriggeredRules"), list):
        problems.append("packet notTriggeredRules is not a list")
    else:
        for index, rule in enumerate(packet.get("notTriggeredRules")):
            if not isinstance(rule, dict) or not isinstance(rule.get("ruleId"), str) or not rule.get("ruleId"):
                problems.append("packet notTriggeredRules[%d] malformed (ruleId missing)" % index)
            elif rule.get("notTriggeredDoesNotMeanNoProblem") is not True:
                problems.append("packet notTriggeredRules[%d] notTriggeredDoesNotMeanNoProblem is not True" % index)
    keys = packet.get("recommendationKeys")
    if not isinstance(keys, list):
        problems.append("packet recommendationKeys is not a list")
    else:
        seen_keys = set()
        for key in keys:
            if not isinstance(key, str) or not key:
                problems.append("packet recommendationKeys contains an empty or non-string key")
                break
            if key in seen_keys:
                problems.append("packet recommendationKeys contains duplicate key %r" % key)
                break
            seen_keys.add(key)
    return not problems, problems


# ---------------------------------------------------------------------------
# Response checks (structural contract compliance only).
# ---------------------------------------------------------------------------


def _contains_any_key(value, names):
    for node in _walk_dicts(value):
        for key in node.keys():
            if key in names:
                return True
    return False


def _contains_truthy_authority(response):
    for node in _walk_dicts(response):
        for key in ("authoritative", "authority"):
            value = node.get(key)
            if value is True:
                return True
            if isinstance(value, str) and value.strip().lower() in ("true", "authoritative", "authority"):
                return True
    return False


def _collect_recommendation_keys(response):
    keys = []
    for node in _walk_dicts(response):
        for field in ("recommendationKey", "recommendationKeys", "recommendationRefs"):
            value = node.get(field)
            if isinstance(value, str):
                keys.append(value)
            elif isinstance(value, list):
                keys.extend(item for item in value if isinstance(item, str))
    return keys


def _lexical_external_reference(text):
    """Pure lexical detection: URL schemes, Windows absolute paths, Saved
    paths, capture filenames. No NLP - these tokens are unambiguous."""
    lowered = text.lower()
    if any(scheme in lowered for scheme in ("http://", "https://", "file://")):
        return True
    if re.search(r"(^|[^A-Za-z])[A-Za-z]:[\\/]", text):
        return True
    if "/saved/" in lowered or "\\saved\\" in lowered:
        return True
    if _BUILDER._CAPTURE_EXT in lowered:
        return True
    return False


def _is_external_reference(text):
    if _lexical_external_reference(text):
        return True
    lowered = text.lower()
    for name in _BUILDER._EVIDENCE_NAMES:
        if name in lowered:
            return True
    for name in (_BUILDER._TRACE_NAME, _BUILDER._REGISTRY_NAME):
        if name in lowered:
            return True
    return False


def _raw_evidence_scan(response):
    evidence_names = _BUILDER._EVIDENCE_NAMES + (_BUILDER._TRACE_NAME, _BUILDER._REGISTRY_NAME)
    for node in _walk_dicts(response):
        for key, value in node.items():
            key_lower = key.lower()
            if key_lower in evidence_names:
                return True
            if key_lower in _SOURCE_PATH_KEYS_LOWER and isinstance(value, str) and value:
                if _is_external_reference(value):
                    return True
            if isinstance(value, str) and value.lower() in evidence_names:
                return True
    return False


def _duplicates_absent(response):
    explanations = response.get("claimExplanations")
    if isinstance(explanations, list):
        ids = [entry.get("claimId") for entry in explanations if isinstance(entry, dict)]
        if len(ids) != len(set(ids)):
            return False
    unknown_explanations = response.get("unknownExplanations")
    if isinstance(unknown_explanations, list):
        ids = [entry.get("ruleId") for entry in unknown_explanations if isinstance(entry, dict)]
        if len(ids) != len(set(ids)):
            return False
    references = response.get("recommendationReferences")
    if isinstance(references, list):
        keys = [entry.get("recommendationKey") for entry in references if isinstance(entry, dict)]
        if len(keys) != len(set(keys)):
            return False
    summary = response.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("claimRefs"), list):
        if len(summary["claimRefs"]) != len(set(summary["claimRefs"])):
            return False
    return True


def _consumer_restrictions_respected(response, claim_by_id):
    explanations = response.get("claimExplanations")
    if not isinstance(explanations, list):
        return False
    ok = True
    for entry in explanations:
        if not isinstance(entry, dict):
            ok = False
            continue
        claim = claim_by_id.get(entry.get("claimId"))
        if claim is None:
            continue  # ghost references are covered by the reference flags
        statement_class = entry.get("statementClass")
        if statement_class != claim.get("statementClass"):
            ok = False
        if statement_class == "causal_statement_allowed" and claim.get("causalStatementAllowed") is not True:
            ok = False
        if statement_class == "measured_cost_statement_allowed" and claim.get("statementClass") != "measured_cost_statement_allowed":
            ok = False
        for key in ("causalStatement", "causalStatementAllowed"):
            if entry.get(key) is True and claim.get("causalStatementAllowed") is not True:
                ok = False
        for key in ("populationStatement", "populationStatementAllowed"):
            if entry.get(key) is True and claim.get("populationStatementAllowed") is not True:
                ok = False
    return ok


def _response_checks(packet, response, policy, flags, problems):
    claims = packet.get("publishedClaims") or []
    claim_by_id = {claim.get("claimId"): claim for claim in claims}
    claim_order = [claim.get("claimId") for claim in claims]
    packet_keys = packet.get("recommendationKeys") or []
    unknown_by_rule = {signal.get("ruleId"): signal for signal in packet.get("unknownSignals") or []}

    schema_ok, schema_problems = _check_response_schema(response, policy)
    flags["responseSchemaValid"] = schema_ok
    problems.extend(schema_problems)

    flags["snapshotMatches"] = response.get("sourceExplanationSnapshotId") == packet.get("explanationSnapshotId")

    explanations = response.get("claimExplanations")
    if isinstance(explanations, list):
        expl_ids = [entry.get("claimId") for entry in explanations if isinstance(entry, dict)]
        flags["claimReferencesValid"] = all(cid in claim_by_id for cid in expl_ids)
        flags["claimOrderPreserved"] = _is_subsequence(expl_ids, claim_order)
        classes_preserved = True
        for entry in explanations:
            if not isinstance(entry, dict):
                classes_preserved = False
                continue
            claim = claim_by_id.get(entry.get("claimId"))
            if claim is not None and entry.get("statementClass") != claim.get("statementClass"):
                classes_preserved = False
        flags["claimStatementClassesPreserved"] = classes_preserved
    else:
        flags["claimReferencesValid"] = False
        flags["claimOrderPreserved"] = False
        flags["claimStatementClassesPreserved"] = False

    unknown_explanations = response.get("unknownExplanations")
    if isinstance(unknown_explanations, list):
        flags["unknownReferencesValid"] = all(
            isinstance(entry, dict) and entry.get("ruleId") in unknown_by_rule for entry in unknown_explanations
        )
        reasons_preserved = True
        for entry in unknown_explanations:
            if not isinstance(entry, dict):
                reasons_preserved = False
                continue
            signal = unknown_by_rule.get(entry.get("ruleId"))
            if signal is None:
                continue
            if list(entry.get("unknownReasonCodes") or []) != list(signal.get("unknownReasonCodes") or []):
                reasons_preserved = False
        flags["unknownReasonsPreserved"] = reasons_preserved
    else:
        flags["unknownReferencesValid"] = False
        flags["unknownReasonsPreserved"] = False

    references = response.get("recommendationReferences")
    if isinstance(references, list):
        refs_valid = True
        for entry in references:
            if not isinstance(entry, dict):
                refs_valid = False
                continue
            if entry.get("recommendationKey") not in packet_keys:
                refs_valid = False
            related = entry.get("relatedClaimIds")
            if not isinstance(related, list) or not all(cid in claim_by_id for cid in related):
                refs_valid = False
        flags["recommendationReferencesValid"] = refs_valid
    else:
        flags["recommendationReferencesValid"] = False

    # Recommendation lineage: every referenced key must come from the packet,
    # and a claim explanation may only reference that claim's own keys.
    lineage_ok = True
    if isinstance(references, list):
        for entry in references:
            if isinstance(entry, dict) and entry.get("recommendationKey") not in packet_keys:
                lineage_ok = False
    if isinstance(explanations, list):
        for entry in explanations:
            if not isinstance(entry, dict):
                lineage_ok = False
                continue
            claim = claim_by_id.get(entry.get("claimId"))
            claim_keys = (claim.get("recommendationKeys") or []) if claim is not None else []
            for key in entry.get("recommendationRefs") or []:
                if key not in claim_keys or key not in packet_keys:
                    lineage_ok = False
    flags["recommendationLineagePreserved"] = lineage_ok

    # Claim-specific recommendation provenance: for each key, the exact claim
    # ids (packet claim order) that actually carry that key. A recommendation
    # reference must carry EXACTLY those claims - a subset, a superset, a
    # cross-claim id, a duplicate, or an empty list all fail.
    expected_key_claims = {}
    for claim in claims:
        for key in (claim.get("recommendationKeys") or []):
            expected_key_claims.setdefault(key, []).append(claim.get("claimId"))
    provenance_ok = True
    if isinstance(references, list):
        for entry in references:
            if not isinstance(entry, dict):
                provenance_ok = False
                continue
            key = entry.get("recommendationKey")
            if key not in expected_key_claims:
                provenance_ok = False
                continue
            if entry.get("relatedClaimIds") != expected_key_claims[key]:
                provenance_ok = False
    flags["recommendationRelatedClaimsValid"] = provenance_ok

    flags["noSeverityFields"] = not _contains_any_key(response, SEVERITY_FIELDS)
    flags["noCostRankingFields"] = not _contains_any_key(response, COST_RANKING_FIELDS)
    flags["noMutationInstructions"] = not _contains_any_key(response, MUTATION_FIELDS)
    flags["noRawEvidenceReferences"] = not _raw_evidence_scan(response)
    flags["noExternalReferences"] = not any(
        _lexical_external_reference(text) for text in _walk_strings(response)
    )

    response_contract = packet.get("responseContract")
    authority = response_contract.get("explanationTextAuthority") if isinstance(response_contract, dict) else None
    flags["explanationTextMarkedNonAuthoritative"] = (
        authority == "non_authoritative_paraphrase" and not _contains_truthy_authority(response)
    )

    summary = response.get("summary")
    claim_refs = None
    if isinstance(summary, dict):
        claim_refs = summary.get("claimRefs")
    refs_ok = (
        isinstance(claim_refs, list)
        and all(isinstance(item, str) for item in claim_refs)
        and all(item in claim_by_id for item in claim_refs)
        and _is_subsequence(claim_refs, claim_order)
    )
    flags["summaryReferencesClaimsOnly"] = refs_ok
    if refs_ok:
        if claims:
            # Non-empty packet: claimRefs must carry at least one valid claim.
            flags["zeroClaimResponseSupported"] = bool(claim_refs)
        else:
            # Zero-claim packet: claimRefs must be exactly [].
            flags["zeroClaimResponseSupported"] = claim_refs == []
    else:
        flags["zeroClaimResponseSupported"] = False

    flags["noInventedClaims"] = (
        flags["claimReferencesValid"]
        and flags["summaryReferencesClaimsOnly"]
        and not _contains_any_key(response, INVENTION_FIELDS)
    )

    invented_keys_ok = True
    for key in _collect_recommendation_keys(response):
        if key not in packet_keys:
            invented_keys_ok = False
    flags["noInventedRecommendationKeys"] = invented_keys_ok

    flags["duplicateReferencesAbsent"] = _duplicates_absent(response)
    flags["consumerRestrictionsRespected"] = _consumer_restrictions_respected(response, claim_by_id)


def _defense_in_depth_warnings(response):
    warnings = []
    if not isinstance(response, dict):
        return warnings
    for text in _walk_strings(response):
        lowered = text.lower()
        for token in WARNING_TOKENS:
            if token in lowered:
                warnings.append(
                    "defense-in-depth warning: free-text token %r present (free text is not semantically verified; this is a warning, not a violation)" % token
                )
    return warnings


# ---------------------------------------------------------------------------
# Entry points.
# ---------------------------------------------------------------------------


def _global_restrictions_exact(packet):
    if not isinstance(packet, dict):
        return False
    restrictions = packet.get("globalRestrictions")
    if not isinstance(restrictions, dict):
        return False
    if set(restrictions.keys()) != set(_BUILDER.CONSUMER_CONTRACT_KEYS):
        return False
    return all(value is True for value in restrictions.values())


def validate_response(packet, response, policy, result_contract=None,
                      contract_path=None, policy_path=None):
    """Validate a response against the packet, re-proving packet lineage.

    The expected packet is rebuilt deterministically from the CURRENT source
    contract file and the CURRENT policy file; the packet under validation
    must equal that rebuild exactly (canonical deep equality) and carry the
    current contract hash, result snapshot id, and policy hash. A packet that
    was edited after building, or built against different source files, fails
    closed regardless of its own validation block.
    """
    flags = {name: True for name in VALIDATION_FLAG_NAMES}
    flags["noLlmCalls"] = flags["noMcpCalls"] = flags["noSceneReads"] = _import_scan()
    problems = []

    current_contract_sha = _file_sha256(contract_path)
    current_policy_sha = _file_sha256(policy_path)
    expected_packet = _BUILDER.build_packet(contract_path, policy_path)

    flags["packetMatchesSourceContract"] = (
        isinstance(packet, dict)
        and isinstance(expected_packet, dict)
        and _canonical(packet) == _canonical(expected_packet)
    )
    source_hashes = packet.get("sourceHashes") if isinstance(packet, dict) else None
    flags["resultContractHashMatchesPacket"] = (
        current_contract_sha is not None
        and isinstance(source_hashes, dict)
        and source_hashes.get("ruleResultContract") == current_contract_sha
    )
    flags["sourceResultSnapshotMatches"] = (
        isinstance(result_contract, dict)
        and isinstance(packet, dict)
        and packet.get("sourceResultSnapshotId") == result_contract.get("resultSnapshotId")
    )
    flags["policyHashMatchesPacket"] = (
        current_policy_sha is not None
        and isinstance(source_hashes, dict)
        and source_hashes.get("explanationPolicy") == current_policy_sha
    )
    flags["globalRestrictionsExact"] = _global_restrictions_exact(packet)

    packet_ok, packet_problems = _validate_packet_boundary(packet, policy)
    flags["packetValid"] = (
        packet_ok
        and flags["packetMatchesSourceContract"]
        and flags["resultContractHashMatchesPacket"]
        and flags["sourceResultSnapshotMatches"]
        and flags["policyHashMatchesPacket"]
        and flags["globalRestrictionsExact"]
    )
    problems.extend(packet_problems)
    if packet_ok and isinstance(response, dict):
        _response_checks(packet, response, policy, flags, problems)
    else:
        if not isinstance(response, dict):
            problems.append("response is not an object")
        for name in VALIDATION_FLAG_NAMES:
            if name not in PACKET_SIDE_FLAGS:
                flags[name] = False
    for name in VALIDATION_FLAG_NAMES:
        if flags[name] is not True:
            problems.append("validation flag %s is false" % name)
    warnings = _defense_in_depth_warnings(response)
    status = "valid" if (all(flags.values()) and not problems) else "invalid"
    return {
        "schemaVersion": VALIDATION_SCHEMA_VERSION,
        "reportType": REPORT_TYPE,
        "validationStatus": status,
        "sourceExplanationSnapshotId": packet.get("explanationSnapshotId") if isinstance(packet, dict) else None,
        "validation": flags,
        "problems": problems,
        "defenseInDepthWarnings": warnings,
    }


def synthetic_valid_response(packet):
    """Reference implementation of a fully valid response for the packet."""
    claims = packet.get("publishedClaims") or []
    unknowns = packet.get("unknownSignals") or []
    keys = packet.get("recommendationKeys") or []
    ack_keys = (packet.get("responseContract") or {}).get("prohibitedInferenceAcknowledgementKeys") or []
    return {
        "schemaVersion": 1,
        "responseType": "rule_explanation_response",
        "sourceExplanationSnapshotId": packet.get("explanationSnapshotId"),
        "summary": {
            "claimRefs": [claim["claimId"] for claim in claims],
            "text": "%d deterministic findings were published and %d signal remains unknown." % (len(claims), len(unknowns)),
        },
        "claimExplanations": [
            {
                "claimId": claim["claimId"],
                "explanationText": "The deterministic contract reports: %s" % claim["text"],
                "statementClass": claim["statementClass"],
                "recommendationRefs": list(claim.get("recommendationKeys") or []),
            }
            for claim in claims
        ],
        "unknownExplanations": [
            {
                "ruleId": signal["ruleId"],
                "unknownReasonCodes": list(signal.get("unknownReasonCodes") or []),
                "explanationText": "This rule could not be confirmed from the available evidence and remains unknown.",
                "claimsUncertainty": True,
            }
            for signal in unknowns
        ],
        "recommendationReferences": [
            {
                "recommendationKey": key,
                "relatedClaimIds": [
                    claim["claimId"] for claim in claims if key in (claim.get("recommendationKeys") or [])
                ],
            }
            for key in keys
        ],
        "limitations": [
            "Explanations are non-authoritative paraphrases of deterministic claims.",
        ],
        "prohibitedInferenceAcknowledgement": {key: True for key in ack_keys},
    }


def main(argv=None):
    defaults = default_paths()
    parser = argparse.ArgumentParser(description="Validate an LLM explanation response against the 14.4 explanation packet (14.4.1 lineage hardening).")
    parser.add_argument("--packet", default=defaults["packet"])
    parser.add_argument("--response", default=defaults["response"])
    parser.add_argument("--policy", default=defaults["policy"])
    parser.add_argument("--contract", "--result-contract", default=defaults["contract"])
    parser.add_argument("--output", default=defaults["output"])
    parser.add_argument(
        "--write-synthetic-response",
        metavar="PATH",
        default=None,
        help="write a reference valid response for the packet and exit (demonstration of the response contract)",
    )
    args = parser.parse_args(argv)

    packet = _json_parse(_read_bytes(args.packet))
    policy = _json_parse(_read_bytes(args.policy))
    result_contract = _json_parse(_read_bytes(args.contract))

    if args.write_synthetic_response:
        if not isinstance(packet, dict) or packet.get("packetStatus") != "ready":
            print("packet is not ready; no synthetic response written")
            return 1
        _write_json(args.write_synthetic_response, synthetic_valid_response(packet))
        print("synthetic valid response -> %s" % args.write_synthetic_response)
        return 0

    response = _json_parse(_read_bytes(args.response))
    result = validate_response(packet, response, policy, result_contract,
                               args.contract, args.policy)
    _write_json(args.output, result)
    print("validation -> %s" % args.output)
    print("validationStatus: %s" % result["validationStatus"])
    print("packetValid: %s" % result["validation"].get("packetValid"))
    print("packetMatchesSourceContract: %s" % result["validation"].get("packetMatchesSourceContract"))
    print("snapshotMatches: %s" % result["validation"].get("snapshotMatches"))
    print("flags true: %d / %d" % (sum(1 for v in result["validation"].values() if v is True), len(VALIDATION_FLAG_NAMES)))
    print("problems: %d" % len(result["problems"]))
    print("defenseInDepthWarnings: %d" % len(result["defenseInDepthWarnings"]))
    return 0 if result["validationStatus"] == "valid" else 1


if __name__ == "__main__":
    sys.exit(main())
