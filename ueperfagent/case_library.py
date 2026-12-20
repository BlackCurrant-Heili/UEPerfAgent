"""Stage23 — OptimizationCase library + lightweight local retrieval.

A versioned OptimizationCase data contract, a SHA-verified case store, and a
structured-filter + full-text retrieval (NO vector database — the case count is
small; keyword matching + status/evidence-quality ranking is reproducible and
traceable).

Discipline (hard):
  - A historical case is NOT proof of the current scene's performance.
  - Historical measured durations are NOT transferred as current object costs.
  - Reference-case optimization benefit is NOT predicted as current benefit.
  - No case ever auto-generates a mutation request with execution authority.
  - Facts / hypotheses / verified conclusions are kept strictly distinct.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

SCHEMA_VERSION = 1

# caseId grammar: [A-Za-z0-9][A-Za-z0-9._-]{0,127}
_CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_VALID_STATUS = ("VERIFIED", "COMPLETED", "BLOCKED", "FAILED", "PENDING")
_VALID_DECISION = ("INSUFFICIENT_EVIDENCE", "READ_ONLY_DIAGNOSIS", "BLOCKED_OBJECT_MAPPING")
# CJK range for Chinese full-text support (see _tokenize)
_CJK_RE = re.compile(r"[一-鿿]")

# OptimizationCase contract: the full field set. Unknown/missing fields are
# represented explicitly (null) and are NEVER fabricated.
CASE_REQUIRED_KEYS = (
    "caseId", "schemaVersion", "sceneContext", "symptom", "userGoal",
    "renderingConfiguration", "measuredEvidence", "structuralEvidence",
    "suspectedRootCause", "verifiedRootCause", "recommendation", "visualRisk",
    "executionStatus", "performanceOutcome", "visualOutcome", "decision",
    "evidenceReferences", "lineage", "sha256", "knownLimitations",
)

# Fields that must remain distinct fact/ hypothesis / conclusion markers.
FACTUAL_KEYS = ("measuredEvidence", "structuralEvidence", "evidenceReferences", "lineage")
HYPOTHESIS_KEYS = ("suspectedRootCause", "recommendation")
CONCLUSION_KEYS = ("verifiedRootCause", "performanceOutcome", "visualOutcome", "decision")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _canonical_dumps(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")


def compute_case_sha(case):
    """Compute the case's content SHA (excluding the sha256 field itself)."""
    body = {k: v for k, v in case.items() if k != "sha256"}
    return _sha256_bytes(_canonical_dumps(body))


def validate_case(case):
    """Strict contract validation: required keys, schemaVersion, caseId grammar,
    field types, status/decision enums, and (when present) SHA256 match."""
    problems = []
    if not isinstance(case, dict):
        return False, ["case is not an object"]
    for key in CASE_REQUIRED_KEYS:
        if key not in case:
            problems.append("missing key %r" % key)
    if "schemaVersion" in case and case["schemaVersion"] != SCHEMA_VERSION:
        problems.append("schemaVersion must be %d" % SCHEMA_VERSION)
    if isinstance(case.get("caseId"), str) and not _CASE_ID_RE.fullmatch(case["caseId"]):
        problems.append("caseId %r violates grammar" % case.get("caseId"))
    elif not isinstance(case.get("caseId"), str):
        problems.append("caseId must be a string")
    # field types
    for dict_key in ("sceneContext", "renderingConfiguration", "measuredEvidence",
                     "structuralEvidence", "lineage"):
        if dict_key in case and not isinstance(case.get(dict_key), dict):
            problems.append("%s must be an object" % dict_key)
    for list_key in ("evidenceReferences", "knownLimitations"):
        if list_key in case and not isinstance(case.get(list_key), list):
            problems.append("%s must be a list" % list_key)
    # status / decision enums
    if isinstance(case.get("executionStatus"), str) and case["executionStatus"] not in _VALID_STATUS:
        problems.append("executionStatus %r not in %s" % (case.get("executionStatus"), _VALID_STATUS))
    if isinstance(case.get("decision"), str) and case["decision"] not in _VALID_DECISION \
            and case["decision"] != "":
        problems.append("decision %r not in %s" % (case.get("decision"), _VALID_DECISION))
    # SHA (when present and non-empty) must match content
    if case.get("sha256"):
        if not (isinstance(case["sha256"], str) and len(case["sha256"]) == 64):
            problems.append("sha256 must be 64 hex chars")
        elif compute_case_sha(case) != case["sha256"]:
            problems.append("sha256 mismatch")
    return (not problems), problems


class CaseStore:
    """A directory of OptimizationCase JSON files with SHA verification."""

    def __init__(self, base_dir):
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)
        self._cases = {}

    def load_all(self):
        self._cases = {}
        for name in sorted(os.listdir(self.base_dir)):
            if not name.endswith(".json"):
                continue
            path = os.path.join(self.base_dir, name)
            try:
                with open(path, encoding="utf-8") as f:
                    case = json.load(f)
            except (OSError, ValueError):
                continue
            # finalized cases must carry a valid 64-hex SHA; a pending/empty
            # SHA is NOT allowed through disk load.
            sha = case.get("sha256")
            if not (isinstance(sha, str) and len(sha) == 64
                    and all(c in "0123456789abcdef" for c in sha)):
                continue
            ok, _ = validate_case(case)
            if ok:
                self._cases[case["caseId"]] = case
        return list(self._cases.values())

    def add(self, case):
        ok, problems = validate_case(case)
        if not ok:
            raise ValueError("invalid case: %s" % "; ".join(problems))
        path = os.path.join(self.base_dir, case["caseId"] + ".json")
        # reject duplicate caseId on disk OR in-memory (no silent overwrite)
        if os.path.isfile(path) or case["caseId"] in self._cases:
            raise ValueError("duplicate caseId %r" % case["caseId"])
        case["sha256"] = compute_case_sha(case)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(case, f, ensure_ascii=False, indent=2)
        self._cases[case["caseId"]] = case
        return case


# ---------------------------------------------------------------------------
# Retrieval: structured filter + full-text + ranking
# ---------------------------------------------------------------------------

def _tokenize(text):
    """ASCII word tokens + CJK bigrams (Chinese full-text support). Single CJK
    chars are intentionally NOT tokens: they are too coarse and cause false
    positives across unrelated cases."""
    tokens = set(re.findall(r"[a-zA-Z0-9_]+", (text or "").lower()))
    cjk = _CJK_RE.findall(text or "")
    for i in range(len(cjk) - 1):
        tokens.add(cjk[i] + cjk[i + 1])     # CJK bigrams only
    return tokens


def _text_signal(case):
    """Concatenate searchable fields for full-text matching."""
    return " ".join([
        str(case.get("symptom") or ""),
        str(case.get("userGoal") or ""),
        str(case.get("recommendation") or ""),
        str(case.get("suspectedRootCause") or ""),
        " ".join(str(x) for x in (case.get("keywords") or [])),
        " ".join(str(x) for x in (case.get("knownLimitations") or [])),
    ])


def retrieve_cases(query_text, cases, pass_types=None, status_filter=None,
                   top_k=5):
    """Structured filter + full-text relevance ranking.

    query_text: natural-language / keyword query.
    pass_types: optional list of pass families to require in renderingConfiguration.
    status_filter: optional list of executionStatus / decision values to allow.
    Returns a ranked list of (score, case). Score = keyword hits (weighted) +
    status/evidence quality bonus. No vector embedding."""
    query_tokens = _tokenize(query_text)
    results = []
    for case in cases:
        # structured filters
        if status_filter and case.get("executionStatus") not in status_filter \
                and case.get("decision") not in status_filter:
            continue
        if pass_types:
            cfg = case.get("renderingConfiguration") or {}
            pass_list = cfg.get("passTypes") or []
            if not any(p in pass_types for p in pass_list):
                continue
        # full-text relevance
        text_tokens = _tokenize(_text_signal(case))
        hits = len(query_tokens & text_tokens)
        if hits == 0:
            continue
        # status/evidence-quality bonus: evidence-backed cases rank higher than
        # inconclusive/missing-evidence cases for the SAME keyword relevance.
        bonus = 0.0
        if case.get("measuredEvidence"):
            bonus += 0.5
        if case.get("decision") == "INSUFFICIENT_EVIDENCE":
            bonus += 0.1  # still relevant, but clearly marked inconclusive
        results.append((hits + bonus, case))
    results.sort(key=lambda x: -x[0])
    return results[:top_k]


def build_case_suggestions(query_text, cases, current_pass_families=None, top_k=3):
    """Integrate historical cases into the recommendation chain (Stage23-T4).

    Returns investigation suggestions, NOT optimization conclusions and NOT
    mutation requests. Historical cases are reference only: they are not proof
    of current-scene performance, their durations are not transferred as
    current costs, and their benefit is not predicted. No case match => [] (the
    deterministic advisor is the fallback).
    """
    hits = retrieve_cases(query_text, cases, pass_types=current_pass_families, top_k=top_k)
    suggestions = []
    for score, case in hits:
        suggestions.append({
            "caseId": case.get("caseId"),
            "relevance": round(score, 3),
            "investigationHint": case.get("recommendation"),
            "suspectedRootCause": case.get("suspectedRootCause"),
            "verifiedRootCause": case.get("verifiedRootCause"),
            "decision": case.get("decision"),
            "evidenceReferences": case.get("evidenceReferences") or [],
            "sha256": case.get("sha256"),
            "disclaimer": (
                "historical reference only: not proof of current-scene "
                "performance, no duration transfer, no benefit prediction"),
        })
    return suggestions


def format_retrieval_hit(score, case):
    """A traceable retrieval citation (never presents the case as current proof)."""
    return {
        "score": round(score, 3),
        "caseId": case.get("caseId"),
        "symptom": case.get("symptom"),
        "decision": case.get("decision"),
        "performanceOutcome": case.get("performanceOutcome"),
        "verifiedRootCause": case.get("verifiedRootCause"),
        "evidenceReferences": case.get("evidenceReferences") or [],
        "sha256": case.get("sha256"),
        "disclaimer": (
            "historical case; NOT proof of current-scene performance, durations "
            "are not transferred as current costs, and benefit is not predicted"),
    }


if __name__ == "__main__":
    import argparse
    import sys
    p = argparse.ArgumentParser(description="Stage23 case library")
    p.add_argument("--case-dir", required=True)
    p.add_argument("--query", required=True)
    args = p.parse_args()
    store = CaseStore(args.case_dir)
    cases = store.load_all()
    for score, case in retrieve_cases(args.query, cases):
        print(json.dumps(format_retrieval_hit(score, case), ensure_ascii=False))
