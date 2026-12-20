#!/usr/bin/env python3
r"""run_rule_engine_tests.py - 14.1 Rule Registry test matrix.

Negative contract tests: unknown operator, expression injection,
duplicate rule IDs, unknown evidence source, illegal evidence path,
timing claim protection, causal claim protection, representative
population protection, threshold metadata. Plus 10x byte-stable
validation determinism. No evaluation, no evidence reads, no MCP.
"""

import copy
import importlib.util
import json
import os
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ENGINE_PATH = os.path.join(TOOLS, "rule_engine.py")
REGISTRY_PATH = os.path.join(TOOLS, "performance_rule_registry.json")

spec = importlib.util.spec_from_file_location("rule_engine", ENGINE_PATH)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

registry = json.load(open(REGISTRY_PATH, encoding="utf-8-sig"))

failures = []


def check(label, ok, detail=""):
    if not ok:
        failures.append("%s: %s" % (label, detail))
    print("%-58s %s" % (label, "PASS" if ok else "FAIL"))


def flags_of(mutated):
    flags, problems = engine.validate_registry(mutated)
    return flags, problems


# baseline valid
flags, problems = engine.validate_registry(registry)
check("baseline registry valid",
      all(flags.values()) and not problems)

# 1. unknown operator
mut = copy.deepcopy(registry)
mut["rules"][0]["conditions"]["conditions"][0]["op"] = "python_eval"
flags, _ = flags_of(mut)
check("unknown operator -> operatorsValid/conditionTreeValid false",
      flags["operatorsValid"] is False
      and flags["conditionTreeValid"] is False)

# 2. expression injection
mut = copy.deepcopy(registry)
mut["rules"][0]["conditions"]["conditions"][0]["right"]["literal"] = \
    "__import__('os').system('dir')"
flags, _ = flags_of(mut)
check("expression injection -> noExecutableExpressions false",
      flags["noExecutableExpressions"] is False)

# 3. duplicate rule id
mut = copy.deepcopy(registry)
mut["rules"].append(copy.deepcopy(mut["rules"][0]))
flags, _ = flags_of(mut)
check("duplicate rule id -> ruleIdsUnique false",
      flags["ruleIdsUnique"] is False)

# 4. unknown evidence source
mut = copy.deepcopy(registry)
mut["rules"][0]["evidenceRequirements"][0]["source"] = "random_file"
flags, _ = flags_of(mut)
check("unknown evidence source -> evidenceSourcesValid false",
      flags["evidenceSourcesValid"] is False)

# 5. illegal evidence path
mut = copy.deepcopy(registry)
mut["rules"][0]["evidenceRequirements"][0]["path"] = "foo[?(@.x>2)]"
flags, _ = flags_of(mut)
check("JSONPath filter path -> evidencePathsValid false",
      flags["evidencePathsValid"] is False)
mut = copy.deepcopy(registry)
mut["rules"][0]["evidenceRequirements"][0]["path"] = "../../file"
flags, _ = flags_of(mut)
check("path traversal -> evidencePathsValid false",
      flags["evidencePathsValid"] is False)

# 6. timing claim protection
mut = copy.deepcopy(registry)
mut["rules"][1]["result"]["claimLevel"] = "measured_cost_signal"
mut["rules"][1]["claimBoundary"]["requiresTiming"] = False
flags, _ = flags_of(mut)
check("measured_cost_signal without timing -> timingRulesProtected false",
      flags["timingRulesProtected"] is False)

# 7. causal claim protection
mut = copy.deepcopy(registry)
mut["rules"][1]["result"]["claimLevel"] = "causal_signal"
mut["rules"][1]["claimBoundary"]["requiresObjectCorrelation"] = False
mut["rules"][1]["claimBoundary"]["causalClaimAllowed"] = False
flags, _ = flags_of(mut)
check("causal_signal without correlation -> causalRulesProtected false",
      flags["causalRulesProtected"] is False)

# 8. representative population protection
mut = copy.deepcopy(registry)
mut["rules"][1]["evidenceRequirements"][0]["source"] = \
    "renderdoc_drilldown_plan"
mut["rules"][1]["claimBoundary"]["populationClaimAllowed"] = True
flags, _ = flags_of(mut)
check("representative source + population claim -> "
      "claimBoundariesValid false",
      flags["claimBoundariesValid"] is False)

# 9. threshold metadata
mut = copy.deepcopy(registry)
mut["rules"][2]["conditions"]["conditions"][0] = {
    "op": "gte",
    "left": {"evidence": "basepass_report",
             "path": "uePopulation.materialFeaturePopulations.masked"},
    "right": {"literal": 100},
}
flags, _ = flags_of(mut)
check("bare numeric threshold -> thresholdMetadataValid false",
      flags["thresholdMetadataValid"] is False)
# with metadata it passes
mut["rules"][2]["conditions"]["conditions"][0].update({
    "thresholdType": "structural_policy",
    "thresholdSource": "project_policy",
    "rationaleCode": "policy_demonstration",
})
flags, _ = flags_of(mut)
check("threshold with metadata -> thresholdMetadataValid true",
      flags["thresholdMetadataValid"] is True)

# undeclared binding in fact template
mut = copy.deepcopy(registry)
mut["rules"][2]["result"]["factTemplates"][0] = \
    "count {undeclaredCount} components"
flags, _ = flags_of(mut)
check("undeclared fact binding -> factTemplateSyntaxValid false",
      flags["factTemplateSyntaxValid"] is False)

# recommendation key policy
mut = copy.deepcopy(registry)
mut["rules"][0]["result"]["recommendationKeys"] = ["Not A Key!"]
flags, _ = flags_of(mut)
check("illegal recommendation key -> recommendationKeysValid false",
      flags["recommendationKeysValid"] is False)

# ---------------------------------------------------------------------------
# 14.1.1 negative tests A-P
# ---------------------------------------------------------------------------

# A. missing-correlation rule requiring correlation
mut = copy.deepcopy(registry)
for rule in mut["rules"]:
    if rule["ruleId"] == "renderdoc.object_attribution_missing":
        rule["claimBoundary"]["requiresObjectCorrelation"] = True
flags, _ = flags_of(mut)
check("A absence-detection + correlation prerequisite -> "
      "ruleSemanticConsistency false",
      flags["ruleSemanticConsistency"] is False)

# B. undeclared condition binding
mut = copy.deepcopy(registry)
mut["rules"][2]["conditions"]["conditions"][0]["left"] = {
    "binding": "undeclaredFoo"}
flags, _ = flags_of(mut)
check("B undeclared condition binding -> conditionBindingsDeclared false",
      flags["conditionBindingsDeclared"] is False)

# C. undeclared condition evidence
mut = copy.deepcopy(registry)
mut["rules"][2]["conditions"]["conditions"][0]["left"] = {
    "evidence": "basepass_report", "path": "foo.bar"}
flags, _ = flags_of(mut)
check("C undeclared condition evidence -> conditionEvidenceDeclared false",
      flags["conditionEvidenceDeclared"] is False)

# D. undeclared binding evidence
mut = copy.deepcopy(registry)
mut["rules"][2]["bindings"]["maskedCount"]["path"] = "foo.bar"
flags, _ = flags_of(mut)
check("D undeclared binding evidence -> bindingEvidenceDeclared false",
      flags["bindingEvidenceDeclared"] is False)

# E. object literal
mut = copy.deepcopy(registry)
mut["rules"][0]["conditions"]["conditions"][0]["right"] = {
    "literal": {"foo": "bar"}}
flags, _ = flags_of(mut)
check("E object literal -> literalTypesValid false",
      flags["literalTypesValid"] is False)

# F. numeric op on string evidence
mut = copy.deepcopy(registry)
mut["rules"][0]["conditions"]["conditions"][0]["op"] = "gt"
mut["rules"][0]["conditions"]["conditions"][0]["right"] = {"literal": 5}
flags, _ = flags_of(mut)
check("F numeric op on string expectedType -> "
      "operatorTypeCompatibility false",
      flags["operatorTypeCompatibility"] is False)

# G. is_true on integer evidence
mut = copy.deepcopy(registry)
mut["rules"][2]["conditions"]["conditions"][0]["op"] = "is_true"
flags, _ = flags_of(mut)
check("G is_true on integer expectedType -> operatorTypeCompatibility "
      "false",
      flags["operatorTypeCompatibility"] is False)

# H. top-level operator drift
mut = copy.deepcopy(registry)
mut["supportedOperators"] = mut["supportedOperators"][:-1]
flags, _ = flags_of(mut)
check("H top-level operator drift -> supportedOperatorsValid false",
      flags["supportedOperatorsValid"] is False)

# I. top-level source drift
mut = copy.deepcopy(registry)
mut["supportedEvidenceSources"] = mut["supportedEvidenceSources"] \
    + ["random_source"]
flags, _ = flags_of(mut)
check("I top-level source drift -> supportedEvidenceSourcesValid false",
      flags["supportedEvidenceSourcesValid"] is False)

# J. top-level claim enum drift
mut = copy.deepcopy(registry)
mut["claimLevelEnum"] = mut["claimLevelEnum"][:-1]
flags, _ = flags_of(mut)
check("J top-level claim enum drift -> claimLevelEnumValid false",
      flags["claimLevelEnumValid"] is False)

# K. missing result signalType
mut = copy.deepcopy(registry)
del mut["rules"][0]["result"]["signalType"]
flags, _ = flags_of(mut)
check("K missing signalType -> resultSchemaValid false",
      flags["resultSchemaValid"] is False)

# L. forbidden severity field
mut = copy.deepcopy(registry)
mut["rules"][0]["result"]["severity"] = "high"
flags, _ = flags_of(mut)
check("L forbidden severity field -> forbiddenResultFieldsAbsent false",
      flags["forbiddenResultFieldsAbsent"] is False)

# M. malformed fact placeholder
mut = copy.deepcopy(registry)
mut["rules"][2]["result"]["factTemplates"] = ["count {foo.bar} slots"]
flags, _ = flags_of(mut)
check("M malformed fact placeholder -> factTemplateSyntaxValid false",
      flags["factTemplateSyntaxValid"] is False)

# N. claimBoundary missing key
mut = copy.deepcopy(registry)
del mut["rules"][0]["claimBoundary"]["requiresTiming"]
flags, _ = flags_of(mut)
check("N claimBoundary missing key -> claimBoundaryExactSchema false",
      flags["claimBoundaryExactSchema"] is False)

# O. recommendationPolicy contract violation
mut = copy.deepcopy(registry)
mut["rules"][0]["recommendationPolicy"]["recommendationsAreNotAutoFixes"] \
    = False
flags, _ = flags_of(mut)
check("O recommendationPolicy violation -> recommendationPolicyValid "
      "false",
      flags["recommendationPolicyValid"] is False)

# P. extra executable condition key
mut = copy.deepcopy(registry)
mut["rules"][0]["conditions"]["conditions"][0]["expression"] = \
    "x > 3"
flags, _ = flags_of(mut)
check("P extra expression key -> conditionTreeValid false",
      flags["conditionTreeValid"] is False)

# ---------------------------------------------------------------------------
# Determinism 10x
# ---------------------------------------------------------------------------

outputs = []
for _ in range(10):
    flags, problems = engine.validate_registry(registry)
    outputs.append(json.dumps(flags, ensure_ascii=False, indent=2,
                              sort_keys=True))
check("validation determinism 10x byte-stable", len(set(outputs)) == 1)

print()
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)
sys.exit(1 if failures else 0)
