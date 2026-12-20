#!/usr/bin/env python3
r"""build_renderdoc_analysis_plan.py - 13.1 RenderDoc Strategy Planner.

Deterministic PLAN-ONLY planner: structured TAAgent performance
evidence -> RenderDoc analysis plan ("what to investigate next").

It NEVER:
  - calls RenderDoc MCP or Unreal MCP
  - traverses the RenderDoc Action Tree or opens an RDC
  - re-counts passes / draws / dispatches
  - inspects shaders / resources / render targets
  - executes any Skill / Tool / Workflow
  - claims a GPU bottleneck or a performance severity

It only reads existing deterministic TAAgent artifacts:
  1. performance_report.json  (structural pass evidence)
  2. frozen subsystem reports (shadow/foliage/basepass/translucency/
     postprocess)
  3. performance_snapshot.json (optional)
If evidence is insufficient it outputs insufficient_evidence - it
never falls back to live queries.

Usage:
  python Tools\TAAgent\build_renderdoc_analysis_plan.py
"""

import argparse
import json
import os
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Canonical subsystem order (investigation priority tiebreak).
SUBSYSTEM_ORDER = ["shadow", "foliage", "basepass", "translucency",
                   "postprocess"]

# Pass -> subsystem analysis-scope association (NOT object causal
# attribution). Foliage deliberately has no dedicated pass.
PASS_TO_SUBSYSTEM = {
    "basePass": "basepass",
    "translucency": "translucency",
    "postProcessing": "postprocess",
    "vsmNanite": "shadow",
    "vsmNonNanite": "shadow",
}

PASS_CANONICAL_NAMES = {
    "basePass": "BasePass",
    "prePass": "PrePass",
    "velocity": "Velocity",
    "naniteVisBuffer": "NaniteVisBuffer",
    "singleLayerWater": "SingleLayerWater",
    "vsmNanite": "VSM Nanite",
    "vsmNonNanite": "VSM Non-Nanite",
    "translucency": "Translucency",
    "postProcessing": "PostProcessing",
    "lumenReflections": "Lumen Reflections",
    "lumenScreenProbeGather": "Lumen ScreenProbeGather",
}

# Canonical investigation order for equal-priority tiebreak: subsystem
# candidates first (subsystem order), then evidence gaps, then other
# passes in first-seen inventory order.
EVIDENCE_GAP_ORDER = ["gpu_timing", "object_correlation", "alignment"]

MAX_PRIMARY_CANDIDATES = 5

PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}

SUBSYSTEM_REPORT_FILES = {
    "shadow": "shadow_report.json",
    "foliage": "foliage_report.json",
    "basepass": "basepass_report.json",
    "translucency": "translucency_report.json",
    "postprocess": "postprocess_report.json",
}

FORBIDDEN_COMBINED_KEYS = ("combinedScore", "combinedWork",
                           "drawDispatchTotal", "totalOperations")
FORBIDDEN_SEVERITY_KEYS = ("severity", "performancePriority",
                           "bottleneckPriority", "bottleneck",
                           "performanceSeverity")
FORBIDDEN_DISTRIBUTION_TOKENS = ("mostly", "mainly", "majority",
                                 "primarily", "主要由", "大部分", "主要是",
                                 "多数是", "集中在", "绝大部分", "基本都是")

# ---------------------------------------------------------------------------
# Loading (never fatal on missing optional artifacts)
# ---------------------------------------------------------------------------

def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_optional(path):
    if not os.path.isfile(path):
        return None
    try:
        data = load_json(path)
    except (ValueError, UnicodeDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def tri_state_bool(value):
    """true / false / null. Missing fields are null, never false."""
    if value is True:
        return True
    if value is False:
        return False
    return None


def aggregate_tri_state(primary_value, secondary_values, conflict_code,
                        warnings):
    """Aggregates an explicit tri-state across artifacts. All
    available values equal -> that value; conflicting -> null +
    conflict warning; no value anywhere -> null."""
    available = []
    if primary_value is not None:
        available.append(primary_value)
    available.extend(v for v in secondary_values if v is not None)
    available = list(dict.fromkeys(available))  # dedupe, keep order
    if not available:
        return None
    if len(available) == 1:
        return available[0]
    warnings.append({
        "code": conflict_code,
        "detail": "conflicting values across artifacts: %r" % available,
    })
    return None


def _any_subsystem_structural(subsystem_reports):
    for report in subsystem_reports.values():
        if report is None:
            continue
        for candidate in report.get("diagnosticCandidates", []) or []:
            if isinstance(candidate, dict) and "structural" in str(
                    candidate.get("category", "")):
                return True
    return False


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_input_evidence(perf, snapshot, subsystem_reports, warnings):
    # Alignment aggregation: performance_report is authoritative when
    # it carries alignmentStatus; otherwise subsystem reports provide
    # it (unique value wins; conflicts are deterministic).
    perf_alignment = (
        perf.get("sceneStateAlignment", {}).get("alignmentStatus")
        if perf is not None and isinstance(perf.get("sceneStateAlignment"),
                                           dict)
        else None)

    subsystem_alignments = []
    alignment_sources = []
    if perf_alignment is not None:
        alignment_sources.append("performance_report")
    else:
        for key in SUBSYSTEM_ORDER:
            report = subsystem_reports.get(key)
            if report is None:
                continue
            value = (report.get("sceneStateAlignment") or {}).get(
                "alignmentStatus")
            if value is not None:
                subsystem_alignments.append(value)
                alignment_sources.append("%s_report" % key)

    unique_alignments = list(dict.fromkeys(
        [v for v in subsystem_alignments if v is not None]))
    if perf_alignment is not None:
        alignment_status = perf_alignment
    elif len(unique_alignments) == 1:
        alignment_status = unique_alignments[0]
    elif len(unique_alignments) > 1:
        alignment_status = "conflicting_subsystem_alignment"
        warnings.append({
            "code": "ALIGNMENT_STATUS_CONFLICT",
            "detail": "subsystem reports disagree on alignmentStatus: %r"
                      % unique_alignments,
        })
    else:
        alignment_status = None

    # Tri-state aggregation: missing -> null, explicit false stays
    # false, conflicts are deterministic (null + warning).
    perf_timing = (perf.get("status", {}).get("gpuTimingAvailable")
                   if perf is not None and isinstance(perf.get("status"),
                                                      dict)
                   else None)
    subsystem_timing = [
        tri_state_bool((report.get("status") or {}).get("gpuTimingAvailable"))
        for report in subsystem_reports.values() if report is not None]
    gpu_timing = aggregate_tri_state(
        tri_state_bool(perf_timing), subsystem_timing,
        "GPU_TIMING_STATUS_CONFLICT", warnings)

    perf_attribution = (perf.get("status", {}).get(
        "directObjectAttributionAllowed")
        if perf is not None and isinstance(perf.get("status"), dict)
        else None)
    subsystem_attribution = [
        tri_state_bool((report.get("status") or {}).get(
            "directObjectAttributionAllowed"))
        for report in subsystem_reports.values() if report is not None]
    attribution = aggregate_tri_state(
        tri_state_bool(perf_attribution), subsystem_attribution,
        "ATTRIBUTION_STATUS_CONFLICT", warnings)

    perf_structural = bool(
        perf is not None and perf.get("structuralFindings"))
    subsystem_structural = _any_subsystem_structural(subsystem_reports)

    availability = {
        "performanceReportAvailable": perf is not None,
        "performanceSnapshotAvailable": snapshot is not None,
        "subsystemReportAvailability": {
            key: report is not None
            for key, report in subsystem_reports.items()
        },
        # perf structuralFindings availability specifically.
        "renderDocStructuralEvidenceAvailable": perf_structural,
        "performanceReportStructuralEvidenceAvailable": perf_structural,
        # Planning evidence: perf structural OR any subsystem
        # structural candidate.
        "renderDocPlanningEvidenceAvailable": perf_structural
        or subsystem_structural,
        "gpuTimingAvailable": gpu_timing,
        "sceneStateAlignmentStatus": alignment_status,
        "sceneStateAlignmentSources": alignment_sources,
        "directObjectAttributionAllowed": attribution,
    }
    if perf is None:
        warnings.append({
            "code": "PERFORMANCE_REPORT_MISSING",
            "detail": "performance_report.json unavailable; structural "
                      "pass evidence absent",
        })
    for key, report in subsystem_reports.items():
        if report is None:
            warnings.append({
                "code": "SUBSYSTEM_REPORT_MISSING",
                "detail": "%s unavailable" % SUBSYSTEM_REPORT_FILES[key],
            })
    return availability


def build_pass_inventory(perf):
    """Preserves each pass's own metric family; never combines draw
    and dispatch, never ranks rawElementInstanceWork across families."""
    inventory = []
    if perf is None:
        return inventory
    findings = perf.get("structuralFindings", {})
    if not isinstance(findings, dict):
        return inventory
    for family in ("draw", "compute", "mixed"):
        for entry in findings.get(family, []) or []:
            if not isinstance(entry, dict) or "pass" not in entry:
                continue
            pass_name = entry.get("pass")
            inventory.append({
                "passId": pass_name,
                "canonicalName": PASS_CANONICAL_NAMES.get(
                    pass_name, pass_name),
                "available": True,
                "metricFamily": entry.get("metricFamily", family),
                "drawCount": entry.get("drawCount"),
                "dispatchCount": entry.get("dispatchCount"),
                "meshDispatchCount": entry.get("meshDispatchCount"),
                "sumNumIndicesRaw": entry.get("sumNumIndicesRaw"),
                "rawElementInstanceWork": entry.get(
                    "rawElementInstanceWork"),
                "gpuTimingAvailable": bool(entry.get("timingAvailable",
                                                    False)),
                "gpuTimeMs": entry.get("gpuTimeMs"),
                "sourceArtifact": "performance_report",
                "evidenceSemantics": [
                    "scene-level structural evidence; not object-level "
                    "attribution.",
                    "drawCount and dispatchCount are different "
                    "dimensions and must not be summed.",
                    "sumNumIndicesRaw is a raw submitted index count "
                    "and must not be reinterpreted as geometry "
                    "primitive counts.",
                    "rawElementInstanceWork is structural workload, "
                    "not GPU time.",
                ],
            })
    # Stable order: keep the artifact's family order (draw, compute,
    # mixed) - fully deterministic.
    return inventory


def build_subsystem_context(subsystem_reports):
    context = []
    for key in SUBSYSTEM_ORDER:
        report = subsystem_reports.get(key)
        if report is None:
            context.append({
                "subsystemId": key,
                "reportAvailable": False,
                "candidateCount": 0,
                "candidateIds": [],
                "coveragePartial": None,
                "alignmentStatus": None,
                "gpuTimingAvailable": None,
            })
            continue
        candidates = []
        for candidate in report.get("diagnosticCandidates", []) or []:
            if isinstance(candidate, dict) and candidate.get("id"):
                candidates.append({
                    "id": candidate["id"],
                    "category": candidate.get("category"),
                    "priorityHint": candidate.get("priorityHint"),
                })
        coverage = report.get("coverage") or {}
        context.append({
            "subsystemId": key,
            "reportAvailable": True,
            "candidateCount": len(candidates),
            "candidateIds": candidates,
            "coveragePartial": bool(
                coverage.get("materialCoverageStatus") == "partial"
                or coverage.get("niagaraMaterialCoverageStatus")
                == "partial"
                or coverage.get("volumeCoverageStatus") == "partial"
                or coverage.get("cameraPostProcessCoverageStatus")
                == "partial"),
            "alignmentStatus": (report.get("sceneStateAlignment") or {}
                                ).get("alignmentStatus"),
            "gpuTimingAvailable": report.get("status", {}).get(
                "gpuTimingAvailable", False) if report.get("status") else None,
        })
    return context


def build_investigation_candidates(perf, inventory, subsystem_reports,
                                   availability):
    """Deterministic priority rules:
      high   = evidence gap that blocks attribution, or a subsystem
               structural candidate marked high, or a subsystem
               diagnostic demand without timing/correlation evidence.
      medium = structural evidence without a direct diagnostic demand.
      low    = peripheral related context only.
    No draw/dispatch/index thresholds anywhere (that belongs to the
    future Rule Engine stage)."""
    candidates = []

    # --- subsystem candidates -------------------------------------
    for key in SUBSYSTEM_ORDER:
        report = subsystem_reports.get(key)
        if report is None:
            continue
        structural = None
        for candidate in report.get("diagnosticCandidates", []) or []:
            if not isinstance(candidate, dict):
                continue
            # Generic match: any structural-context category (covers
            # scene_structural, vsm_nanite_structural,
            # scene_basepass_structural_context, ...).
            if "structural" in str(candidate.get("category", "")):
                structural = candidate
                break
        if structural is None:
            continue
        inherited = structural.get("priorityHint")
        if inherited == "high":
            priority = "high"
        elif inherited == "medium":
            priority = "medium"
        else:
            priority = "medium"

        reasons = ["SUBSYSTEM_STRUCTURAL_CANDIDATE"]
        if inherited is not None:
            reasons.append("SUBSYSTEM_PRIORITY_INHERITED")
        facts = ["%s report provides scene-level structural candidate %r "
                 "(priorityHint=%r)."
                 % (key, structural.get("id"), inherited)]
        next_types = ["representative_draws", "object_correlation"]
        requires_timing = True
        requires_correlation = True
        source_ids = ["%s_report:%s" % (key, structural.get("id"))]
        if key == "foliage":
            # Foliage is not a RenderDoc pass: only pass context
            # association, never a "FoliagePass".
            facts.append("foliage subsystem is not a single RenderDoc "
                         "pass; relevant pass context includes PrePass, "
                         "BasePass and Shadow.")
            next_types = ["representative_draws", "object_correlation"]
        candidates.append({
            "candidateId": "subsystem.%s" % key,
            "scopeType": "subsystem",
            "scopeId": key,
            "investigationPriority": priority,
            "priorityReasonCodes": reasons,
            "facts": facts,
            "nextEvidenceTypes": next_types,
            "requiresTiming": requires_timing,
            "requiresObjectCorrelation": requires_correlation,
            "sourceCandidateIds": source_ids,
        })

    # --- evidence gaps (only on explicit false / explicit status;
    # unknown evidence never claims "unavailable") -----------------
    if availability.get("gpuTimingAvailable") is False:
        candidates.append({
            "candidateId": "evidence_gap.gpu_timing",
            "scopeType": "evidence_gap",
            "scopeId": "gpu_timing",
            "investigationPriority": "high",
            "priorityReasonCodes": ["EVIDENCE_GAP_TIMING"],
            "facts": ["gpuTimingAvailable=false: actual GPU cost cannot "
                      "be confirmed; timing evidence is required before "
                      "any GPU-cost conclusion."],
            "nextEvidenceTypes": ["gpu_timing"],
            "requiresTiming": True,
            "requiresObjectCorrelation": False,
            "sourceCandidateIds": ["aggregated:status.gpuTimingAvailable"],
        })

    if availability.get("directObjectAttributionAllowed") is False:
        candidates.append({
            "candidateId": "evidence_gap.object_correlation",
            "scopeType": "evidence_gap",
            "scopeId": "object_correlation",
            "investigationPriority": "high",
            "priorityReasonCodes": ["EVIDENCE_GAP_ATTRIBUTION"],
            "facts": ["directObjectAttributionAllowed=false: no UE "
                      "object -> RenderDoc action mapping exists; "
                      "object-level causal conclusions are forbidden."],
            "nextEvidenceTypes": ["object_correlation"],
            "requiresTiming": False,
            "requiresObjectCorrelation": True,
            "sourceCandidateIds": ["aggregated:status.directObjectAttributionAllowed"],
        })

    alignment_status = availability.get("sceneStateAlignmentStatus")
    if alignment_status in ("same_level_scene_state_unverified",
                            "conflicting_subsystem_alignment"):
        candidates.append({
            "candidateId": "evidence_gap.alignment",
            "scopeType": "evidence_gap",
            "scopeId": "alignment",
            "investigationPriority": "medium",
            "priorityReasonCodes": ["ALIGNMENT_UNVERIFIED"],
            "facts": ["sceneStateAlignmentStatus=%s: same level package "
                      "does not prove identical scene state; object-level "
                      "causal conclusions are forbidden." % alignment_status],
            "nextEvidenceTypes": [],
            "requiresTiming": False,
            "requiresObjectCorrelation": True,
            "sourceCandidateIds": ["aggregated:sceneStateAlignmentStatus"],
        })

    # --- pass-level candidates -------------------------------------
    subsystem_seen = {
        c["scopeId"] for c in candidates
        if c["scopeType"] == "subsystem"
    }
    for entry in inventory:
        pass_name = entry["passId"]
        subsystem = PASS_TO_SUBSYSTEM.get(pass_name)
        if subsystem is not None and subsystem in subsystem_seen:
            # Covered by the stronger subsystem candidate.
            continue
        if subsystem is not None:
            priority = "medium"
            reasons = ["PASS_STRUCTURAL_CONTEXT"]
            facts = ["%s has scene-level structural evidence (%s family)."
                     % (entry["canonicalName"], entry["metricFamily"])]
        else:
            priority = "low"
            reasons = ["PASS_STRUCTURAL_CONTEXT"]
            facts = ["%s has scene-level structural evidence (%s family); "
                     "peripheral related context only."
                     % (entry["canonicalName"], entry["metricFamily"])]
        next_types = ["representative_draws", "pipeline_state"]
        candidates.append({
            "candidateId": "pass.%s" % pass_name,
            "scopeType": "pass",
            "scopeId": pass_name,
            "investigationPriority": priority,
            "priorityReasonCodes": reasons,
            "facts": facts,
            "nextEvidenceTypes": next_types,
            "requiresTiming": True,
            "requiresObjectCorrelation": True,
            "sourceCandidateIds": ["performance_report:structuralFindings"],
        })

    # --- deterministic ordering + cap ------------------------------
    candidates.sort(key=lambda c: candidate_order_key(c, inventory))
    primary = candidates[:MAX_PRIMARY_CANDIDATES]
    deferred = candidates[MAX_PRIMARY_CANDIDATES:]
    for candidate in deferred:
        candidate["deferredToLaterRound"] = True
    return primary, deferred


def candidate_order_key(candidate, inventory):
    """The single canonical ordering key (priority rank, then the
    canonical bucket). Validation reuses exactly this function."""
    rank = PRIORITY_RANK[candidate["investigationPriority"]]
    if candidate["scopeType"] == "subsystem":
        bucket = SUBSYSTEM_ORDER.index(candidate["scopeId"])
    elif candidate["scopeType"] == "evidence_gap":
        bucket = len(SUBSYSTEM_ORDER) + EVIDENCE_GAP_ORDER.index(
            candidate["scopeId"])
    else:
        bucket = len(SUBSYSTEM_ORDER) + len(EVIDENCE_GAP_ORDER) \
            + next(i for i, e in enumerate(inventory)
                   if e["passId"] == candidate["scopeId"])
    return (rank, bucket)


def build_deferred_evidence():
    """Explicitly 'not now' list to keep 13.2 from expanding without
    bound."""
    return [
        {
            "evidenceType": "gpu_timing",
            "reason": "timing acquisition belongs to a later stage "
                      "(e.g. Unreal Insights / CSV Profiler); 13.1 only "
                      "plans.",
            "deferredTo": "future_timing_stage",
        },
        {
            "evidenceType": "full_shader_inspection",
            "reason": "only planned when a specific candidate "
                      "explicitly requires shader evidence.",
            "deferredTo": "candidate_specific_drilldown",
        },
        {
            "evidenceType": "resource_residency",
            "reason": "no resource-evidence demand in the current "
                      "artifact.",
            "deferredTo": "candidate_specific_drilldown",
        },
    ]


def build_analysis_constraints(availability):
    return {
        "plannerOnly": True,
        "renderDocMcpCalls": 0,
        "unrealMcpCalls": 0,
        "renderDocTraversal": False,
        "sceneRead": False,
        "routeTargetExecution": False,
        "gpuTimingRequiredForBottleneckClaim": True,
        "directObjectAttributionAllowed":
            availability.get("directObjectAttributionAllowed"),
        "investigationPriorityIsNotSeverity": True,
        "noThresholdBasedPriority": True,
        "objectLevelCausalConclusionAllowed": False,
    }


FORBIDDEN_CAUSAL_KEYS = ("objectCause", "causalActor", "causedByActor",
                         "actorAttribution")
FORBIDDEN_CAUSAL_TOKENS = ("caused by", "caused the", "导致", "造成了")


def _collect_user_text(plan):
    """Serialized user-consumable sections only (candidates, pass
    inventory semantics, subsystem context). Constraint field names are
    contract text, not claims."""
    return json.dumps({
        "investigationCandidates": plan.get("investigationCandidates", []),
        "passInventory": plan.get("passInventory", []),
        "subsystemContext": plan.get("subsystemContext", []),
        "deferredEvidence": plan.get("deferredEvidence", []),
    }, ensure_ascii=False).lower()


def build_validation(perf, plan):
    output_text = json.dumps(plan, ensure_ascii=False).lower()
    user_text = _collect_user_text(plan)
    keys = []

    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                keys.append(key)
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(plan)
    candidates = plan.get("investigationCandidates", [])
    constraints = plan.get("analysisConstraints", {})

    # objectAttributionGuardrail: no causal-attribution fields and no
    # causal claim tokens anywhere in user-consumable text.
    causal_keys_present = [k for k in FORBIDDEN_CAUSAL_KEYS if k in keys]
    causal_tokens_present = [t for t in FORBIDDEN_CAUSAL_TOKENS
                             if t in user_text]
    attribution_guardrail = not (causal_keys_present
                                 or causal_tokens_present)

    # sceneAlignmentGuardrail: object-level causal conclusions must be
    # disallowed AND none may appear in user text.
    alignment_guardrail = (
        constraints.get("objectLevelCausalConclusionAllowed") is False
        and not causal_tokens_present
        and not causal_keys_present)

    # noMcpCalls: computed from the planner contract itself.
    no_mcp = (
        constraints.get("renderDocMcpCalls") == 0
        and constraints.get("unrealMcpCalls") == 0
        and constraints.get("renderDocTraversal") is False)

    # stableOrdering: exact candidate-ID order vs the same canonical
    # key used by the planner (no second sorting logic).
    expected_ids = [
        c["candidateId"]
        for c in sorted(candidates,
                        key=lambda c: candidate_order_key(
                            c, plan.get("passInventory", [])))]
    actual_ids = [c["candidateId"] for c in candidates]
    stable = actual_ids == expected_ids and len(set(actual_ids)) \
        == len(actual_ids)

    return {
        "sourceSchemaValid": perf is not None
            and isinstance(perf.get("structuralFindings"), dict),
        "passMetricFamilyPreserved": all(
            entry.get("metricFamily") in ("draw", "compute", "mixed")
            for entry in plan.get("passInventory", [])),
        "mixedFamilyNotCombined": not any(
            key in keys for key in FORBIDDEN_COMBINED_KEYS),
        "noTriangleInference": "triangle" not in output_text,
        "noTimingBottleneckClaim": not any(
            key in keys for key in ("bottleneck", "severity")),
        "investigationPriorityNotSeverity": not any(
            key in keys for key in FORBIDDEN_SEVERITY_KEYS),
        "candidateSourceTraceable": all(
            candidate.get("sourceCandidateIds")
            for candidate in candidates),
        "representativeSamplesNotPopulationClaims": not any(
            token in output_text for token in FORBIDDEN_DISTRIBUTION_TOKENS),
        "objectAttributionGuardrail": attribution_guardrail,
        "sceneAlignmentGuardrail": alignment_guardrail,
        "candidateLimitRespected": len(candidates) <= MAX_PRIMARY_CANDIDATES,
        "stableOrdering": stable,
        "noMcpCalls": no_mcp,
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    saved = os.path.join(root, "Saved", "TAAgent")
    tools = os.path.join(root, "Tools", "TAAgent")
    return {
        "saved": saved,
        "output": os.path.join(saved, "renderdoc_analysis_plan.json"),
        "tools": tools,
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="13.1 RenderDoc Strategy Planner: deterministic "
                    "evidence -> analysis plan (PLAN ONLY).")
    parser.add_argument("--saved-dir", default=defaults["saved"],
                        help="TAAgent Saved directory. "
                             "Default: %s" % defaults["saved"])
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path for renderdoc_analysis_plan.json. "
                             "Default: %s" % defaults["output"])
    args = parser.parse_args()

    warnings = []

    perf = load_optional(os.path.join(args.saved_dir,
                                      "performance_report.json"))
    snapshot = load_optional(os.path.join(args.saved_dir,
                                          "performance_snapshot.json"))
    subsystem_reports = {
        key: load_optional(os.path.join(args.saved_dir, filename))
        for key, filename in SUBSYSTEM_REPORT_FILES.items()
    }

    availability = build_input_evidence(
        perf, snapshot, subsystem_reports, warnings)
    inventory = build_pass_inventory(perf)
    subsystem_context = build_subsystem_context(subsystem_reports)

    has_planning_evidence = availability.get(
        "renderDocPlanningEvidenceAvailable")
    perf_schema_valid = perf is None or isinstance(
        perf.get("structuralFindings"), dict)

    if not perf_schema_valid:
        plan_status = "invalid"
    elif not has_planning_evidence:
        plan_status = "insufficient_evidence"
    elif availability.get("performanceReportStructuralEvidenceAvailable"):
        plan_status = "ready"
    else:
        plan_status = "partial"

    candidates, deferred_candidates = (
        build_investigation_candidates(
            perf, inventory, subsystem_reports, availability)
        if has_planning_evidence else ([], []))

    deferred_evidence = build_deferred_evidence()
    deferred_evidence += [
        {
            "evidenceType": "candidate.%s" % c["candidateId"],
            "reason": "exceeded the primary candidate limit; "
                      "deferred to a later screening round.",
            "deferredTo": "later_screening_round",
        }
        for c in deferred_candidates
    ]

    # Unknown evidence is uncertainty, never "unavailable".
    if availability.get("gpuTimingAvailable") is None:
        deferred_evidence.append({
            "evidenceType": "gpu_timing_unknown",
            "reason": "no artifact explicitly reports gpuTimingAvailable; "
                      "timing evidence availability is unknown.",
            "deferredTo": "timing_evidence_acquisition",
        })
        warnings.append({
            "code": "TIMING_EVIDENCE_UNKNOWN",
            "detail": "gpuTimingAvailable is null: no artifact provides "
                      "an explicit timing status",
        })
    if availability.get("directObjectAttributionAllowed") is None:
        deferred_evidence.append({
            "evidenceType": "object_attribution_unknown",
            "reason": "no artifact explicitly reports "
                      "directObjectAttributionAllowed; attribution "
                      "availability is unknown.",
            "deferredTo": "attribution_evidence_acquisition",
        })
        warnings.append({
            "code": "ATTRIBUTION_EVIDENCE_UNKNOWN",
            "detail": "directObjectAttributionAllowed is null: no "
                      "artifact provides an explicit attribution status",
        })

    plan = {
        "schemaVersion": 1,
        "reportType": "renderdoc_analysis_plan",
        "planStatus": plan_status,
        "inputEvidence": availability,
        "analysisConstraints": build_analysis_constraints(availability),
        "passInventory": inventory,
        "subsystemContext": subsystem_context,
        "investigationCandidates": candidates,
        "deferredEvidence": deferred_evidence,
        "plannerWarnings": warnings,
        "validation": {},
    }
    plan["validation"] = build_validation(perf, plan)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("planStatus: %s" % plan["planStatus"])
    print("passInventory: %d entries" % len(inventory))
    print("subsystemContext: %d entries" % len(subsystem_context))
    print("investigationCandidates: %d" % len(candidates))
    for candidate in candidates:
        print("  [%s] %s (%s)" % (candidate["investigationPriority"],
                                  candidate["candidateId"],
                                  candidate["scopeType"]))
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
