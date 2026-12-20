#!/usr/bin/env python3
r"""run_rule_results_tests.py - 14.3 + 14.3.1 hardening test matrix.

Covers the 14.3 negative-test list A-O plus: builder hygiene (no
evidence re-evaluation, no LLM/MCP/scene), real-input result classes,
lineage / metadata drift, truth/status corruption, stale evidence
locks, binding exactness (boolean / number / exact string / truncated
string / array / missing), contract injection negatives, skipped
rule handling, and determinism 10x. 14.3.1 adds: claim-axis split
(causal_signal never licenses cost/bottleneck statements,
measured_cost_signal never licenses causal statements), named
structural/metadata/lineage/summary/restriction flags, and
problems fail-closed gating. No LLM, no MCP, no scene reads.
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
BUILDER_PATH = os.path.join(TOOLS, "build_rule_results.py")

spec = importlib.util.spec_from_file_location("builder", BUILDER_PATH)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

rule_engine = builder.rule_engine

ROOT = os.path.dirname(os.path.dirname(TOOLS))
SAVED = os.path.join(ROOT, "Saved", "TAAgent")
REGISTRY_PATH = os.path.join(TOOLS, "performance_rule_registry.json")
TRACE_PATH = os.path.join(SAVED, "rule_evaluation_trace.json")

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
    return builder.build_contract(
        os.path.join(tmp, "performance_rule_registry.json"),
        os.path.join(tmp, "rule_evaluation_trace.json"),
        tmp)


def mutate_registry(tmp, fn):
    path = os.path.join(tmp, "performance_rule_registry.json")
    registry = load_json(path)
    fn(registry)
    write_json(path, registry)


def mutate_trace(tmp, fn):
    path = os.path.join(tmp, "rule_evaluation_trace.json")
    trace = load_json(path)
    fn(trace)
    write_json(path, trace)


real_registry = load_json(REGISTRY_PATH)
real_trace = load_json(TRACE_PATH)
real_contract = builder.build_contract(REGISTRY_PATH, TRACE_PATH, SAVED)


def corrupted():
    return copy.deepcopy(real_contract)


# ---------------------------------------------------------------------------
# 1. Builder hygiene (no evidence re-evaluation, no LLM / MCP / scene)
# ---------------------------------------------------------------------------

builder_source = open(BUILDER_PATH, "r", encoding="utf-8-sig").read()
check("builder: no 14.2 evaluator machinery (EvidenceManager/"
      "evaluate_rule/resolve_path)",
      not re.search(r"\bEvidenceManager\(|\bevaluate_rule\("
                    r"|\bresolve_path\(", builder_source))
check("builder: no evaluator module import",
      "evaluate_performance_rules" not in builder_source)
check("builder: never consumes evaluation internals",
      not re.search(r"\bconditionTrace\b", builder_source))
forbidden_imports = ("openai", "anthropic", "mcp", "subprocess",
                     "unreal", "requests", "editor")
import_lines = [line.strip() for line in builder_source.splitlines()
                if line.strip().startswith("import ")
                or line.strip().startswith("from ")]
check("builder: no LLM/MCP/scene imports",
      not any(token in line for line in import_lines
              for token in forbidden_imports))

# ---------------------------------------------------------------------------
# 2. Real-input build
# ---------------------------------------------------------------------------

check("real: resultStatus completed",
      real_contract["resultStatus"] == "completed")
check("real: reasonCodes RESULT_READY only",
      real_contract["reasonCodes"] == ["RESULT_READY"])
check("real: 4 triggered / 1 unknown / 0 not-triggered / 0 skipped",
      len(real_contract["triggeredResults"]) == 4
      and len(real_contract["unknownResults"]) == 1
      and len(real_contract["notTriggeredRules"]) == 0
      and len(real_contract["skippedRules"]) == 0)
check("real: allRuleResults in registry order",
      [item["ruleId"] for item in real_contract["allRuleResults"]]
      == [r["ruleId"] for r in real_registry["rules"]
          if r.get("enabled") is True]
      and [item["registryIndex"] for item
           in real_contract["allRuleResults"]] == [0, 1, 2, 3, 4])
groups = {"triggered": real_contract["triggeredResults"],
          "unknown": real_contract["unknownResults"],
          "not_triggered": real_contract["notTriggeredRules"]}
refs_ok = True
for item in real_contract["allRuleResults"]:
    group, index_text = item["resultRef"].split(":", 1)
    if groups[group][int(index_text)]["ruleId"] != item["ruleId"]:
        refs_ok = False
check("real: resultRef pointers resolve", refs_ok)
check("real: summary counts (5/4/1/0/0, 4 materialized, 4 keys)",
      real_contract["resultSummary"] == {
          "totalEnabledRules": 5, "triggeredCount": 4,
          "unknownCount": 1, "notTriggeredCount": 0, "skippedCount": 0,
          "materializedFactCount": 4, "unmaterializedFactCount": 0,
          "recommendationKeyCount": 4})
masked = real_contract["triggeredResults"][2]
masked_fact = masked["factClaims"][0]
check("real: masked fact materialized with exact 344",
      masked_fact["materializationStatus"] == "materialized"
      and masked_fact["text"]
      == ("The BasePass report records a masked material-slot "
          "population of 344 scanned components.")
      and masked_fact["bindingRefs"] == ["maskedCount"])
check("real: no-binding facts published as registry text",
      all(fact["materializationStatus"] == "no_bindings"
          and fact["text"] == fact["template"]
          for entry in real_contract["triggeredResults"][:2]
          for fact in entry["factClaims"]))
timing = real_contract["triggeredResults"][3]
check("real: timing fact published (evidence availability)",
      timing["factClaims"][0]["text"] == timing["factClaims"][0][
          "template"]
      and timing["factClaims"][0]["text"].startswith(
          "gpuTimingAvailable is false"))
attribution = real_contract["unknownResults"][0]
check("real: attribution UNKNOWN gated (no facts / no keys)",
      attribution["ruleId"] == "renderdoc.object_attribution_missing"
      and "factClaims" not in attribution
      and attribution["recommendationKeys"] == []
      and attribution["claimPublicationAllowed"] is False)
check("real: attribution gaps + reason codes preserved",
      attribution["unknownReasonCodes"]
      == ["REQUIRED_EVIDENCE_UNAVAILABLE", "EVIDENCE_PATH_MISSING"]
      and attribution["evidenceGaps"]
      == [{"source": "performance_report",
           "path": "status.directObjectAttributionAllowed",
           "state": "missing_path",
           "reasonCode": "EVIDENCE_PATH_MISSING"}])
check("real: claimBoundary registry-exact",
      all(entry["claimBoundary"]
          == {r["ruleId"]: r for r in real_registry["rules"]}
          [entry["ruleId"]]["claimBoundary"]
          for entry in real_contract["triggeredResults"]))
check("real: restrictions for investigation_signal boundary",
      real_contract["triggeredResults"][0]["consumerRestrictions"]
      == ["no_bottleneck_claim", "no_gpu_cost_claim",
          "no_causal_claim", "no_population_claim"])
check("real: masked population allowed per registry contract",
      masked["statementContract"]["populationStatementAllowed"] is True
      and "no_population_claim"
      not in masked["consumerRestrictions"])
check("real: causalStatementAllowed false everywhere",
      all(entry["statementContract"]["causalStatementAllowed"] is False
          for entry in real_contract["triggeredResults"]))
check("real: allowedStatementClass mapping",
      real_contract["triggeredResults"][0]["statementContract"][
          "allowedStatementClass"] == "investigation_signal_only"
      and timing["statementContract"]["allowedStatementClass"]
      == "diagnostic_signal_only")
check("real: all 4 triggered keep cost/bottleneck restrictions",
      all("no_bottleneck_claim" in entry["consumerRestrictions"]
          and "no_gpu_cost_claim" in entry["consumerRestrictions"]
          for entry in real_contract["triggeredResults"]))
check("real: consumerContract 8 keys all true",
      set(real_contract["consumerContract"].keys())
      == set(builder.CONSUMER_CONTRACT.keys())
      and all(real_contract["consumerContract"][key] is True
              for key in builder.CONSUMER_CONTRACT))
expected_snapshot = builder.result_snapshot_id(
    file_sha256(REGISTRY_PATH), file_sha256(TRACE_PATH))
check("real: resultSnapshotId recomputes from input hashes",
      real_contract["resultSnapshotId"] == expected_snapshot
      and real_contract["registrySnapshot"]["sha256"]
      == file_sha256(REGISTRY_PATH)
      and real_contract["evaluationSnapshot"]["sha256"]
      == file_sha256(TRACE_PATH))
check("real: all 45 validation flags true, no problems",
      len(builder.ORDERED_FLAG_NAMES) == 45
      and all(real_contract["validation"][name] is True
              for name in builder.ORDERED_FLAG_NAMES)
      and real_contract["validation"]["problems"] == []
      and set(real_contract["validation"].keys())
      == set(builder.ORDERED_FLAG_NAMES) | {"problems"})
serialized = json.dumps(real_contract, ensure_ascii=False, indent=2)
check("real: output size < 100KB", len(serialized.encode("utf-8"))
      < 100 * 1024)

outputs = []
for _ in range(10):
    outputs.append(json.dumps(
        builder.build_contract(REGISTRY_PATH, TRACE_PATH, SAVED),
        ensure_ascii=False, indent=2, sort_keys=True))
check("real: determinism 10x byte-stable", len(set(outputs)) == 1)

# ---------------------------------------------------------------------------
# 3. Negative build tests (fail-closed stages)
# ---------------------------------------------------------------------------

tmp = make_fixture()
mutate_registry(tmp, lambda reg: reg["rules"][0].pop("claimBoundary"))
contract = build_in(tmp)
check("registry invalid -> REGISTRY_INVALID, nothing materialized",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["REGISTRY_INVALID"]
      and contract["validation"]["registryValid"] is False
      and contract["triggeredResults"] == []
      and contract["unknownResults"] == [])

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace.__setitem__(
    "reportType", "rule_evaluation_trace_corrupted"))
contract = build_in(tmp)
check("trace contract drift -> EVALUATION_TRACE_INVALID",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["EVALUATION_TRACE_INVALID"]
      and contract["validation"]["evaluationTraceValid"] is False)

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["validation"].__setitem__(
    "ruleStatusMappingValid", False))
contract = build_in(tmp)
check("critical validation false -> EVALUATION_VALIDATION_FAILED",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["EVALUATION_VALIDATION_FAILED"]
      and contract["validation"][
          "evaluationCriticalValidationPassed"] is False)


def drift_case(label, mutate):
    tmp = make_fixture()
    mutate(tmp)
    contract = build_in(tmp)
    check(label, contract["resultStatus"] == "invalid"
          and contract["reasonCodes"]
          == ["RULE_RESULT_LINEAGE_MISMATCH"])


drift_case("A: trace version drift -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"][0].__setitem__(
                   "version", 2)))
drift_case("B: resultCode drift -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"][1]["resultRef"]
               .__setitem__("resultCode", "different_code")))
drift_case("claimLevel drift -> lineage mismatch (metadata)",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"][2].__setitem__(
                   "claimLevel", "diagnostic_signal")))
drift_case("recommendationKeys drift -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"][3]["resultRef"]
               .__setitem__("recommendationKeys", ["zzz"])))
drift_case("domain drift -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"][0].__setitem__(
                   "domain", "foliage")))
drift_case("registry version change -> lineage mismatch",
           lambda tmp: mutate_registry(
               tmp, lambda reg: reg["rules"][2].__setitem__(
                   "version", 2)))
drift_case("skippedRules injection -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace.__setitem__(
                   "skippedRules", [{"ruleId": "ghost.rule",
                                     "reasonCode": "RULE_DISABLED"}])))
drift_case("extra evaluation -> lineage mismatch",
           lambda tmp: mutate_trace(
               tmp, lambda trace: trace["evaluations"].append(
                   copy.deepcopy(trace["evaluations"][0]))))

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["evaluations"][4].__setitem__(
    "ruleStatus", "triggered"))
contract = build_in(tmp)
check("C: UNKNOWN->triggered corruption -> RULE_STATUS_MAPPING_INVALID",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["RULE_STATUS_MAPPING_INVALID"]
      and contract["validation"]["ruleStatusMappingValid"] is False)

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["evaluations"][0].__setitem__(
    "ruleStatus", "invalid"))
contract = build_in(tmp)
check("invalid ruleStatus in evaluation -> batch invalid",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["RULE_STATUS_MAPPING_INVALID"])

tmp = make_fixture()
with open(os.path.join(tmp, "basepass_report.json"), "ab") as handle:
    handle.write(b" ")
contract = build_in(tmp)
check("K: stale evidence hash -> EVALUATION_EVIDENCE_STALE",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"] == ["EVALUATION_EVIDENCE_STALE"]
      and contract["validation"]["evaluationEvidenceStable"] is False)

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["evidenceSources"].__setitem__(
    "performance_snapshot", {
        "sourceAlias": "performance_snapshot",
        "resolvedPath": "performance_snapshot", "sha256": None,
        "byteSize": None, "sourceStatus": "missing",
        "strategySnapshotId": None}))
contract = build_in(tmp)
with open(os.path.join(tmp, "performance_snapshot.json"), "w",
          encoding="utf-8") as handle:
    handle.write("{}")
contract_after = build_in(tmp)
check("missing source now present -> EVALUATION_EVIDENCE_STALE",
      contract["resultStatus"] == "completed"
      and contract_after["resultStatus"] == "invalid"
      and contract_after["reasonCodes"] == ["EVALUATION_EVIDENCE_STALE"])

tmp = make_fixture()
foliage_hash = file_sha256(os.path.join(tmp, "foliage_report.json"))
mutate_trace(tmp, lambda trace: trace["evidenceSources"].__setitem__(
    "foliage_report", {
        "sourceAlias": "foliage_report",
        "resolvedPath": "foliage_report", "sha256": foliage_hash,
        "byteSize": None, "sourceStatus": "invalid",
        "strategySnapshotId": None}))
contract = build_in(tmp)
with open(os.path.join(tmp, "foliage_report.json"), "ab") as handle:
    handle.write(b"x")
contract_after = build_in(tmp)
check("invalid source hash changed -> EVALUATION_EVIDENCE_STALE",
      contract["resultStatus"] == "completed"
      and contract_after["resultStatus"] == "invalid"
      and contract_after["reasonCodes"] == ["EVALUATION_EVIDENCE_STALE"])

tmp = make_fixture()
contract = build_in(tmp)
with open(os.path.join(tmp, "postprocess_report.json"), "ab") as handle:
    handle.write(b"not referenced by the trace")
contract_after = build_in(tmp)
check("unused evidence change ignored (section 69)",
      contract["resultStatus"] == "completed"
      and contract_after["resultStatus"] == "completed")

tmp = make_fixture()
trace_path = os.path.join(tmp, "rule_evaluation_trace.json")
original_sha = builder._file_sha256
state = {"trace_calls": 0}
trace_key = os.path.normcase(os.path.abspath(trace_path))


def wrapped(path):
    if os.path.normcase(os.path.abspath(path)) == trace_key:
        state["trace_calls"] += 1
        if state["trace_calls"] == 2:
            with open(path, "ab") as handle:
                handle.write(b"\n")
    return original_sha(path)


builder._file_sha256 = wrapped
try:
    contract = build_in(tmp)
finally:
    builder._file_sha256 = original_sha
check("L: trace changed during build -> "
      "RESULT_INPUT_CHANGED_DURING_BUILD",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"]
      == ["RESULT_INPUT_CHANGED_DURING_BUILD"]
      and contract["validation"]["inputArtifactsStable"] is False)

# ---------------------------------------------------------------------------
# 4. Contract injection negatives (flags must flip on corruption)
# ---------------------------------------------------------------------------

check("contract self-validation: real contract all 28 flags true",
      len(builder.CONTRACT_FLAG_NAMES) == 28
      and all(builder._validate_contract(real_contract, real_registry,
                                         real_trace)[0].values())
      and builder._validate_contract(real_contract, real_registry,
                                     real_trace)[1] == [])


def injection_case(label, mutate, flag, expected=False):
    contract = corrupted()
    mutate(contract)
    flags, _ = builder._validate_contract(contract, real_registry,
                                          real_trace)
    check(label, flags[flag] is expected)


injection_case("D: unknown recommendation injection",
               lambda c: c["unknownResults"][0].__setitem__(
                   "recommendationKeys", ["fix_everything"]),
               "unknownHasNoRecommendations")
injection_case("F: claimBoundary escalation",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "claimBoundary",
                   dict(c["triggeredResults"][0]["claimBoundary"],
                        populationClaimAllowed=True)),
               "claimBoundaryPreserved")
injection_case("G: fake recommendation key",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "recommendationKeys", ["fix_everything"]),
               "recommendationLineageValid")
injection_case("H: fact template rewritten",
               lambda c: c["triggeredResults"][2]["factClaims"][0]
               .__setitem__(
                   "template",
                   "The BasePass report records a masked material-slot "
                   "population at {maskedCount} scanned components."),
               "factTemplateLineageValid")
injection_case("fact text rewritten -> factBindingsFromTraceOnly false",
               lambda c: c["triggeredResults"][2]["factClaims"][0]
               .__setitem__(
                   "text",
                   "The BasePass report records a masked material-slot "
                   "population of 999 scanned components."),
               "factBindingsFromTraceOnly")
injection_case("cost escalation in fact text -> noCostEscalation false",
               lambda c: c["triggeredResults"][0]["factClaims"][0]
               .__setitem__("text", "GPU bottleneck detected"),
               "noCostEscalation")
injection_case("M: severity field injection",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "severity", "high"),
               "noSeverityFields")
injection_case("N: causalStatementAllowed escalation",
               lambda c: c["triggeredResults"][0]["statementContract"]
               .__setitem__("causalStatementAllowed", True),
               "noCausalEscalation")
injection_case("O: populationStatementAllowed escalation",
               lambda c: c["triggeredResults"][0]["statementContract"]
               .__setitem__("populationStatementAllowed", True),
               "noPopulationEscalation")
injection_case("snapshot id tamper",
               lambda c: c.__setitem__("resultSnapshotId", "0" * 64),
               "resultSnapshotDeterministic")
injection_case("consumerContract key removed",
               lambda c: c["consumerContract"].pop(
                   "llmMayNotInferSeverity"),
               "consumerContractComplete")
injection_case("consumerContract extra key injected",
               lambda c: c["consumerContract"].__setitem__(
                   "llmMayDoAnything", True),
               "consumerContractComplete")

# E: not-triggered claim injection (fixture with a FALSE rule)
tmp = make_fixture()


def to_not_triggered(trace):
    trace["evaluations"][0]["ruleStatus"] = "not_triggered"
    trace["evaluations"][0]["truthValue"] = "FALSE"


mutate_trace(tmp, to_not_triggered)
contract = build_in(tmp)
entry = contract["notTriggeredRules"][0]
check("not-triggered entry schema (section 50)",
      contract["resultStatus"] == "completed"
      and len(contract["notTriggeredRules"]) == 1
      and entry["truthValue"] == "FALSE"
      and entry["negativeConclusionAllowed"] is False
      and entry["notTriggeredDoesNotMeanNoProblem"] is True
      and "factClaims" not in entry
      and "recommendationKeys" not in entry
      and entry["resultCode"] == "alignment_unverified")
contract_injected = copy.deepcopy(contract)
contract_injected["notTriggeredRules"][0]["factClaims"] = [
    {"template": "x", "materializationStatus": "materialized",
     "text": "injected", "bindingRefs": [], "claimLevel": "fact"}]
flags, _ = builder._validate_contract(
    contract_injected, real_registry,
    load_json(os.path.join(tmp, "rule_evaluation_trace.json")))
check("E: FALSE factClaim injection -> notTriggeredHasNoClaims false",
      flags["notTriggeredHasNoClaims"] is False
      and flags["triggeredOnlyPublishClaims"] is False)
nt_corrupt = copy.deepcopy(contract)
nt_corrupt["notTriggeredRules"][0]["version"] = 2
flags, _ = builder._validate_contract(
    nt_corrupt, real_registry,
    load_json(os.path.join(tmp, "rule_evaluation_trace.json")))
check("metadata: not-triggered version corruption -> "
      "resultMetadataPreserved false",
      flags["resultMetadataPreserved"] is False)

# ---------------------------------------------------------------------------
# 5. Binding exactness (sections 29-32, 66)
# ---------------------------------------------------------------------------


def masked_binding_case(label, summary, expect_status, expect_text,
                        expect_code=None):
    tmp = make_fixture()
    mutate_trace(tmp, lambda trace: trace["evaluations"][2][
        "bindingTrace"][0].__setitem__("valueSummary", summary))
    contract = build_in(tmp)
    fact = contract["triggeredResults"][2]["factClaims"][0]
    check(label, contract["resultStatus"] == "completed"
          and fact["materializationStatus"] == expect_status
          and fact["text"] == expect_text
          and (expect_code is None or expect_code
               in contract["reasonCodes"]))
    return contract


masked_binding_case("binding: truncated string -> binding_not_exact",
                    {"kind": "string", "stringLength": 12,
                     "value": "ab..."},
                    "binding_not_exact", None, "FACT_BINDING_NOT_EXACT")
masked_binding_case("binding: array -> non_scalar_binding",
                    {"kind": "array", "arrayLength": 3},
                    "non_scalar_binding", None,
                    "FACT_BINDING_NON_SCALAR")
masked_binding_case("binding: boolean renders true/false",
                    {"kind": "boolean", "value": True},
                    "materialized",
                    ("The BasePass report records a masked "
                     "material-slot population of true scanned "
                     "components."))
masked_binding_case("binding: short exact string renders",
                    {"kind": "string", "stringLength": 5,
                     "value": "abcde"},
                    "materialized",
                    ("The BasePass report records a masked "
                     "material-slot population of abcde scanned "
                     "components."))

tmp = make_fixture()
mutate_trace(tmp, lambda trace: trace["evaluations"][2].__setitem__(
    "bindingTrace", []))
contract = build_in(tmp)
fact = contract["triggeredResults"][2]["factClaims"][0]
check("binding: missing binding -> binding_unavailable, no text",
      contract["resultStatus"] == "completed"
      and fact["materializationStatus"] == "binding_unavailable"
      and fact["text"] is None
      and "FACT_BINDING_UNAVAILABLE" in contract["reasonCodes"])

# I/J: forced text on degraded facts must trip factMaterializationSafe
for summary, label in (({"kind": "string", "stringLength": 12,
                         "value": "ab..."}, "truncated string"),
                       ({"kind": "array", "arrayLength": 3}, "array")):
    tmp = make_fixture()
    mutate_trace(tmp, lambda trace, s=summary: trace["evaluations"][2][
        "bindingTrace"][0].__setitem__("valueSummary", s))
    degraded = build_in(tmp)
    forced = copy.deepcopy(degraded)
    forced["triggeredResults"][2]["factClaims"][0]["text"] = "forced"
    flags, _ = builder._validate_contract(forced, real_registry,
                                          load_json(os.path.join(
                                              tmp, "rule_evaluation_trace.json")))
    check("binding: forced text on %s -> factMaterializationSafe false"
          % label, flags["factMaterializationSafe"] is False)

# ---------------------------------------------------------------------------
# 6. 14.3.1 synthetic claim-axis fixtures (causal vs measured cost)
# ---------------------------------------------------------------------------

CAUSAL_RULE = {
    "ruleId": "renderdoc.x_causal_correlate",
    "version": 1,
    "enabled": True,
    "domain": "renderdoc",
    "scope": "object",
    "purpose": ("Detect that a UE object configuration correlates "
                "with a RenderDoc action in this capture. Correlation "
                "is an attribution axis, never a cost or bottleneck "
                "claim."),
    "evidenceLevel": "correlated",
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
        "resultCode": "causal_object_correlate",
        "claimLevel": "causal_signal",
        "signalType": "causal_attribution",
        "factTemplates": ["A UE object configuration correlates with "
                          "a RenderDoc action in this capture."],
        "recommendationKeys": ["review_correlated_action"],
    },
    "claimBoundary": {
        "requiresTiming": False,
        "requiresObjectCorrelation": True,
        "populationClaimAllowed": False,
        "causalClaimAllowed": True,
    },
    "recommendationPolicy": {
        "recommendationsAreNotAutoFixes": True,
        "recommendationInterpretation":
            "deferred_to_llm_or_recommendation_registry",
    },
}

CAUSAL_EVAL = {
    "ruleId": "renderdoc.x_causal_correlate",
    "version": 1,
    "domain": "renderdoc",
    "scope": "object",
    "ruleStatus": "triggered",
    "truthValue": "TRUE",
    "evidenceLevel": "correlated",
    "claimLevel": "causal_signal",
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
        "resultCode": "causal_object_correlate",
        "signalType": "causal_attribution",
        "recommendationKeys": ["review_correlated_action"],
    },
}

MEASURED_RULE = {
    "ruleId": "renderdoc.x_measured_cost_sample",
    "version": 1,
    "enabled": True,
    "domain": "renderdoc",
    "scope": "timing",
    "purpose": ("Detect measured GPU timing evidence for a pass. "
                "Measured cost is the only axis that licenses cost "
                "statements."),
    "evidenceLevel": "measured_timing",
    "evidenceRequirements": [{
        "source": "performance_report",
        "path": "status.gpuTimingAvailable",
        "required": True,
        "expectedType": "boolean|null",
        "semantics": "Measured timing availability gate.",
    }],
    "bindings": {},
    "conditions": {"op": "all", "conditions": [{
        "op": "eq",
        "left": {"evidence": "performance_report",
                 "path": "status.gpuTimingAvailable"},
        "right": {"literal": True}}]},
    "result": {
        "resultCode": "measured_gpu_timing_recorded",
        "claimLevel": "measured_cost_signal",
        "signalType": "measured_cost",
        "factTemplates": ["Measured GPU timing evidence is available "
                          "for this pass."],
        "recommendationKeys": ["review_measured_timing"],
    },
    "claimBoundary": {
        "requiresTiming": True,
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

MEASURED_EVAL = {
    "ruleId": "renderdoc.x_measured_cost_sample",
    "version": 1,
    "domain": "renderdoc",
    "scope": "timing",
    "ruleStatus": "triggered",
    "truthValue": "TRUE",
    "evidenceLevel": "measured_timing",
    "claimLevel": "measured_cost_signal",
    "requirementTrace": [{
        "source": "performance_report",
        "path": "status.gpuTimingAvailable",
        "expectedType": "boolean|null",
        "required": True,
        "evidenceState": "resolved",
        "valueSummary": {"kind": "boolean", "value": True},
        "reasonCode": None,
    }],
    "conditionTrace": {"op": "all", "children": [{
        "index": 0, "truthValue": "TRUE", "trace": {
            "operator": "eq", "source": "performance_report",
            "path": "status.gpuTimingAvailable",
            "expectedType": "boolean|null",
            "observedValue": {"kind": "boolean", "value": True},
            "evidenceState": "resolved", "truthValue": "TRUE"}}],
        "truthValue": "TRUE"},
    "bindingTrace": [],
    "unknownReasonCodes": [],
    "resultRef": {
        "resultCode": "measured_gpu_timing_recorded",
        "signalType": "measured_cost",
        "recommendationKeys": ["review_measured_timing"],
    },
}


def make_synthetic_fixture(rule, evaluation):
    """Real fixture + one appended synthetic rule/evaluation pair."""
    tmp = make_fixture()

    def add_rule(registry):
        registry["rules"].append(copy.deepcopy(rule))

    def add_eval(trace):
        trace["evaluations"].append(copy.deepcopy(evaluation))
        trace["summary"]["enabledRules"] = len(trace["evaluations"])
        trace["summary"]["triggeredCount"] += 1

    mutate_registry(tmp, add_rule)
    mutate_trace(tmp, add_eval)
    return tmp


def entry_by_id(contract, group, rule_id):
    return [entry for entry in contract[group]
            if entry["ruleId"] == rule_id][0]


causal_tmp = make_synthetic_fixture(CAUSAL_RULE, CAUSAL_EVAL)
causal_contract = build_in(causal_tmp)
causal_registry = load_json(os.path.join(
    causal_tmp, "performance_rule_registry.json"))
causal_trace = load_json(os.path.join(
    causal_tmp, "rule_evaluation_trace.json"))
causal_entry = entry_by_id(causal_contract, "triggeredResults",
                           "renderdoc.x_causal_correlate")
check("causal fixture: completed + causalStatementAllowed true "
      "+ cost/bottleneck blocked (sections 2-6)",
      causal_contract["resultStatus"] == "completed"
      and causal_entry["statementContract"]["causalStatementAllowed"]
      is True
      and causal_entry["statementContract"]["allowedStatementClass"]
      == "causal_statement_allowed"
      and "no_bottleneck_claim" in causal_entry["consumerRestrictions"]
      and "no_gpu_cost_claim" in causal_entry["consumerRestrictions"]
      and "no_causal_claim" not in causal_entry["consumerRestrictions"])
check("causal fixture: all 45 validation flags true, no problems",
      all(causal_contract["validation"][name] is True
          for name in builder.ORDERED_FLAG_NAMES)
      and causal_contract["validation"]["problems"] == [])

causal_injected = copy.deepcopy(causal_contract)
causal_injected["triggeredResults"][-1]["factClaims"][0]["text"] = \
    "this is the GPU bottleneck"
flags, _ = builder._validate_contract(causal_injected, causal_registry,
                                      causal_trace)
check("causal cost injection -> noCostEscalation false (section 7)",
      flags["noCostEscalation"] is False)

measured_tmp = make_synthetic_fixture(MEASURED_RULE, MEASURED_EVAL)
measured_contract = build_in(measured_tmp)
measured_entry = entry_by_id(measured_contract, "triggeredResults",
                             "renderdoc.x_measured_cost_sample")
check("measured fixture: cost axis licensed, causal axis still "
      "blocked (section 8)",
      measured_contract["resultStatus"] == "completed"
      and measured_entry["consumerRestrictions"]
      == ["no_causal_claim", "no_population_claim"]
      and "no_bottleneck_claim"
      not in measured_entry["consumerRestrictions"]
      and "no_gpu_cost_claim"
      not in measured_entry["consumerRestrictions"]
      and measured_entry["statementContract"]["allowedStatementClass"]
      == "measured_cost_statement_allowed"
      and measured_entry["statementContract"]["causalStatementAllowed"]
      is False)
check("measured fixture: all 45 validation flags true, no problems",
      all(measured_contract["validation"][name] is True
          for name in builder.ORDERED_FLAG_NAMES)
      and measured_contract["validation"]["problems"] == [])

outputs = [json.dumps(build_in(causal_tmp), ensure_ascii=False,
                      indent=2, sort_keys=True) for _ in range(10)]
check("causal fixture determinism 10x byte-stable",
      len(set(outputs)) == 1)

# ---------------------------------------------------------------------------
# 7. Skipped rule handling (section 51)
# ---------------------------------------------------------------------------

tmp = make_fixture()


def disable_attribution(reg):
    reg["rules"][4]["enabled"] = False


def skip_attribution(trace):
    trace["evaluations"] = [e for e in trace["evaluations"]
                            if e["ruleId"]
                            != "renderdoc.object_attribution_missing"]
    trace["skippedRules"] = [{
        "ruleId": "renderdoc.object_attribution_missing",
        "reasonCode": "RULE_DISABLED"}]


mutate_registry(tmp, disable_attribution)
mutate_trace(tmp, skip_attribution)
contract = build_in(tmp)
check("skipped rules: exact disabled mapping (ruleId/version/"
      "RULE_DISABLED)",
      contract["resultStatus"] == "completed"
      and contract["skippedRules"] == [{
          "registryIndex": 4, "ruleId":
          "renderdoc.object_attribution_missing", "version": 1,
          "reasonCode": "RULE_DISABLED"}])
check("skipped rules: not in triggered/unknown/not-triggered",
      "renderdoc.object_attribution_missing" not in [
          item["ruleId"] for item in contract["allRuleResults"]]
      and contract["resultSummary"]["skippedCount"] == 1
      and contract["resultSummary"]["totalEnabledRules"] == 4)

# ---------------------------------------------------------------------------
# 8. 14.3.1 contract hardening corruption (named flags must flip)
# ---------------------------------------------------------------------------

injection_case("A: allRuleResults order reversed",
               lambda c: c["allRuleResults"].reverse(),
               "allRuleResultsOrderValid")
injection_case("B: resultRef index out of range",
               lambda c: c["allRuleResults"][0].__setitem__(
                   "resultRef", "triggered:999"),
               "resultRefsValid")
injection_case("partition: triggered entry duplicated",
               lambda c: c["triggeredResults"].append(
                   copy.deepcopy(c["triggeredResults"][0])),
               "resultClassPartitionValid")
injection_case("metadata: triggered resultCode corruption",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "resultCode", "other"),
               "resultMetadataPreserved")
injection_case("metadata: triggered claimLevel corruption",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "claimLevel", "fact"),
               "resultMetadataPreserved")
injection_case("metadata: triggered evidenceLevel corruption",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "evidenceLevel", "measured_timing"),
               "resultMetadataPreserved")
injection_case("metadata: unknown resultCode corruption",
               lambda c: c["unknownResults"][0].__setitem__(
                   "resultCode", "other"),
               "resultMetadataPreserved")
injection_case("lineage: fake unknown reason code injected",
               lambda c: c["unknownResults"][0]["unknownReasonCodes"]
               .append("FAKE_REASON"),
               "unknownReasonLineageValid")
injection_case("lineage: unknown reason code deleted",
               lambda c: c["unknownResults"][0]["unknownReasonCodes"]
               .pop(),
               "unknownReasonLineageValid")
injection_case("lineage: evidence gap path tampered",
               lambda c: c["unknownResults"][0]["evidenceGaps"][0]
               .__setitem__("path", "other.path"),
               "evidenceGapLineageValid")
injection_case("lineage: claim prerequisite gap injected",
               lambda c: c["unknownResults"][0].__setitem__(
                   "claimPrerequisiteGaps",
                   [{"prerequisite": "requiresTiming",
                     "state": "unmet"}]),
               "claimPrerequisiteGapValid")
injection_case("lineage: evidenceRefs tampered",
               lambda c: c["triggeredResults"][0]["evidenceRefs"]
               .append({"source": "x", "path": "y",
                        "evidenceState": "z"}),
               "evidenceRefsLineageValid")
injection_case("summary: triggeredCount +1",
               lambda c: c["resultSummary"].__setitem__(
                   "triggeredCount", 5),
               "resultSummaryArithmeticValid")
injection_case("summary: recommendationKeyCount wrong",
               lambda c: c["resultSummary"].__setitem__(
                   "recommendationKeyCount", 0),
               "resultSummaryArithmeticValid")
injection_case("summary: materializedFactCount wrong",
               lambda c: c["resultSummary"].__setitem__(
                   "materializedFactCount", 0),
               "resultSummaryArithmeticValid")
injection_case("restrictions: investigation drops no_gpu_cost_claim",
               lambda c: c["triggeredResults"][0].__setitem__(
                   "consumerRestrictions",
                   [r for r in c["triggeredResults"][0][
                       "consumerRestrictions"]
                    if r != "no_gpu_cost_claim"]),
               "consumerRestrictionsValid")
injection_case("statement: allowedStatementClass rewritten",
               lambda c: c["triggeredResults"][0]["statementContract"]
               .__setitem__("allowedStatementClass",
                            "measured_cost_statement_allowed"),
               "statementContractValid")

causal_corrupt = copy.deepcopy(causal_contract)
causal_corrupt["triggeredResults"][-1]["consumerRestrictions"].remove(
    "no_bottleneck_claim")
flags, _ = builder._validate_contract(causal_corrupt, causal_registry,
                                      causal_trace)
check("restrictions: causal drops no_bottleneck_claim -> "
      "consumerRestrictionsValid false",
      flags["consumerRestrictionsValid"] is False)

tmp = make_fixture()
mutate_registry(tmp, disable_attribution)
mutate_trace(tmp, skip_attribution)
skipped_contract = build_in(tmp)
skipped_registry = load_json(os.path.join(
    tmp, "performance_rule_registry.json"))
skipped_trace = load_json(os.path.join(
    tmp, "rule_evaluation_trace.json"))
corrupt = copy.deepcopy(skipped_contract)
corrupt["skippedRules"] = []
flags, _ = builder._validate_contract(corrupt, skipped_registry,
                                      skipped_trace)
check("C: skipped disabled rule deleted -> skippedRulesValid false",
      flags["skippedRulesValid"] is False)

# result-status-gated invariants (computed on the final artifact)
all_true = {name: True for name in builder.ORDERED_FLAG_NAMES}
gated = builder._status_gated_flags(real_contract, [], all_true)
check("status gates: real completed contract all true",
      all(gated.values()))
bad_codes = corrupted()
bad_codes["reasonCodes"] = ["RESULT_READY", "REGISTRY_INVALID"]
gated = builder._status_gated_flags(bad_codes, [], all_true)
check("status gates: completed + unknown reason code -> "
      "reasonCodesValid false", gated["reasonCodesValid"] is False)
with_problems = corrupted()
gated = builder._status_gated_flags(with_problems, ["fake problem"],
                                    all_true)
check("status gates: completed with problems -> "
      "completedHasNoValidationProblems false",
      gated["completedHasNoValidationProblems"] is False)
bad_invalid = corrupted()
bad_invalid["resultStatus"] = "invalid"
bad_invalid["reasonCodes"] = ["RESULT_READY"]
gated = builder._status_gated_flags(bad_invalid, [], all_true)
check("status gates: invalid with RESULT_READY -> "
      "reasonCodesValid false", gated["reasonCodesValid"] is False)
publishing_invalid = corrupted()
publishing_invalid["resultStatus"] = "invalid"
publishing_invalid["reasonCodes"] = ["REGISTRY_INVALID"]
publishing_invalid["triggeredResults"] = [
    copy.deepcopy(real_contract["triggeredResults"][0])]
gated = builder._status_gated_flags(publishing_invalid, [], all_true)
check("status gates: invalid with claims -> "
      "invalidPublishesNoClaims false",
      gated["invalidPublishesNoClaims"] is False)

# problems gating: all flags true but one problem must still fail
# closed (sections 9-10, 43)
tmp = make_fixture()
original_validate = builder._validate_contract


def fake_validate(contract, registry, trace):
    return ({name: True for name in builder.CONTRACT_FLAG_NAMES},
            ["injected contract problem"])


builder._validate_contract = fake_validate
try:
    contract = build_in(tmp)
finally:
    builder._validate_contract = original_validate
check("problems gating: all flags true + one problem -> invalid",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"]
      == ["RESULT_CONTRACT_VALIDATION_FAILED"]
      and any("injected contract problem" in problem
              for problem in contract["validation"]["problems"]))

# end-to-end structural gating: corrupted materialization must not
# complete (section 37)
tmp = make_fixture()
original_materialize = builder._materialize_contract


def corrupted_materialize(registry, trace, snapshot_id, registry_sha,
                          trace_sha, registry_raw, trace_raw):
    contract = original_materialize(
        registry, trace, snapshot_id, registry_sha, trace_sha,
        registry_raw, trace_raw)
    contract["allRuleResults"].reverse()
    return contract


builder._materialize_contract = corrupted_materialize
try:
    contract = build_in(tmp)
finally:
    builder._materialize_contract = original_materialize
check("structural gating: broken order -> invalid + no claims",
      contract["resultStatus"] == "invalid"
      and contract["reasonCodes"]
      == ["RESULT_CONTRACT_VALIDATION_FAILED"]
      and contract["triggeredResults"] == []
      and contract["allRuleResults"] == []
      and contract["validation"]["allRuleResultsOrderValid"] is False)

# ---------------------------------------------------------------------------
# 9. Fixture determinism + cleanup
# ---------------------------------------------------------------------------

tmp = make_fixture()
outputs = [json.dumps(build_in(tmp), ensure_ascii=False, indent=2,
                      sort_keys=True) for _ in range(10)]
check("fixture determinism 10x byte-stable", len(set(outputs)) == 1)

for tmp in tmp_dirs:
    shutil.rmtree(tmp, ignore_errors=True)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
