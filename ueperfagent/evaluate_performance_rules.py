#!/usr/bin/env python3
r"""evaluate_performance_rules.py - 14.2 Deterministic Rule Evaluation.

Registry + evidence -> deterministic evaluation trace. 100% Python, no
LLM, no MCP, no scene reads.

Contract notes (from 14.1 / 14.1.1):
  - three-valued logic: TRUE / FALSE / UNKNOWN; UNKNOWN is a legal
    result and never converted to not_triggered
  - MISSING (path absent) is not NULL (JSON null)
  - strict runtime typing: bool is never int, "1" is never 1
  - RenderDoc evidence is read ONLY from the committed immutable
    generation referenced by renderdoc_strategy_bundle.json, with
    sha256 verification; canonical aliases are non-authoritative
  - rules are evaluated in canonical registry order; no ruleId
    special cases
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

UNKNOWN_REASON_CODES = (
    "EVIDENCE_SOURCE_MISSING",
    "EVIDENCE_SOURCE_INVALID",
    "EVIDENCE_PATH_MISSING",
    "EVIDENCE_TYPE_MISMATCH",
    "REQUIRED_EVIDENCE_UNAVAILABLE",
    "CLAIM_PREREQUISITE_UNAVAILABLE",
    "INVALID_NUMERIC_EVIDENCE",
    "BINDING_UNRESOLVED",
    "RENDERDOC_BUNDLE_INVALID",
    "RENDERDOC_ARTIFACT_HASH_MISMATCH",
    "EVIDENCE_SOURCE_NOT_ALLOWED",
    "UNSUPPORTED_OPERATOR",
    "TIMING_EVIDENCE_ACCEPTANCE_PENDING",
    "TIMING_EVIDENCE_INTEGRATION_INVALID",
)


def strict_equal(left, right):
    """Deterministic rule-semantic equality. bool never equals int;
    arrays compare recursively; int/float compare numerically when
    both finite (1 == 1.0 in the numeric domain)."""
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is bool and type(right) is bool             and left is right
    if isinstance(left, (int, float))             and isinstance(right, (int, float)):
        return math.isfinite(left) and math.isfinite(right)             and left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            strict_equal(a, b) for a, b in zip(left, right))
    return type(left) is type(right) and left == right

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

RENDERDOC_ALIASES = (
    "renderdoc_analysis_plan", "renderdoc_drilldown_plan",
    "renderdoc_execution_budget_plan")

BUNDLE_CHILD_FILES = {
    "renderdoc_analysis_plan": "renderdoc_analysis_plan.json",
    "renderdoc_drilldown_plan": "renderdoc_drilldown_plan.json",
    "renderdoc_execution_budget_plan":
        "renderdoc_execution_budget_plan.json",
}

EVIDENCE_LEVEL_RANK = {
    "configuration": 0, "structural": 1, "correlated": 2,
    "measured_timing": 3,
}

SCALAR_TYPES = (bool, int, float, str)


class _Missing(object):
    """MISSING sentinel: a missing path is NOT JSON null."""

    def __repr__(self):
        return "MISSING"


MISSING = _Missing()


# ---------------------------------------------------------------------------
# Strict runtime type matcher
# ---------------------------------------------------------------------------

def type_matches(value, expected_type):
    """Strict matching. bool is never int; numbers must be finite."""
    base = expected_type.split("|")[0]
    nullable = "|null" in expected_type
    if value is MISSING:
        return False
    if value is None:
        return nullable
    if base == "boolean":
        return type(value) is bool
    if base == "integer":
        return type(value) is int and not isinstance(value, bool)
    if base == "number":
        return (type(value) in (int, float)
                and not isinstance(value, bool)
                and math.isfinite(value))
    if base == "string":
        return type(value) is str
    if base == "array":
        return type(value) is list
    return False


def value_summary(value):
    if value is MISSING:
        return {"kind": "missing"}
    if value is None:
        return {"kind": "null"}
    if isinstance(value, list):
        return {"kind": "array", "arrayLength": len(value)}
    if isinstance(value, str):
        return {"kind": "string", "stringLength": len(value),
                "value": value if len(value) <= 80
                else value[:80] + "..."}
    if isinstance(value, dict):
        return {"kind": "object", "keyCount": len(value)}
    if isinstance(value, bool):
        return {"kind": "boolean", "value": value}
    if isinstance(value, (int, float)):
        return {"kind": "number", "value": value}
    return {"kind": "other"}


# ---------------------------------------------------------------------------
# Path resolver (strict dot-path lookup)
# ---------------------------------------------------------------------------

def resolve_path(document, path):
    """Returns (value) where value may be MISSING. Only dict key
    lookups along the dot path; never list indexing, attribute access
    or eval."""
    current = document
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return MISSING
        current = current[part]
    return current


# ---------------------------------------------------------------------------
# Evidence loading
# ---------------------------------------------------------------------------

class EvidenceManager(object):
    """Lazy, cached, read-only evidence loader. RenderDoc aliases and
    the bundle itself are resolved through the committed bundle file
    only, loaded lazily on first access."""

    def __init__(self, saved_dir):
        self.saved_dir = saved_dir
        self.cache = {}
        self.doc_hashes = {}
        self.provenance = {}
        self.accessed_aliases = []
        self.bundle = None
        self.bundle_loaded = False
        self.bundle_error = None
        self.gen_paths = {}

    def _bundle_path(self):
        return os.path.join(self.saved_dir,
                            "renderdoc_strategy_bundle.json")

    def _ensure_bundle_loaded(self):
        if self.bundle_loaded:
            return
        self.bundle_loaded = True
        path = self._bundle_path()
        digest = None
        raw = None
        if os.path.isfile(path):
            try:
                with open(path, "rb") as handle:
                    raw = handle.read()
                digest = hashlib.sha256(raw).hexdigest()
            except OSError:
                raw = None
        self.provenance["renderdoc_strategy_bundle"] = {
            "sourceAlias": "renderdoc_strategy_bundle",
            "sourceKind": "strategy_bundle",
            "resolvedPath": path,
            "expectedPath": path,
            "sha256": digest,
            "byteSize": len(raw) if raw is not None else None,
            "sourceStatus": "missing" if raw is None else "resolved",
            "strategySnapshotId": None,
        }
        if raw is None:
            self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
            self.bundle = None
            return
        try:
            bundle = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            self.provenance["renderdoc_strategy_bundle"][
                "sourceStatus"] = "invalid"
            self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
            self.bundle = None
            return
        if bundle.get("schemaVersion") != 1 \
                or bundle.get("reportType") != "renderdoc_strategy_bundle":
            self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
            self.bundle = None
            return
        contract = bundle.get("executionContract") or {}
        if contract.get("executorMustUseBundleGeneration") is not True:
            self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
            self.bundle = None
            return
        for key in BUNDLE_CHILD_FILES:
            artifact = (bundle.get("artifacts") or {}).get({
                "renderdoc_analysis_plan": "analysisPlan",
                "renderdoc_drilldown_plan": "drilldownPlan",
                "renderdoc_execution_budget_plan": "budgetPlan",
            }[key])
            if not isinstance(artifact, dict):
                self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
                self.bundle = None
                return
            full = os.path.join(self.saved_dir, artifact.get("path", ""))
            if not os.path.isfile(full):
                self.bundle_error = "RENDERDOC_BUNDLE_INVALID"
                self.bundle = None
                return
            self.gen_paths[key] = (full, artifact.get("sha256"))
        self.bundle = bundle
        self.bundle_error = None
        self.provenance["renderdoc_strategy_bundle"][
            "strategySnapshotId"] = bundle.get("strategySnapshotId")

    def get(self, alias):
        """Returns (sourceStatus, document). sourceStatus:
        resolved | missing | invalid | bundle_invalid | hash_mismatch
        | unsupported_alias."""
        if alias in self.cache:
            return self.cache[alias]
        if alias not in rule_engine.EVIDENCE_SOURCES:
            self.provenance[alias] = {
                "sourceAlias": alias, "sourceKind": "unknown",
                "resolvedPath": None, "sha256": None, "byteSize": None,
                "sourceStatus": "unsupported_alias"}
            self.cache[alias] = ("unsupported_alias", None)
            return self.cache[alias]
        self.accessed_aliases.append(alias)

        if alias == "renderdoc_strategy_bundle":
            self._ensure_bundle_loaded()
            status = self.provenance["renderdoc_strategy_bundle"][
                "sourceStatus"]
            if status != "resolved":
                self.cache[alias] = ("invalid", None)
                return self.cache[alias]
            self.cache[alias] = ("resolved", self.bundle)
            self.doc_hashes[alias] = hashlib.sha256(
                json.dumps(self.bundle, ensure_ascii=False,
                           sort_keys=True).encode("utf-8")).hexdigest()
            return self.cache[alias]

        if alias == "measured_timing_evidence":
            status, document = self._load_file(
                os.path.join(self.saved_dir,
                             EVIDENCE_ALIAS_FILE[alias]), alias)
            if status == "resolved" and isinstance(document, dict):
                meta = self.provenance[alias]
                meta["integrationSnapshotId"] = document.get(
                    "integrationSnapshotId")
                meta["normalizationSnapshotId"] = document.get(
                    "normalizationSnapshotId")
                deep = document.get("deepValidation")
                meta["deepValidationStatus"] = deep.get("status") \
                    if isinstance(deep, dict) else None
                meta["integrationPolicyHash"] = document.get(
                    "integrationPolicyHash")
                meta["acceptancePolicyHash"] = document.get(
                    "acceptancePolicyHash")
                meta["timingReasonCodes"] = document.get("reasonCodes")
                integration_status = document.get("integrationStatus")
                if integration_status == "ready":
                    self.cache[alias] = ("resolved", document)
                    self.doc_hashes[alias] = hashlib.sha256(
                        json.dumps(document, ensure_ascii=False,
                                   sort_keys=True)
                        .encode("utf-8")).hexdigest()
                    return self.cache[alias]
                if integration_status == "blocked":
                    # Unavailable timing: acceptance pending / disabled.
                    # Missing evidence is NOT good performance and NOT
                    # 0 ms -- the bridge stays closed until real
                    # artifacts are accepted.
                    meta["sourceStatus"] = "timing_blocked"
                    self.cache[alias] = ("timing_blocked", None)
                    return self.cache[alias]
                meta["sourceStatus"] = "timing_invalid"
                self.cache[alias] = ("timing_invalid", None)
                return self.cache[alias]
            self.cache[alias] = (status, document)
            return self.cache[alias]

        if alias in RENDERDOC_ALIASES:
            status, document = self._load_renderdoc(alias)
        else:
            status, document = self._load_file(
                os.path.join(self.saved_dir,
                             EVIDENCE_ALIAS_FILE[alias]), alias)
        self.cache[alias] = (status, document)
        if document is not None:
            self.doc_hashes[alias] = hashlib.sha256(
                json.dumps(document, ensure_ascii=False, sort_keys=True)
                .encode("utf-8")).hexdigest()
        return self.cache[alias]

    def _load_file(self, path, alias):
        digest = None
        raw = None
        if os.path.isfile(path):
            try:
                with open(path, "rb") as handle:
                    raw = handle.read()
                digest = hashlib.sha256(raw).hexdigest()
            except OSError:
                raw = None
        base = {
            "sourceAlias": alias, "sourceKind": "evidence_report",
            "resolvedPath": path, "expectedPath": path,
            "sha256": digest, "byteSize": len(raw) if raw is not None
            else None, "sourceStatus": "missing" if raw is None
            else "resolved", "strategySnapshotId": None,
        }
        if raw is None:
            self.provenance[alias] = base
            return "missing", None
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            base["sourceStatus"] = "invalid"
            self.provenance[alias] = base
            return "invalid", None
        self.provenance[alias] = base
        return "resolved", data

    def _load_renderdoc(self, alias):
        self._ensure_bundle_loaded()
        if self.bundle_error is not None:
            self.provenance[alias] = {
                "sourceAlias": alias, "sourceKind":
                "immutable_generation", "resolvedPath": None,
                "sha256": None, "byteSize": None,
                "sourceStatus": "bundle_invalid",
                "strategySnapshotId": None}
            return "bundle_invalid", None
        path, expected_hash = self.gen_paths[alias]
        digest = None
        raw = None
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
            digest = hashlib.sha256(raw).hexdigest()
        except OSError:
            raw = None
        base = {
            "sourceAlias": alias, "sourceKind":
            "immutable_generation", "resolvedPath": path,
            "sha256": digest, "byteSize": len(raw) if raw is not None
            else None, "sourceStatus": "missing" if raw is None
            else "resolved", "strategySnapshotId":
            self.bundle.get("strategySnapshotId"),
            "bundleArtifactSha256": expected_hash,
        }
        if raw is None:
            self.provenance[alias] = base
            return "missing", None
        if expected_hash is not None and digest != expected_hash:
            base["sourceStatus"] = "hash_mismatch"
            self.provenance[alias] = base
            return "hash_mismatch", None
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            base["sourceStatus"] = "invalid"
            self.provenance[alias] = base
            return "invalid", None
        self.provenance[alias] = base
        return "resolved", data

    def recheck_stability(self):
        """Re-verifies every loaded source (reports, bundle, renderdoc
        children) against the recorded hash / existence state."""
        for alias, meta in self.provenance.items():
            path = meta.get("expectedPath") or meta.get("resolvedPath")
            if path is None:
                continue
            if not os.path.isfile(path):
                if meta.get("sourceStatus") != "missing":
                    return False
                continue
            try:
                with open(path, "rb") as handle:
                    raw = handle.read()
            except OSError:
                return False
            if hashlib.sha256(raw).hexdigest() != meta.get("sha256"):
                return False
        return True

    def documents_not_mutated(self):
        for alias, (status, document) in self.cache.items():
            if document is None:
                continue
            current = hashlib.sha256(
                json.dumps(document, ensure_ascii=False, sort_keys=True)
                .encode("utf-8")).hexdigest()
            if current != self.doc_hashes.get(alias):
                return False
        return True



def _leaf_count(node):
    op = node.get("op") if isinstance(node, dict) else None
    if op in ("all", "any"):
        return sum(_leaf_count(c) for c in node.get("conditions", []))
    if op == "not":
        return _leaf_count(node.get("condition"))
    return 1


def _trace_leaf_count(trace):
    count = 0
    if isinstance(trace, dict):
        if "operator" in trace and "source" in trace:
            return 1
        if "children" in trace:
            return sum(_trace_leaf_count(c.get("trace", {}))
                       for c in trace["children"])
        if "child" in trace:
            return _trace_leaf_count(trace["child"])
    return count


def _collect_reason_codes(trace):
    codes = set()
    if isinstance(trace, dict):
        if trace.get("reasonCode"):
            codes.add(trace["reasonCode"])
        for value in trace.values():
            if isinstance(value, dict):
                codes.update(_collect_reason_codes(value))
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        codes.update(_collect_reason_codes(item))
    return codes


def _evaluator_source_scan():
    with open(__file__, "r", encoding="utf-8-sig") as handle:
        source = handle.read()
    forbidden_imports = ("openai", "anthropic", "mcp", "subprocess",
                         "unreal", "requests", "editor")
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("import ") \
                or stripped.startswith("from "):
            for token in forbidden_imports:
                if token in stripped:
                    return False
    return True


def _rule_id_special_cases_present():
    with open(__file__, "r", encoding="utf-8-sig") as handle:
        source = handle.read()
    patterns = (r"ruleId\s*==", r"rule_id\s*==",
                r"ruleId\s+in\s*\(", r"rule_id\s+in\s*\(")
    return any(re.search(pattern, source) for pattern in patterns)


def _missing_null_matrix():
    return (MISSING is not None
            and value_summary(MISSING).get("kind") == "missing"
            and value_summary(None).get("kind") == "null"
            and resolve_path({}, "a.b") is MISSING)


def _strict_type_matrix():
    return (type_matches(True, "integer") is False
            and type_matches(1, "boolean") is False
            and type_matches(float("inf"), "number") is False
            and type_matches(float("nan"), "number") is False
            and type_matches("1", "number") is False
            and type_matches([], "array") is True
            and type_matches(None, "boolean|null") is True
            and type_matches(None, "boolean") is False)


def _strict_equality_matrix():
    return (strict_equal(True, 1) is False
            and strict_equal(False, 0) is False
            and strict_equal([1], [True]) is False
            and strict_equal(1, 1.0) is True
            and strict_equal([1, 2], [1, 2]) is True
            and strict_equal(None, None) is True
            and strict_equal(None, MISSING) is False)


def _truth_table_matrix():
    return (truth_all([TRUE, TRUE]) == TRUE
            and truth_all([TRUE, UNKNOWN]) == UNKNOWN
            and truth_all([FALSE, UNKNOWN]) == FALSE
            and truth_any([FALSE, FALSE]) == FALSE
            and truth_any([FALSE, UNKNOWN]) == UNKNOWN
            and truth_any([TRUE, UNKNOWN]) == TRUE
            and truth_not(TRUE) == FALSE
            and truth_not(FALSE) == TRUE
            and truth_not(UNKNOWN) == UNKNOWN)


def _operator_conformance():
    """Minimal conformance matrix per operator against synthetic
    documents."""
    doc = {"b": True, "i": 3, "n": None, "l": [1, 2], "s": "abc"}
    reqs = {("x", "b"): "boolean|null", ("x", "i"): "integer|null",
            ("x", "n"): "string|null", ("x", "l"): "array|null",
            ("x", "s"): "string|null"}
    manager = EvidenceManager(os.path.dirname(__file__))
    manager.cache["x"] = ("resolved", doc)
    bindings = {}

    def leaf(op, path, **kw):
        node = {"op": op, "left": {"evidence": "x", "path": path},
                "right": {"literal": kw.get("literal")}}
        return evaluate_leaf(node, manager, reqs, bindings)[0]

    checks = [
        leaf("exists", "b") == TRUE,
        leaf("not_exists", "zz") == TRUE,
        leaf("is_null", "n") == TRUE,
        leaf("not_null", "n") == FALSE,
        leaf("is_empty", "l") == FALSE,
        leaf("non_empty", "l") == TRUE,
        leaf("is_true", "b") == TRUE,
        leaf("is_false", "b") == FALSE,
        leaf("eq", "i", literal=3) == TRUE,
        leaf("neq", "i", literal=4) == TRUE,
        leaf("gt", "i", literal=2) == TRUE,
        leaf("gte", "i", literal=3) == TRUE,
        leaf("lt", "i", literal=4) == TRUE,
        leaf("lte", "i", literal=3) == TRUE,
        leaf("in", "i", literal=[1, 2, 3]) == TRUE,
        leaf("not_in", "i", literal=[1, 2]) == TRUE,
        leaf("contains", "s", literal="bc") == TRUE,
        leaf("not_contains", "s", literal="zz") == TRUE,
        leaf("contains", "l", literal=2) == TRUE,
    ]
    return all(checks)

# ---------------------------------------------------------------------------
# Truth helpers
# ---------------------------------------------------------------------------

def truth_not(value):
    if value == TRUE:
        return FALSE
    if value == FALSE:
        return TRUE
    return UNKNOWN


def truth_all(values):
    if any(v == FALSE for v in values):
        return FALSE
    if any(v == UNKNOWN for v in values):
        return UNKNOWN
    return TRUE


def truth_any(values):
    if any(v == TRUE for v in values):
        return TRUE
    if any(v == UNKNOWN for v in values):
        return UNKNOWN
    return FALSE


# ---------------------------------------------------------------------------
# Leaf evaluation
# ---------------------------------------------------------------------------

def evaluate_leaf(node, manager, req_lookup, bindings_resolved):
    op = node.get("op")
    left = node.get("left")
    right = node.get("right")

    if "binding" in left:
        binding = bindings_resolved.get(left["binding"])
        source = binding.get("source")
        path = binding.get("path")
        expected_type = binding.get("expectedType")
        status, document = manager.get(source)
        binding_resolved = binding.get("resolutionStatus") == "resolved"
    else:
        source = left.get("evidence")
        path = left.get("path")
        expected_type = req_lookup.get((source, path))
        status, document = manager.get(source)
        binding_resolved = True

    trace = {
        "operator": op,
        "source": source,
        "path": path,
        "expectedType": expected_type,
    }

    # source state
    if status == "missing":
        trace["evidenceState"] = "missing_source"
        trace["truthValue"] = UNKNOWN
        trace["reasonCode"] = "EVIDENCE_SOURCE_MISSING"
        if op == "not_exists":
            trace["truthValue"] = UNKNOWN  # invalid/missing source is
            # not path evidence
            trace["reasonCode"] = "EVIDENCE_SOURCE_MISSING"
        return UNKNOWN, trace

    if status in ("timing_blocked", "timing_invalid"):
        # The bridge closed: acceptance pending/disabled or integration
        # invalid. Unavailable timing is UNKNOWN, never FALSE.
        trace["evidenceState"] = "missing_source"
        trace["truthValue"] = UNKNOWN
        trace["reasonCode"] = {
            "timing_blocked": "TIMING_EVIDENCE_ACCEPTANCE_PENDING",
            "timing_invalid": "TIMING_EVIDENCE_INTEGRATION_INVALID",
        }[status]
        return UNKNOWN, trace

    if status in ("invalid", "bundle_invalid", "hash_mismatch"):
        trace["evidenceState"] = "invalid_source"
        trace["truthValue"] = UNKNOWN
        trace["reasonCode"] = {
            "invalid": "EVIDENCE_SOURCE_INVALID",
            "bundle_invalid": "RENDERDOC_BUNDLE_INVALID",
            "hash_mismatch": "RENDERDOC_ARTIFACT_HASH_MISMATCH",
        }[status]
        return UNKNOWN, trace

    value = resolve_path(document, path)
    if value is MISSING:
        trace["evidenceState"] = "missing_path"
        trace["observedValue"] = value_summary(value)
        if op == "exists":
            trace["truthValue"] = FALSE
        elif op == "not_exists":
            trace["truthValue"] = TRUE
        else:
            trace["truthValue"] = UNKNOWN
            trace["reasonCode"] = "EVIDENCE_PATH_MISSING"
        return trace["truthValue"], trace

    trace["observedValue"] = value_summary(value)
    literal = right.get("literal") if isinstance(right, dict) else None

    # type enforcement
    if expected_type is not None and not type_matches(value, expected_type):
        trace["evidenceState"] = "type_mismatch"
        trace["truthValue"] = UNKNOWN
        trace["reasonCode"] = "EVIDENCE_TYPE_MISMATCH"
        return UNKNOWN, trace

    trace["evidenceState"] = "resolved" if value is not None else "null"

    def result(truth, reason=None):
        trace["truthValue"] = truth
        if reason:
            trace["reasonCode"] = reason
        return truth, trace

    if op == "exists":
        return result(TRUE)
    if op == "not_exists":
        return result(FALSE)
    if op == "is_null":
        return result(TRUE if value is None else FALSE)
    if op == "not_null":
        return result(FALSE if value is None else TRUE)
    if op == "is_empty":
        if value is None:
            return result(UNKNOWN, "EVIDENCE_TYPE_MISMATCH")
        return result(TRUE if len(value) == 0 else FALSE)
    if op == "non_empty":
        if value is None:
            return result(UNKNOWN, "EVIDENCE_TYPE_MISMATCH")
        return result(TRUE if len(value) > 0 else FALSE)
    if op == "is_true":
        return result(TRUE if value is True else FALSE)
    if op == "is_false":
        return result(TRUE if value is False else FALSE)
    if op == "eq":
        return result(TRUE if strict_equal(value, literal) else FALSE)
    if op == "neq":
        return result(TRUE if not strict_equal(value, literal)
                      else FALSE)
    if op in ("gt", "gte", "lt", "lte"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            return result(UNKNOWN, "INVALID_NUMERIC_EVIDENCE")
        comparisons = {
            "gt": value > literal, "gte": value >= literal,
            "lt": value < literal, "lte": value <= literal,
        }
        return result(TRUE if comparisons[op] else FALSE)
    if op in ("in", "not_in"):
        # LEFT scalar IN RIGHT literal array (fixed direction, strict
        # membership)
        if not isinstance(literal, list):
            return result(UNKNOWN, "EVIDENCE_TYPE_MISMATCH")
        inside = any(strict_equal(value, item) for item in literal)
        return result(TRUE if (inside if op == "in" else not inside)
                      else FALSE)
    if op in ("contains", "not_contains"):
        if isinstance(value, list):
            contained = any(strict_equal(item, literal)
                            for item in value)
        elif isinstance(value, str):
            contained = isinstance(literal, str) and literal in value
        else:
            return result(UNKNOWN, "EVIDENCE_TYPE_MISMATCH")
        return result(TRUE if (contained if op == "contains"
                               else not contained) else FALSE)
    return result(UNKNOWN, "UNSUPPORTED_OPERATOR")


# ---------------------------------------------------------------------------
# Condition tree evaluation (full trace, no short-circuit)
# ---------------------------------------------------------------------------

def evaluate_condition(node, manager, req_lookup, bindings_resolved):
    if not isinstance(node, dict):
        return UNKNOWN, {"error": "not_an_object"}
    op = node.get("op")
    if op in ("all", "any"):
        children = []
        for index, child in enumerate(node.get("conditions", [])):
            truth, trace = evaluate_condition(child, manager, req_lookup,
                                              bindings_resolved)
            children.append({"index": index, "truthValue": truth,
                             "trace": trace})
        combined = truth_all([c["truthValue"] for c in children]) \
            if op == "all" else \
            truth_any([c["truthValue"] for c in children])
        return combined, {"op": op, "children": children,
                          "truthValue": combined}
    if op == "not":
        truth, trace = evaluate_condition(node.get("condition"), manager,
                                          req_lookup, bindings_resolved)
        combined = truth_not(truth)
        return combined, {"op": op, "child": trace,
                          "truthValue": combined}
    truth, trace = evaluate_leaf(node, manager, req_lookup,
                                 bindings_resolved)
    return truth, trace


# ---------------------------------------------------------------------------
# Rule evaluation
# ---------------------------------------------------------------------------

def evaluate_rule(rule, manager):
    ctx = "rule.%s" % rule.get("ruleId")
    requirements = rule.get("evidenceRequirements", [])
    req_lookup = {}
    requirement_trace = []
    required_failed = False
    for req in requirements:
        source = req.get("source")
        path = req.get("path")
        expected = req.get("expectedType")
        req_lookup[(source, path)] = expected
        status, document = manager.get(source)
        value = resolve_path(document, path) \
            if document is not None else MISSING
        state = "resolved"
        reason = None
        if status == "missing":
            state = "missing_source"
            reason = "EVIDENCE_SOURCE_MISSING"
        elif status in ("timing_blocked", "timing_invalid"):
            state = "missing_source"
            reason = {
                "timing_blocked": "TIMING_EVIDENCE_ACCEPTANCE_PENDING",
                "timing_invalid": "TIMING_EVIDENCE_INTEGRATION_INVALID",
            }[status]
        elif status in ("invalid", "bundle_invalid", "hash_mismatch"):
            state = "invalid_source"
            reason = {
                "invalid": "EVIDENCE_SOURCE_INVALID",
                "bundle_invalid": "RENDERDOC_BUNDLE_INVALID",
                "hash_mismatch": "RENDERDOC_ARTIFACT_HASH_MISMATCH",
            }[status]
        elif value is MISSING:
            state = "missing_path"
            reason = "EVIDENCE_PATH_MISSING"
        elif not type_matches(value, expected):
            state = "type_mismatch"
            reason = "EVIDENCE_TYPE_MISMATCH"
        elif value is None:
            state = "null"
        # Null is a valid resolved value when the expectedType is
        # nullable; only true unavailability / type mismatch fails a
        # required prerequisite.
        if state in ("missing_source", "invalid_source", "missing_path",
                     "type_mismatch") and req.get("required") is True:
            required_failed = True
        requirement_trace.append({
            "source": source, "path": path, "expectedType": expected,
            "required": req.get("required") is True,
            "evidenceState": state,
            "valueSummary": value_summary(value),
            "reasonCode": reason,
        })

    # bindings
    bindings_resolved = {}
    binding_trace = []
    for name, binding in (rule.get("bindings") or {}).items():
        source = binding.get("source")
        path = binding.get("path")
        expected = req_lookup.get((source, path))
        status, document = manager.get(source)
        value = resolve_path(document, path) \
            if document is not None else MISSING
        if status == "missing":
            state = "missing_source"
        elif status in ("timing_blocked", "timing_invalid"):
            state = "missing_source"
        elif status in ("invalid", "bundle_invalid", "hash_mismatch"):
            state = "invalid_source"
        elif value is MISSING:
            state = "missing_path"
        elif not type_matches(value, expected):
            state = "type_mismatch"
        elif value is None:
            state = "null"
        else:
            state = "resolved"
        bindings_resolved[name] = {
            "source": source, "path": path,
            "expectedType": expected, "resolutionStatus": state,
            "value": value,
        }
        binding_trace.append({
            "bindingName": name, "source": source, "path": path,
            "resolutionStatus": state, "valueSummary":
                value_summary(value),
        })

    # full condition evaluation (trace complete)
    condition_truth, condition_trace = evaluate_condition(
        rule.get("conditions"), manager, req_lookup, bindings_resolved)

    unknown_reasons = []

    # required evidence preflight overrides the condition result
    if required_failed:
        condition_truth = UNKNOWN
        unknown_reasons.append("REQUIRED_EVIDENCE_UNAVAILABLE")

    # claim prerequisites
    boundary = rule.get("claimBoundary") or {}
    evidence_level = rule.get("evidenceLevel")
    if boundary.get("requiresTiming") is True:
        if evidence_level != "measured_timing" or required_failed:
            condition_truth = UNKNOWN
            unknown_reasons.append("CLAIM_PREREQUISITE_UNAVAILABLE")
    if boundary.get("requiresObjectCorrelation") is True:
        if EVIDENCE_LEVEL_RANK.get(evidence_level, 0) \
                < EVIDENCE_LEVEL_RANK["correlated"] or required_failed:
            condition_truth = UNKNOWN
            unknown_reasons.append("CLAIM_PREREQUISITE_UNAVAILABLE")

    # collect leaf unknown reasons
    def collect_reasons(trace):
        if isinstance(trace, dict):
            if trace.get("reasonCode") \
                    and trace.get("truthValue") == UNKNOWN:
                yield trace["reasonCode"]
            for value in trace.values():
                if isinstance(value, dict):
                    yield from collect_reasons(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            yield from collect_reasons(item)
    unknown_reasons.extend(collect_reasons(condition_trace))
    unknown_reasons = list(dict.fromkeys(unknown_reasons))

    if condition_truth == TRUE:
        rule_status = "triggered"
    elif condition_truth == FALSE:
        rule_status = "not_triggered"
    else:
        rule_status = "unknown"

    result = rule.get("result") or {}
    return {
        "ruleId": rule.get("ruleId"),
        "version": rule.get("version"),
        "domain": rule.get("domain"),
        "scope": rule.get("scope"),
        "ruleStatus": rule_status,
        "truthValue": condition_truth,
        "evidenceLevel": evidence_level,
        "claimLevel": result.get("claimLevel"),
        "requirementTrace": requirement_trace,
        "conditionTrace": condition_trace,
        "bindingTrace": binding_trace,
        "unknownReasonCodes": unknown_reasons,
        "resultRef": {
            "resultCode": result.get("resultCode"),
            "signalType": result.get("signalType"),
            "recommendationKeys": list(
                result.get("recommendationKeys", [])),
        },
    }


# ---------------------------------------------------------------------------
# Main evaluation
# ---------------------------------------------------------------------------

def evaluate(registry, saved_dir):
    flags, problems = rule_engine.validate_registry(registry)
    if not all(flags.values()) or problems:
        return {
            "schemaVersion": 1,
            "reportType": "rule_evaluation_trace",
            "evaluationStatus": "invalid",
            "registry": {"registryValid": False, "problems": problems},
            "evidenceSources": {},
            "evaluations": [],
            "skippedRules": [],
            "summary": {},
            "validation": {},
        }

    manager = EvidenceManager(saved_dir)

    evaluations = []
    skipped = []
    for rule in registry.get("rules", []):
        if rule.get("enabled") is not True:
            skipped.append({"ruleId": rule.get("ruleId"),
                            "reasonCode": "RULE_DISABLED"})
            continue
        evaluations.append(evaluate_rule(rule, manager))

    # source stability: re-check provenance hashes of loaded sources
    stability_ok = manager.recheck_stability()

    summary = {
        "enabledRules": len(evaluations),
        "triggeredCount": sum(1 for e in evaluations
                              if e["ruleStatus"] == "triggered"),
        "notTriggeredCount": sum(1 for e in evaluations
                                 if e["ruleStatus"] == "not_triggered"),
        "unknownCount": sum(1 for e in evaluations
                            if e["ruleStatus"] == "unknown"),
        "invalidCount": sum(1 for e in evaluations
                            if e["ruleStatus"] == "invalid"),
        "skippedCount": len(skipped),
    }

    accessed = set(manager.accessed_aliases)
    renderdoc_accessed = [a for a in accessed
                          if a in RENDERDOC_ALIASES
                          or a == "renderdoc_strategy_bundle"]
    lazy_ok = ("renderdoc_strategy_bundle" in manager.provenance) \
        == bool(renderdoc_accessed)

    generation_ok = True
    hashes_ok = True
    for alias in RENDERDOC_ALIASES:
        if alias not in accessed:
            continue
        meta = manager.provenance.get(alias, {})
        if meta.get("sourceKind") != "immutable_generation":
            generation_ok = False
        if meta.get("strategySnapshotId") != manager.bundle.get(
                "strategySnapshotId"):
            generation_ok = False
        if meta.get("sha256") != meta.get("bundleArtifactSha256") \
                and meta.get("bundleArtifactSha256") is not None:
            hashes_ok = False

    emitted_reasons = set()
    for evaluation in evaluations:
        emitted_reasons.update(evaluation.get("unknownReasonCodes", []))
        emitted_reasons.update(_collect_reason_codes(
            evaluation.get("conditionTrace", {})))
    reason_ok = emitted_reasons <= set(UNKNOWN_REASON_CODES)

    trace_complete = True
    bindings_ok = True
    rules_by_id = {r.get("ruleId"): r for r in registry.get("rules", [])}
    for evaluation in evaluations:
        rule = rules_by_id.get(evaluation["ruleId"])
        if rule is None:
            trace_complete = False
            continue
        expected_leaves = _leaf_count(rule.get("conditions"))
        actual_leaves = _trace_leaf_count(
            evaluation.get("conditionTrace", {}))
        if expected_leaves != actual_leaves:
            trace_complete = False
        declared_bindings = list((rule.get("bindings") or {}).keys())
        traced_bindings = [b["bindingName"]
                           for b in evaluation.get("bindingTrace", [])]
        if declared_bindings != traced_bindings:
            bindings_ok = False

    unknown_mapping_ok = all(
        evaluation["ruleStatus"] != "not_triggered"
        or evaluation["truthValue"] == FALSE
        for evaluation in evaluations)

    validation = {
        "registryValid": True,
        "enabledRulesEvaluated": summary["enabledRules"]
            == sum(1 for r in registry.get("rules", [])
                   if r.get("enabled") is True),
        "ruleOrderPreserved": [e["ruleId"] for e in evaluations]
            == [r["ruleId"] for r in registry.get("rules", [])
                if r.get("enabled") is True],
        "evidenceAliasCoverageComplete": all(
            alias in EVIDENCE_ALIAS_FILE or alias in RENDERDOC_ALIASES
            or alias == "renderdoc_strategy_bundle"
            for alias in rule_engine.EVIDENCE_SOURCES),
        "evidenceSourceWhitelistRespected": accessed
            <= set(rule_engine.EVIDENCE_SOURCES),
        "renderDocBundleLazyLoaded": lazy_ok,
        "renderDocBundleGenerationUsed": generation_ok,
        "renderDocArtifactHashesVerified": hashes_ok,
        "bundleStabilityVerified": manager.recheck_stability()
            if "renderdoc_strategy_bundle" in manager.provenance else True,
        "missingNullSeparated": _missing_null_matrix(),
        "strictTypesEnforced": _strict_type_matrix(),
        "strictEqualityEnforced": _strict_equality_matrix(),
        "threeValueLogicCorrect": _truth_table_matrix(),
        "requiredEvidenceEnforced": all(
            "REQUIRED_EVIDENCE_UNAVAILABLE" not in e.get(
                "unknownReasonCodes", [])
            or e["ruleStatus"] == "unknown"
            for e in evaluations),
        "operatorSemanticsPreserved": _operator_conformance(),
        "conditionTraceComplete": trace_complete,
        "bindingsResolvedDeterministically": bindings_ok,
        "reasonCodesValid": reason_ok,
        "unknownNotConvertedToFalse": all(
            e["truthValue"] != FALSE or e["ruleStatus"]
            == "not_triggered" for e in evaluations),
        "unknownNotConvertedToNotTriggered": unknown_mapping_ok,
        "ruleStatusMappingValid": all(
            {"triggered": TRUE, "not_triggered": FALSE,
             "unknown": UNKNOWN}[e["ruleStatus"]] == e["truthValue"]
            for e in evaluations),
        "evidenceSourcesStable": stability_ok,
        "evidenceNotMutated": manager.documents_not_mutated(),
        "noRuleIdSpecialCases": not _rule_id_special_cases_present(),
        "noExecutableExpressions": flags.get(
            "noExecutableExpressions") is True,
        "noLlmCalls": _evaluator_source_scan(),
        "noMcpCalls": _evaluator_source_scan(),
        "noSceneReads": _evaluator_source_scan(),
    }

    return {
        "schemaVersion": 1,
        "reportType": "rule_evaluation_trace",
        "evaluationStatus": "completed" if stability_ok else "invalid",
        "registry": {"registryValid": True, "problems": []},
        "evidenceSources": {key: {
            "sourceAlias": key,
            "resolvedPath": key,
            "sha256": meta.get("sha256"),
            "byteSize": meta.get("byteSize"),
            "sourceStatus": meta.get("sourceStatus"),
            "strategySnapshotId": meta.get("strategySnapshotId"),
        } for key, meta in manager.provenance.items()},
        "evaluations": evaluations,
        "skippedRules": skipped,
        "summary": summary,
        "validation": validation,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return {
        "registry": os.path.join(root, "Tools", "TAAgent",
                                 "performance_rule_registry.json"),
        "saved": os.path.join(root, "Saved", "TAAgent"),
        "output": os.path.join(root, "Saved", "TAAgent",
                               "rule_evaluation_trace.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="14.2 Deterministic Rule Evaluation: registry + "
                    "evidence -> evaluation trace (no LLM, no MCP).")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to performance_rule_registry.json.")
    parser.add_argument("--saved-dir", default=defaults["saved"],
                        help="TAAgent Saved directory (evidence).")
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path for rule_evaluation_trace.json.")
    args = parser.parse_args()

    registry = rule_engine.load_registry(args.registry)
    result = evaluate(registry, args.saved_dir)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("evaluationStatus: %s" % result["evaluationStatus"])
    print("summary: %s" % json.dumps(result["summary"], ensure_ascii=False))
    for evaluation in result["evaluations"]:
        print("  %-40s %-14s %s"
              % (evaluation["ruleId"], evaluation["ruleStatus"],
                 evaluation.get("unknownReasonCodes")))
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
