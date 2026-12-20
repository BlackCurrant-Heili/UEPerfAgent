#!/usr/bin/env python3
r"""rule_engine.py - 14.1 Rule Schema / Registry Core (14.1.1
hardened).

Defines the deterministic Rule machine contract only. 14.1 does NOT
evaluate rules, does NOT read evidence artifacts, and never outputs
bottleneck / severity / optimization recommendations.

14.1.1 hardening:
  - claimBoundary semantics: requiresTiming / requiresObjectCorrelation
    are claim PREREQUISITES (not topic mentions). Missing-correlation
    detection rules must not require correlation.
  - exists / is_null / non_empty / missing semantics locked in the
    registry contract (three-valued future evaluation).
  - condition bindings / evidence references / binding sources must
    all be declared in evidenceRequirements.
  - literal types fully validated (scalars + scalar arrays only, no
    object literals, finite numbers only).
  - operator/type compatibility checked at schema time.
  - top-level enums/whitelists must exactly match the engine
    constants (drift fails the registry).
  - strict schemas for rules / results / claim boundaries /
    recommendation policy / requirements / bindings / conditions.
  - ruleSemanticConsistency via declarative detectsEvidenceAbsence
    metadata.
"""

import argparse
import json
import math
import os
import re
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

OPERATORS = (
    "exists", "not_exists", "eq", "neq", "is_true", "is_false",
    "is_null", "not_null", "gt", "gte", "lt", "lte", "in", "not_in",
    "contains", "not_contains", "is_empty", "non_empty",
    "all", "any", "not")

COMPOSITE_OPERATORS = ("all", "any", "not")
UNARY_LEAF_OPERATORS = ("exists", "not_exists", "is_true", "is_false",
                        "is_null", "not_null", "is_empty", "non_empty")
NUMERIC_OPERATORS = ("gt", "gte", "lt", "lte")

EVIDENCE_SOURCES = (
    "performance_report", "performance_snapshot",
    "shadow_report", "foliage_report", "basepass_report",
    "translucency_report", "postprocess_report",
    "renderdoc_analysis_plan", "renderdoc_drilldown_plan",
    "renderdoc_execution_budget_plan", "renderdoc_strategy_bundle",
    "measured_timing_evidence")

REPRESENTATIVE_SOURCES = (
    "renderdoc_drilldown_plan", "renderdoc_execution_budget_plan")

DOMAINS = ("scene", "shadow", "foliage", "basepass", "translucency",
           "postprocess", "renderdoc")

SCOPES = ("scene_configuration", "scene_structural",
          "capture_structural", "pass", "subsystem", "candidate",
          "object", "material", "timing")

RULE_STATUS_ENUM = ("triggered", "not_triggered", "unknown", "invalid")

EVIDENCE_LEVELS = ("configuration", "structural", "correlated",
                   "measured_timing")

CLAIM_LEVELS = ("fact", "investigation_signal", "diagnostic_signal",
                "measured_cost_signal", "causal_signal")

THRESHOLD_TYPES = ("configuration_policy", "structural_policy",
                   "measured_budget")
THRESHOLD_SOURCES = ("project_policy", "engine_guideline",
                     "user_budget", "measured_baseline")

THRESHOLD_METADATA_ENUMS = {
    "thresholdType": list(THRESHOLD_TYPES),
    "thresholdSource": list(THRESHOLD_SOURCES),
}

# Fixed operator semantics contract (registry must carry this exact
# object; 14.2 may not reinterpret it).
OPERATOR_SEMANTICS = {
    "exists": (
        "TRUE when the source is readable AND the path resolves, even "
        "if the value is null / 0 / false / empty string / empty "
        "array. FALSE otherwise."),
    "not_exists": "TRUE only when the source/path cannot be resolved.",
    "is_null": (
        "TRUE when the path exists and the value is null. UNKNOWN "
        "when the path is missing."),
    "not_null": (
        "TRUE when the path exists and the value is not null. UNKNOWN "
        "when the path is missing."),
    "is_empty": (
        "TRUE when the path exists, the value is array|string and "
        "len(value) == 0. UNKNOWN on null / missing / type mismatch."),
    "non_empty": (
        "TRUE when the path exists, the value is array|string and "
        "len(value) > 0. UNKNOWN on null / missing / type mismatch."),
    "in": "left evidence scalar; right literal array; TRUE when the "
          "left value is an element of the right array.",
    "contains": (
        "left evidence array|string; right scalar/string literal; "
        "TRUE when the left value contains the right value."),
    "all": (
        "ANY FALSE -> FALSE; else ANY UNKNOWN -> UNKNOWN; else TRUE."),
    "any": (
        "ANY TRUE -> TRUE; else ANY UNKNOWN -> UNKNOWN; else FALSE."),
    "not": "TRUE -> FALSE; FALSE -> TRUE; UNKNOWN -> UNKNOWN.",
    "comparison": (
        "All ordinary comparisons: source missing / path missing / "
        "type mismatch -> UNKNOWN, never FALSE."),
    "missingIsNotNull": (
        "A missing path is not a null value. is_null on a missing "
        "path is UNKNOWN."),
}

FORBIDDEN_EXPRESSION_TOKENS = ("__import__", "eval", "exec", "lambda",
                               "os.system", "subprocess", "open(",
                               "import ")

DOT_PATH_RE = re.compile(
    r"^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)*$")
IDENTIFIER_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# Fact-template placeholders reference rule-declared bindings, which
# may be camelCase.
BINDING_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

FORBIDDEN_RESULT_FIELDS = (
    "severity", "performanceSeverity", "bottleneckScore",
    "performanceScore", "confidence", "gpuCost", "estimatedGpuCost",
    "recommendationText", "fixInstruction", "consoleCommand", "autoFix")

COST_SIGNAL_TOKENS = ("gpu cost", "slow", "expensive", "bottleneck",
                      "highest cost", "costliest")

RULE_REQUIRED_KEYS = ("ruleId", "version", "enabled", "domain", "scope",
                      "purpose", "evidenceLevel",
                      "evidenceRequirements", "bindings", "conditions",
                      "result", "claimBoundary", "recommendationPolicy")
RULE_ALLOWED_EXTRA_KEYS = ("detectsEvidenceAbsence", "notes")
RESULT_REQUIRED_KEYS = ("resultCode", "claimLevel", "signalType",
                        "factTemplates", "recommendationKeys")
CLAIM_BOUNDARY_KEYS = ("requiresTiming", "requiresObjectCorrelation",
                       "populationClaimAllowed", "causalClaimAllowed")
REQUIREMENT_KEYS = ("source", "path", "required", "expectedType",
                    "semantics")
BINDING_KEYS = ("source", "path")
EXPECTED_TYPES = ("boolean|null", "boolean", "integer|null", "integer",
                  "number|null", "number", "string|null", "string",
                  "array|null", "array")
NUMERIC_EXPECTED = ("integer|null", "integer", "number|null", "number")
BOOLEAN_EXPECTED = ("boolean|null", "boolean")
ARRAY_STRING_EXPECTED = ("array|null", "array", "string|null", "string")

LEAF_ALLOWED_KEYS = {"op", "left", "right", "thresholdType",
                     "thresholdSource", "rationaleCode"}
COMPOSITE_ALL_ANY_KEYS = {"op", "conditions"}
COMPOSITE_NOT_KEYS = {"op", "condition"}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load_registry(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iter_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _iter_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_strings(child)


def _iter_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _iter_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_keys(child)


def _valid_literal(value):
    """Scalars + scalar arrays only. Object literals are forbidden.
    Numbers must be finite (NaN / Infinity rejected)."""
    if value is None:
        return True
    if isinstance(value, bool):
        return True
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, str):
        return True
    if isinstance(value, list):
        return all(_valid_literal(item) for item in value)
    return False


# ---------------------------------------------------------------------------
# Condition tree validation
# ---------------------------------------------------------------------------

def validate_condition_tree(node, requirements, bindings, problems,
                            context):
    if not isinstance(node, dict):
        problems.append("%s: condition node not an object" % context)
        return False
    op = node.get("op")
    if op not in OPERATORS:
        problems.append("%s: unknown operator %r" % (context, op))
        return False

    # exact shape enforcement
    if op in ("all", "any"):
        if set(node.keys()) != COMPOSITE_ALL_ANY_KEYS:
            problems.append("%s: %s must have exactly {op, conditions}"
                            % (context, op))
            return False
        conditions = node.get("conditions")
        if not isinstance(conditions, list) or not conditions:
            problems.append("%s: %s requires non-empty conditions"
                            % (context, op))
            return False
        for index, child in enumerate(conditions):
            validate_condition_tree(
                child, requirements, bindings, problems,
                "%s.conditions[%d]" % (context, index))
        return True
    if op == "not":
        if set(node.keys()) != COMPOSITE_NOT_KEYS:
            problems.append("%s: not must have exactly {op, condition}"
                            % context)
            return False
        child = node.get("condition")
        if not isinstance(child, dict):
            problems.append("%s: not requires a condition object"
                            % context)
            return False
        validate_condition_tree(child, requirements, bindings, problems,
                                "%s.condition" % context)
        return True

    # leaf
    extra = set(node.keys()) - LEAF_ALLOWED_KEYS
    if extra:
        problems.append("%s: illegal leaf keys %s"
                        % (context, sorted(extra)))
        return False
    left = node.get("left")
    if not isinstance(left, dict):
        problems.append("%s: leaf condition needs a left object"
                        % context)
        return False
    unary = op in UNARY_LEAF_OPERATORS
    right = node.get("right")
    if not unary and not isinstance(right, dict):
        problems.append("%s: leaf %s needs a right object"
                        % (context, op))
        return False

    # left: exactly one of evidence / binding, both declared
    left_keys = set(left.keys())
    if "evidence" in left and "binding" in left:
        problems.append("%s: left has both evidence and binding"
                        % context)
        return False
    if "evidence" not in left and "binding" not in left:
        problems.append("%s: left must reference evidence or binding"
                        % context)
        return False
    if left_keys - {"evidence", "binding", "path"}:
        problems.append("%s: illegal left keys %s"
                        % (context, sorted(left_keys
                                           - {"evidence", "binding",
                                              "path"})))
        return False
    source = left.get("evidence")
    path = left.get("path")
    if "binding" in left:
        name = left["binding"]
        if name not in bindings:
            problems.append("%s: undeclared binding %r"
                            % (context, name))
            return False
        source = bindings[name].get("source")
        path = bindings[name].get("path")
    if not isinstance(source, str) or source not in EVIDENCE_SOURCES:
        problems.append("%s: unknown evidence source %r"
                        % (context, source))
        return False
    if not isinstance(path, str) or not DOT_PATH_RE.match(path):
        problems.append("%s: illegal evidence path %r"
                        % (context, path))
        return False
    if (source, path) not in requirements:
        problems.append("%s: evidence reference (%s, %s) not declared "
                        "in evidenceRequirements" % (context, source,
                                                     path))
        return False
    expected_type = requirements[(source, path)]

    # literal validation on the right side
    if not unary:
        literal = right.get("literal")
        if "literal" not in right:
            problems.append("%s: leaf %s requires a right literal"
                            % (context, op))
            return False
        if not _valid_literal(literal):
            problems.append("%s: invalid literal (object or non-finite "
                            "number)" % context)
            return False
        # operator / type compatibility
        if op in NUMERIC_OPERATORS:
            if expected_type not in NUMERIC_EXPECTED:
                problems.append("%s: numeric op on non-numeric "
                                "expectedType %r" % (context,
                                                     expected_type))
            if not isinstance(literal, (int, float)) \
                    or isinstance(literal, bool):
                problems.append("%s: numeric op needs a numeric "
                                "literal" % context)
        if op in ("is_empty", "non_empty", "contains", "not_contains"):
            if expected_type not in ARRAY_STRING_EXPECTED:
                problems.append("%s: %s on incompatible expectedType "
                                "%r" % (context, op, expected_type))
        if op in ("is_true", "is_false"):
            if expected_type not in BOOLEAN_EXPECTED:
                problems.append("%s: %s on non-boolean expectedType "
                                "%r" % (context, op, expected_type))
        if op in ("in", "not_in"):
            if not isinstance(literal, list):
                problems.append("%s: %s needs a right array literal"
                                % (context, op))
        if op in ("eq", "neq"):
            if expected_type in BOOLEAN_EXPECTED \
                    and isinstance(literal, str):
                problems.append("%s: string literal against boolean "
                                "expectedType (no string coercion)"
                                % context)
        # numeric threshold metadata
        if op in NUMERIC_OPERATORS and isinstance(literal, (int, float)) \
                and not isinstance(literal, bool):
            for field, allowed in (("thresholdType", THRESHOLD_TYPES),
                                   ("thresholdSource",
                                    THRESHOLD_SOURCES)):
                if node.get(field) not in allowed:
                    problems.append(
                        "%s: numeric threshold lacks valid %s"
                        % (context, field))
            if not isinstance(node.get("rationaleCode"), str) \
                    or not node["rationaleCode"]:
                problems.append("%s: numeric threshold lacks "
                                "rationaleCode" % context)
    else:
        if op in ("is_empty", "non_empty") \
                and expected_type not in ARRAY_STRING_EXPECTED:
            problems.append("%s: %s on incompatible expectedType %r"
                            % (context, op, expected_type))
        if op in ("is_true", "is_false") \
                and expected_type not in BOOLEAN_EXPECTED:
            problems.append("%s: %s on non-boolean expectedType %r"
                            % (context, op, expected_type))

    # injection protection (defense in depth only)
    for text in _iter_strings(node):
        lower = text.lower()
        for token in FORBIDDEN_EXPRESSION_TOKENS:
            if token in lower:
                problems.append("%s: forbidden expression token %r"
                                % (context, token))
    return True


# ---------------------------------------------------------------------------
# Registry validation
# ---------------------------------------------------------------------------

def validate_registry(registry):
    flags = {}
    problems = []

    flags["schemaVersion"] = registry.get("schemaVersion") == 1
    flags["registryType"] = registry.get("registryType") \
        == "taagent_performance_rules"
    if not flags["schemaVersion"]:
        problems.append("schemaVersion != 1")
    if not flags["registryType"]:
        problems.append("registryType mismatch")

    # top-level enum / whitelist exact drift
    flags["supportedOperatorsValid"] = tuple(
        registry.get("supportedOperators", [])) == OPERATORS
    flags["supportedEvidenceSourcesValid"] = tuple(
        registry.get("supportedEvidenceSources", [])) == EVIDENCE_SOURCES
    flags["supportedDomainsValid"] = tuple(
        registry.get("supportedDomains", [])) == DOMAINS
    flags["supportedScopesValid"] = tuple(
        registry.get("supportedScopes", [])) == SCOPES
    flags["evidenceLevelEnumValid"] = tuple(
        registry.get("evidenceLevelEnum", [])) == EVIDENCE_LEVELS
    flags["claimLevelEnumValid"] = tuple(
        registry.get("claimLevelEnum", [])) == CLAIM_LEVELS
    flags["thresholdMetadataEnumsValid"] = registry.get(
        "thresholdMetadataEnums") == THRESHOLD_METADATA_ENUMS
    flags["ruleStatusEnumValid"] = tuple(
        registry.get("ruleStatusEnum", [])) == RULE_STATUS_ENUM
    flags["operatorSemanticsValid"] = registry.get(
        "operatorSemantics") == OPERATOR_SEMANTICS
    for name in ("supportedOperators", "supportedEvidenceSources",
                 "supportedDomains", "supportedScopes",
                 "evidenceLevelEnum", "claimLevelEnum",
                 "thresholdMetadataEnums", "ruleStatusEnum"):
        if not flags.get({
            "supportedOperators": "supportedOperatorsValid",
            "supportedEvidenceSources":
                "supportedEvidenceSourcesValid",
            "supportedDomains": "supportedDomainsValid",
            "supportedScopes": "supportedScopesValid",
            "evidenceLevelEnum": "evidenceLevelEnumValid",
            "claimLevelEnum": "claimLevelEnumValid",
            "thresholdMetadataEnums": "thresholdMetadataEnumsValid",
            "ruleStatusEnum": "ruleStatusEnumValid",
        }[name], True):
            problems.append("top-level %s drifted from engine "
                            "contract" % name)
    if not flags["operatorSemanticsValid"]:
        problems.append("operatorSemantics drifted from engine contract")

    rules = registry.get("rules")
    if not isinstance(rules, list):
        problems.append("rules missing/not a list")
        rules = []

    seen_ids = set()
    threshold_ok_all = True
    ids_unique = True
    versions_valid = True
    schema_valid = True
    domains_valid = True
    scopes_valid = True
    enabled_valid = True
    result_valid = True
    claim_levels_valid = True
    claim_boundaries_valid = True
    causal_protected = True
    timing_protected = True
    recommendation_valid = True
    recommendation_policy_valid = True
    evidence_sources_valid = True
    evidence_paths_valid = True
    condition_valid = True
    executable_ok = True
    condition_bindings_declared = True
    condition_evidence_declared = True
    binding_evidence_declared = True
    literal_types_valid = True
    op_type_compat = True
    result_ids_valid = True
    forbidden_fields_absent = True
    fact_template_valid = True
    claim_boundary_exact = True
    requirement_schema_valid = True
    binding_schema_valid = True
    semantic_consistency = True

    domain_rank = {d: i for i, d in enumerate(DOMAINS)}

    for rule in rules:
        rule_id = rule.get("ruleId", "<missing>")
        ctx = "rule.%s" % rule_id

        # rule exact schema
        missing = [k for k in RULE_REQUIRED_KEYS if k not in rule]
        extra = [k for k in rule if k not in RULE_REQUIRED_KEYS
                 and k not in RULE_ALLOWED_EXTRA_KEYS]
        if missing or extra:
            schema_valid = False
            problems.append("%s: rule schema missing=%s extra=%s"
                            % (ctx, missing, extra))

        if not isinstance(rule_id, str) or not rule_id \
                or rule_id in seen_ids:
            ids_unique = False
            problems.append("duplicate/missing ruleId %r" % rule_id)
        if rule_id:
            seen_ids.add(rule_id)
        version = rule.get("version")
        if not isinstance(version, int) or version < 1:
            versions_valid = False
            problems.append("%s: version invalid" % ctx)
        if rule.get("domain") not in DOMAINS:
            domains_valid = False
            problems.append("%s: illegal domain" % ctx)
        if rule.get("scope") not in SCOPES:
            scopes_valid = False
            problems.append("%s: illegal scope" % ctx)
        if rule.get("enabled") not in (True, False):
            enabled_valid = False
            problems.append("%s: enabled not bool" % ctx)

        evidence_level = rule.get("evidenceLevel")
        if evidence_level not in EVIDENCE_LEVELS:
            claim_levels_valid = False
            problems.append("%s: illegal evidenceLevel" % ctx)

        # evidence requirements (the dependency manifest)
        requirements = rule.get("evidenceRequirements")
        req_lookup = {}
        if not isinstance(requirements, list) or not requirements:
            evidence_sources_valid = False
            problems.append("%s: evidenceRequirements empty" % ctx)
        else:
            for index, req in enumerate(requirements):
                rctx = "%s.evidenceRequirements[%d]" % (ctx, index)
                if set(req.keys()) != set(REQUIREMENT_KEYS):
                    requirement_schema_valid = False
                    problems.append("%s: requirement schema mismatch"
                                    % rctx)
                source = req.get("source")
                if source not in EVIDENCE_SOURCES:
                    evidence_sources_valid = False
                    problems.append("%s: unknown source %r"
                                    % (rctx, source))
                path = req.get("path")
                if not isinstance(path, str) \
                        or not DOT_PATH_RE.match(path):
                    evidence_paths_valid = False
                    problems.append("%s: illegal path %r"
                                    % (rctx, path))
                if req.get("expectedType") not in EXPECTED_TYPES:
                    evidence_paths_valid = False
                    problems.append("%s: illegal expectedType %r"
                                    % (rctx, req.get("expectedType")))
                if req.get("required") not in (True, False):
                    evidence_sources_valid = False
                    problems.append("%s: required not bool" % rctx)
                if source and path:
                    req_lookup[(source, path)] = req.get("expectedType")
            representative = any(
                req.get("source") in REPRESENTATIVE_SOURCES
                for req in requirements)
            boundary = rule.get("claimBoundary") or {}
            if representative and boundary.get("populationClaimAllowed") \
                    is True:
                claim_boundaries_valid = False
                problems.append("%s: representative evidence with "
                                "populationClaimAllowed=true" % ctx)

        # bindings (declaration-backed)
        bindings = rule.get("bindings") or {}
        if not isinstance(bindings, dict):
            binding_schema_valid = False
            problems.append("%s: bindings not an object" % ctx)
            bindings = {}
        for name, binding in bindings.items():
            bctx = "%s.bindings.%s" % (ctx, name)
            if not isinstance(binding, dict) \
                    or set(binding.keys()) != set(BINDING_KEYS):
                binding_schema_valid = False
                problems.append("%s: binding schema mismatch" % bctx)
            source = binding.get("source")
            path = binding.get("path")
            if source not in EVIDENCE_SOURCES:
                evidence_sources_valid = False
                problems.append("%s: unknown binding source" % bctx)
            if not isinstance(path, str) \
                    or not DOT_PATH_RE.match(path):
                evidence_paths_valid = False
                problems.append("%s: illegal binding path" % bctx)
            if (source, path) not in req_lookup:
                binding_evidence_declared = False
                problems.append("%s: binding (%s, %s) not declared in "
                                "evidenceRequirements"
                                % (bctx, source, path))

        # conditions
        before = len(problems)
        validate_condition_tree(rule.get("conditions"), req_lookup,
                                bindings, problems, ctx)
        new_problems = problems[before:]
        if new_problems:
            condition_valid = False
        for problem in new_problems:
            if "unknown operator" in problem:
                pass  # captured via conditionTreeValid
            if "undeclared binding" in problem:
                condition_bindings_declared = False
            if "not declared in evidenceRequirements" in problem:
                condition_evidence_declared = False
            if "invalid literal" in problem:
                literal_types_valid = False
            if ("incompatible expectedType" in problem
                    or "non-numeric expectedType" in problem
                    or "non-boolean expectedType" in problem
                    or "needs a numeric literal" in problem
                    or "string literal against boolean" in problem
                    or "needs a right array literal" in problem):
                op_type_compat = False
            if "lacks valid threshold" in problem \
                    or "lacks rationaleCode" in problem:
                pass  # threshold metadata handled below
        # threshold metadata flag (dedicated; accumulated across rules)
        if any(("lacks valid threshold" in p
                or "lacks rationaleCode" in p) for p in new_problems):
            threshold_ok_all = False

        # result schema
        result = rule.get("result")
        if not isinstance(result, dict) \
                or any(k not in result for k in RESULT_REQUIRED_KEYS):
            result_valid = False
            problems.append("%s: result missing required keys" % ctx)
            result = {}
        if result.get("claimLevel") not in CLAIM_LEVELS:
            claim_levels_valid = False
            problems.append("%s: illegal claimLevel" % ctx)
        for field in ("resultCode", "signalType"):
            value = result.get(field)
            if not isinstance(value, str) \
                    or not IDENTIFIER_RE.match(value):
                result_ids_valid = False
                problems.append("%s: %s not a stable identifier"
                                % (ctx, field))
        templates = result.get("factTemplates")
        if not isinstance(templates, list):
            result_valid = False
            problems.append("%s: factTemplates not a list" % ctx)
            templates = []
        for template in templates:
            if not isinstance(template, str):
                fact_template_valid = False
                problems.append("%s: fact template not a string" % ctx)
                continue
            # placeholder syntax: exactly {name} with declared bindings
            for match in re.finditer(r"\{[^{}]*\}", template):
                ref = match.group(0)[1:-1]
                if not BINDING_NAME_RE.match(ref):
                    fact_template_valid = False
                    problems.append("%s: malformed placeholder %r"
                                    % (ctx, match.group(0)))
                elif ref not in bindings:
                    fact_template_valid = False
                    problems.append("%s: placeholder %r not declared"
                                    % (ctx, ref))
            for match in re.finditer(r"[{}]", re.sub(
                    r"\{[^{}]*\}", "", template)):
                fact_template_valid = False
                problems.append("%s: unbalanced brace in template"
                                % ctx)
        keys = result.get("recommendationKeys") or []
        if not isinstance(keys, list) or not keys:
            recommendation_valid = False
            problems.append("%s: recommendationKeys empty" % ctx)
        else:
            for key in keys:
                if not isinstance(key, str) \
                        or not IDENTIFIER_RE.match(key):
                    recommendation_valid = False
                    problems.append("%s: illegal recommendation key %r"
                                    % (ctx, key))
        for forbidden in FORBIDDEN_RESULT_FIELDS:
            if forbidden in _iter_keys(result) \
                    or forbidden in _iter_keys(rule):
                forbidden_fields_absent = False
                problems.append("%s: forbidden field %r present"
                                % (ctx, forbidden))

        # claim boundary exact schema
        boundary = rule.get("claimBoundary") or {}
        if set(boundary.keys()) != set(CLAIM_BOUNDARY_KEYS):
            claim_boundary_exact = False
            problems.append("%s: claimBoundary keys mismatch" % ctx)
        for field in CLAIM_BOUNDARY_KEYS:
            if boundary.get(field) not in (True, False):
                claim_boundaries_valid = False
                problems.append("%s: claimBoundary.%s not bool"
                                % (ctx, field))

        # recommendation policy
        policy = rule.get("recommendationPolicy") or {}
        if policy.get("recommendationsAreNotAutoFixes") is not True \
                or policy.get("recommendationInterpretation") \
                != "deferred_to_llm_or_recommendation_registry":
            recommendation_policy_valid = False
            problems.append("%s: recommendationPolicy contract "
                            "violated" % ctx)

        # causal protection
        if result.get("claimLevel") == "causal_signal":
            if boundary.get("requiresObjectCorrelation") is not True \
                    or boundary.get("causalClaimAllowed") is not True:
                causal_protected = False
                problems.append("%s: causal_signal without correlation/"
                                "causal prerequisites" % ctx)
        if boundary.get("causalClaimAllowed") is True \
                and result.get("claimLevel") != "causal_signal":
            claim_boundaries_valid = False
            problems.append("%s: causalClaimAllowed=true but "
                            "claimLevel != causal_signal" % ctx)

        # timing protection
        result_text = " ".join(_iter_strings(result)).lower()
        cost_signal = result.get("claimLevel") == "measured_cost_signal" \
            or any(token in result_text for token in COST_SIGNAL_TOKENS)
        if cost_signal:
            if boundary.get("requiresTiming") is not True \
                    or evidence_level != "measured_timing":
                timing_protected = False
                problems.append("%s: cost signal without requiresTiming/"
                                "measured_timing" % ctx)

        # semantic consistency via declarative metadata
        absence = rule.get("detectsEvidenceAbsence")
        if absence == "object_correlation" \
                and boundary.get("requiresObjectCorrelation") is True:
            semantic_consistency = False
            problems.append("%s: detects object-correlation absence "
                            "but requiresObjectCorrelation=true" % ctx)
        if absence == "gpu_timing" \
                and boundary.get("requiresTiming") is True:
            semantic_consistency = False
            problems.append("%s: detects timing absence but "
                            "requiresTiming=true" % ctx)

    # ordering: domain canonical order, then ruleId lexical
    ordered = sorted(rules, key=lambda r: (
        domain_rank.get(r.get("domain"), len(DOMAINS)),
        r.get("ruleId", "")))
    stable_ordering = [r.get("ruleId") for r in ordered] \
        == [r.get("ruleId") for r in rules]
    if not stable_ordering:
        problems.append("rules not in canonical order")

    flags.update({
        "ruleIdsUnique": ids_unique,
        "ruleVersionsValid": versions_valid,
        "ruleSchemaValid": schema_valid,
        "domainsValid": domains_valid,
        "scopesValid": scopes_valid,
        "enabledValid": enabled_valid,
        "operatorsValid": not any("unknown operator" in p
                                  for p in problems),
        "conditionTreeValid": condition_valid,
        "conditionBindingsDeclared": condition_bindings_declared,
        "conditionEvidenceDeclared": condition_evidence_declared,
        "bindingEvidenceDeclared": binding_evidence_declared,
        "evidenceSourcesValid": evidence_sources_valid,
        "evidencePathsValid": evidence_paths_valid,
        "requirementSchemaValid": requirement_schema_valid,
        "bindingSchemaValid": binding_schema_valid,
        "literalTypesValid": literal_types_valid,
        "operatorTypeCompatibility": op_type_compat,
        "resultSchemaValid": result_valid,
        "resultIdentifiersValid": result_ids_valid,
        "claimLevelsValid": claim_levels_valid,
        "claimBoundariesValid": claim_boundaries_valid,
        "claimBoundaryExactSchema": claim_boundary_exact,
        "causalRulesProtected": causal_protected,
        "timingRulesProtected": timing_protected,
        "thresholdMetadataValid": threshold_ok_all,
        "recommendationKeysValid": recommendation_valid,
        "recommendationPolicyValid": recommendation_policy_valid,
        "forbiddenResultFieldsAbsent": forbidden_fields_absent,
        "factTemplateSyntaxValid": fact_template_valid,
        "noExecutableExpressions": not any(
            "forbidden expression token" in p for p in problems),
        "stableOrdering": stable_ordering,
        "ruleSemanticConsistency": semantic_consistency,
    })
    return flags, problems


def canonicalize_rule(rule):
    return json.loads(json.dumps(rule, ensure_ascii=False, sort_keys=True))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return {
        "registry": os.path.join(root, "Tools", "TAAgent",
                                 "performance_rule_registry.json"),
        "output": os.path.join(root, "Saved", "TAAgent",
                               "rule_registry_validation.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="14.1 Rule Schema / Registry Core (14.1.1): "
                    "validates the deterministic rule registry "
                    "contract (no evaluation, no evidence reads).")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to performance_rule_registry.json.")
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path for rule_registry_validation.json.")
    args = parser.parse_args()

    registry = load_registry(args.registry)
    flags, problems = validate_registry(registry)
    status = "valid" if all(flags.values()) and not problems else "invalid"

    output = {
        "schemaVersion": 1,
        "reportType": "rule_registry_validation",
        "registryStatus": status,
        "ruleCount": len(registry.get("rules", [])),
        "enabledRuleCount": sum(
            1 for r in registry.get("rules", [])
            if r.get("enabled") is True),
        "domains": sorted({r.get("domain")
                           for r in registry.get("rules", [])}),
        "operators": list(OPERATORS),
        "validation": flags,
        "problems": problems,
    }

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(output, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("registryStatus: %s" % status)
    print("ruleCount: %d (enabled %d)"
          % (output["ruleCount"], output["enabledRuleCount"]))
    print("problems: %d" % len(problems))
    for problem in problems:
        print("  %s" % problem)
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
