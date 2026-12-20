#!/usr/bin/env python3
r"""build_postprocess_report.py - Deterministic PostProcess Report Builder.

Merges UE loaded-scene PostProcess configuration facts
(GetPostProcessRenderSummary output, schemaVersion 1) with the RenderDoc
scene-level PostProcessing structural evidence already present in
performance_report.json into a compact, machine-readable
postprocess_report.json for the DiagnosePostProcess Skill.

This builder is deterministic and only:
  - normalizes inputs
  - compresses UE PostProcess configuration facts
  - merges RenderDoc scene-level PostProcessing structural context
  - annotates scene-state alignment and coverage
  - organizes candidate populations
  - runs data-quality checks
  - emits analysis constraints

It does NOT:
  - call Unreal MCP or RenderDoc MCP
  - rescan UE or re-traverse RenderDoc
  - read performance_snapshot.json
  - infer final blended PostProcessSettings
  - guess the current capture camera
  - claim volume/camera/material -> draw/dispatch attribution
  - claim GPU bottlenecks, GPU ms, or optimization percentages

Usage:
  python Tools\TAAgent\build_postprocess_report.py
  python Tools\TAAgent\build_postprocess_report.py ^
      --postprocess-summary Saved\TAAgent\postprocess_render_summary.json ^
      --performance-report Saved\TAAgent\performance_report.json ^
      --output Saved\TAAgent\postprocess_report.json
"""

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

BUCKET_KEYS = [
    "unboundPostProcessVolumes",
    "boundedPostProcessVolumes",
    "nonZeroPriorityVolumes",
    "nonDefaultBlendWeightVolumes",
    "cameraPostProcessSources",
    "sourcesWithOverrides",
    "topByOverrideCount",
    "sourcesWithWeightedBlendables",
    "postProcessMaterialSources",
    "nonZeroWeightedBlendables",
]

COMPACT_BUCKET_ENTRY_FIELDS = [
    "sourceType",
    "actorLabel",
    "componentName",
    "enabled",
    "unbound",
    "priority",
    "blendRadius",
    "blendWeight",
    "cameraPostProcessBlendWeight",
    "overrideCount",
    "overrideCategories",
    "weightedBlendableCount",
    "postProcessMaterialCount",
    "currentCaptureApplicability",
]

MAX_BUCKET_ENTRIES = 7

POSTPROCESSING_PASS_NAME = "postProcessing"
RELATED_PASS_KEYS = ["translucency"]

PERF_CANDIDATE_ID_BY_PASS = {
    "postProcessing": "mixed_workload_postProcessing",
}

SCENE_STATE_ALIGNMENT_REASON = (
    "The UE PostProcess summary is a loaded-scene snapshot and no shared "
    "capture/streaming-state identity proves that it matches the RenderDoc "
    "capture exactly."
)

MIXED_FAMILY_SEMANTICS = [
    "drawCount and dispatchCount are different dimensions and cannot be "
    "summed.",
    "No combined workload score exists for this mixed metric family.",
    "rawElementInstanceWork does not represent compute dispatch workload.",
    "rawElementInstanceWork does not represent GPU time.",
    "sumNumIndicesRaw is not a triangle count.",
    "Scene-level structural evidence is not a GPU bottleneck claim.",
]

BASE_PASS_SEMANTICS = [
    "PostProcessing pass evidence is scene-level RenderDoc structural "
    "evidence.",
    "It is not source-level UE attribution (no volume/camera/material -> "
    "draw/dispatch mapping exists).",
    "drawCount != configuration source count",
    "dispatchCount != configuration source count",
    "structural evidence != GPU bottleneck",
]

ZERO_OVERRIDES_SEMANTICS = (
    "settingsSourceWithOverridesCount == 0 only means the Tool's supported "
    "explicit override fields show no enabled override. It does NOT mean "
    "the scene has zero PostProcess effects, and it does NOT explain or "
    "contradict captured PostProcessing structural work."
)

TOP_BY_OVERRIDE_COUNT_SEMANTICS = (
    "topByOverrideCount is a deterministic ordering of all sources by "
    "overrideCount (zero included). A non-empty bucket does NOT mean "
    "overrides exist; only settingsSourceWithOverridesCount / "
    "totalSupportedOverrideCount / the sourcesWithOverrides bucket prove "
    "that."
)

SOURCE_SCOPE = "loaded_scene_postprocess_configuration_sources"
VOLUME_SCOPE = "loaded_scene_postprocess_volumes"
CAMERA_SCOPE = "loaded_scene_camera_postprocess_sources"
OVERRIDE_FIELD_SCOPE = "supported_postprocess_override_fields"
BLENDABLE_ENTRY_SCOPE = "loaded_scene_weighted_blendable_entries"
PP_MATERIAL_ENTRY_SCOPE = "loaded_scene_postprocess_material_entries"
UNIQUE_PP_MATERIAL_SCOPE = "unique_loaded_scene_postprocess_materials"

FACTOR_COUNTER_MAPPING = {
    "settingsSourcePopulation": ("settingsSourceCount", SOURCE_SCOPE),
    "volumeSourcePopulation": ("postProcessVolumeCount", VOLUME_SCOPE),
    "enabledVolumePopulation": ("enabledPostProcessVolumeCount", VOLUME_SCOPE),
    "unboundVolumePopulation": ("unboundPostProcessVolumeCount", VOLUME_SCOPE),
    "cameraSourcePopulation": ("cameraComponentCount", CAMERA_SCOPE),
    "nonZeroCameraBlendWeightPopulation": (
        "cameraWithNonZeroPostProcessBlendWeightCount", CAMERA_SCOPE),
    "sourcesWithSupportedOverridesPopulation": (
        "settingsSourceWithOverridesCount", SOURCE_SCOPE),
    "supportedOverrideFieldPopulation": (
        "totalSupportedOverrideCount", OVERRIDE_FIELD_SCOPE),
    "weightedBlendableEntryPopulation": (
        "weightedBlendableEntryCount", BLENDABLE_ENTRY_SCOPE),
    "nonZeroWeightedBlendableEntryPopulation": (
        "nonZeroWeightedBlendableEntryCount", BLENDABLE_ENTRY_SCOPE),
    "postProcessMaterialEntryPopulation": (
        "postProcessMaterialEntryCount", PP_MATERIAL_ENTRY_SCOPE),
    "uniquePostProcessMaterialPopulation": (
        "uniquePostProcessMaterialCount", UNIQUE_PP_MATERIAL_SCOPE),
}

CONTEXT_FACTOR_KEYS = (
    "overrideCategoryContext",
    "postProcessLocationContext",
    "captureCameraIdentity",
)

ANALYSIS_CONSTRAINTS = [
    "loaded-scene source != current-frame participant",
    "loaded camera source != active capture camera",
    "currentCaptureCameraKnown=false disables camera->capture attribution",
    "enabled/unbound/priority/blend are configuration facts",
    "camera blend weight != active camera proof",
    "supported override count != complete FPostProcessSettings universe",
    "zero supported overrides != zero PostProcessing",
    "zero WeightedBlendables != zero PostProcessing",
    "overrideCount != effect count",
    "overrideCount != pass count",
    "overrideCount != GPU-cost score",
    "PostProcessVolume priority != performance priority",
    "WeightedBlendable weight != GPU cost",
    "MD_PostProcess material != current-frame participation",
    "override category component/source counts may overlap",
    "topByOverrideCount non-empty != overrides exist",
    "drawCount != object/source count",
    "dispatchCount != object/source count",
    "mixed draw/dispatch cannot be summed",
    "rawElementInstanceWork != GPU time",
    "sumNumIndicesRaw != triangles",
    "no direct source -> RenderDoc action mapping",
    "same Level != same scene state",
    "no GPU timing => no confirmed bottleneck",
]

REQUIRED_LANGUAGE = [
    "loaded-scene PostProcess configuration source",
    "scene-level structural evidence",
    "supported explicit override",
    "current capture camera unknown",
    "representative configuration sample",
    "requires capture-camera validation",
    "requires runtime validation",
    "mixed metric family",
]

FORBIDDEN_LANGUAGE = [
    "PostProcessing is the bottleneck",
    "PostProcessing bottleneck",
    "Bloom is expensive",
    "DOF is expensive",
    "Motion Blur is expensive",
    "this volume caused",
    "this camera caused",
    "this material caused",
    "higher Priority means more cost",
    "more overrides means slower",
    "no PostProcess effects",
    "PostProcessing is disabled",
    "no PostProcessing work",
    "GPU cost is",
    "GPU time is",
    "will improve",
    "% faster",
]

FORBIDDEN_COMBINED_KEYS = [
    "combinedScore",
    "combinedWork",
    "drawDispatchTotal",
    "totalOperations",
]

FORBIDDEN_STRUCTURAL_KEYS = [
    "noOverridesMeansNoPostProcessing",
    "explicitConfigExplainsStructuralWork",
    "activeCameraSource",
]


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_json_file(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_postprocess_summary(path):
    """Load the UE PostProcess summary. Accepts both the raw MCP
    envelope and an unwrapped object. Fatal on missing/invalid input and
    fatal when schemaVersion != 1."""
    if not os.path.isfile(path):
        print("ERROR [POSTPROCESS_SUMMARY_INPUT_MISSING]: postprocess summary file not found: %s" % path)
        sys.exit(1)
    try:
        data = load_json_file(path)
    except Exception as exc:  # noqa: BLE001 - report a clean fatal error
        print("ERROR [POSTPROCESS_SUMMARY_INPUT_MISSING]: cannot parse %s: %s" % (path, exc))
        sys.exit(1)
    if isinstance(data, dict) and isinstance(data.get("returnValue"), dict):
        data = data["returnValue"]
    if not isinstance(data, dict):
        print("ERROR [POSTPROCESS_SUMMARY_INPUT_MISSING]: root of %s is not a JSON object" % path)
        sys.exit(1)
    if data.get("schemaVersion") != 1:
        print("ERROR [POSTPROCESS_SUMMARY_SCHEMA_MISMATCH]: expected schemaVersion 1, "
              "got %r in %s" % (data.get("schemaVersion"), path))
        sys.exit(1)
    if not data.get("bSuccess", False):
        print("ERROR [POSTPROCESS_SUMMARY_NOT_SUCCESSFUL]: bSuccess is false in %s" % path)
        sys.exit(1)
    return data


def load_performance_report(path):
    """Load the performance report. Non-fatal: returns None when missing
    or unparseable so the builder can still emit partial UE facts."""
    if not os.path.isfile(path):
        return None
    try:
        data = load_json_file(path)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def builder_warning(code, detail):
    return {"source": "builder", "type": code, "detail": detail}


def compact_bucket_entry(entry):
    return {
        key: entry[key] for key in COMPACT_BUCKET_ENTRY_FIELDS
        if key in entry
    }


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_status(source, perf_available, evidence_available, gpu_timing):
    coverage = source.get("coverage", {})
    return {
        "postProcessSummaryAvailable": True,
        "performanceReportAvailable": perf_available,
        "postProcessingStructuralEvidenceAvailable": evidence_available,
        "gpuTimingAvailable": gpu_timing,
        "sceneStateAlignmentVerified": False,
        "directObjectAttributionAllowed": False,
        "currentCaptureCameraKnown": bool(
            coverage.get("currentCaptureCameraKnown", False)),
        "volumeCoverageStatus": coverage.get("volumeCoverageStatus"),
        "cameraPostProcessCoverageStatus": coverage.get(
            "cameraPostProcessCoverageStatus"),
        "weightedBlendableCoverageStatus": coverage.get(
            "weightedBlendableCoverageStatus"),
    }


def build_context(source, perf):
    context = {}
    for key in ("levelPackage", "worldName", "featureLevel", "shaderPlatform"):
        context[key] = source.get("context", {}).get(key)
    if perf is not None and isinstance(perf.get("sceneOverview"), dict):
        context["renderDocSceneOverview"] = {
            "worldName": perf["sceneOverview"].get("worldName"),
            "levelPackage": perf["sceneOverview"].get("levelPackage"),
        }
    else:
        context["renderDocSceneOverview"] = None
    return context


def build_scene_state_alignment(source, perf, warnings):
    source_level = source.get("context", {}).get("levelPackage")
    perf_level = None
    if perf is not None:
        perf_level = perf.get("sceneOverview", {}).get("levelPackage")

    if perf_level is None or source_level is None:
        level_match = None
        status = "unknown"
    elif source_level == perf_level:
        level_match = True
        status = "same_level_scene_state_unverified"
    else:
        level_match = False
        status = "level_mismatch"
        warnings.append(builder_warning(
            "POSTPROCESS_LEVEL_MISMATCH",
            "postprocess summary levelPackage %r != performance report levelPackage %r"
            % (source_level, perf_level)))
    return {
        "levelMatch": level_match,
        "alignmentStatus": status,
        "directObjectAttributionAllowed": False,
        "reason": SCENE_STATE_ALIGNMENT_REASON,
    }


def build_coverage(source):
    coverage = source.get("coverage", {})
    return {
        "volumeCoverageStatus": coverage.get("volumeCoverageStatus"),
        "cameraPostProcessCoverageStatus": coverage.get(
            "cameraPostProcessCoverageStatus"),
        "weightedBlendableCoverageStatus": coverage.get(
            "weightedBlendableCoverageStatus"),
        "currentCaptureCameraKnown": bool(
            coverage.get("currentCaptureCameraKnown", False)),
        "notes": list(coverage.get("notes", [])),
    }


def build_postprocessing_structural_evidence(perf, warnings):
    evidence = {
        "available": False,
        "canonicalName": "postProcessing",
        "metricFamily": None,
        "drawCount": None,
        "dispatchCount": None,
        "meshDispatchCount": None,
        "sumNumIndicesRaw": None,
        "rawElementInstanceWork": None,
        "executionEventId": None,
        "gpuTimeMs": None,
        "timingAvailable": False,
        "semantics": BASE_PASS_SEMANTICS,
    }
    if perf is None:
        warnings.append(builder_warning(
            "POSTPROCESS_PERFORMANCE_REPORT_MISSING",
            "performance report unavailable; PostProcessing structural evidence omitted"))
        return evidence
    entry = None
    for family in ("draw", "compute", "mixed"):
        for candidate in perf.get("structuralFindings", {}).get(family, []):
            if candidate.get("pass") == POSTPROCESSING_PASS_NAME:
                entry = candidate
                break
        if entry is not None:
            break
    if entry is None:
        warnings.append(builder_warning(
            "POSTPROCESS_PASS_EVIDENCE_MISSING",
            "no postProcessing structural finding in performance report"))
        return evidence
    evidence["available"] = True
    evidence["metricFamily"] = entry.get("metricFamily")
    evidence["drawCount"] = entry.get("drawCount")
    evidence["dispatchCount"] = entry.get("dispatchCount")
    evidence["meshDispatchCount"] = entry.get("meshDispatchCount")
    evidence["sumNumIndicesRaw"] = entry.get("sumNumIndicesRaw")
    evidence["rawElementInstanceWork"] = entry.get("rawElementInstanceWork")
    evidence["executionEventId"] = entry.get("executionEventId")
    # Source-driven timing only (10.2.2 rule: never fabricated here).
    evidence["timingAvailable"] = entry.get("timingAvailable", False)
    evidence["gpuTimeMs"] = entry.get("gpuTimeMs")
    if entry.get("metricFamily") == "mixed":
        evidence["semantics"] = BASE_PASS_SEMANTICS + MIXED_FAMILY_SEMANTICS
    return evidence


def build_related_pass_context(perf, warnings):
    findings = {}
    if perf is not None:
        for family in ("draw", "compute", "mixed"):
            for entry in perf.get("structuralFindings", {}).get(family, []):
                pass_name = entry.get("pass")
                if pass_name:
                    findings[pass_name] = entry

    context = {
        "semantics": [
            "Translucency is related scene-level context, not a causal "
            "continuation of PostProcessing.",
            "Translucency and PostProcessing structural workloads must "
            "not be combined.",
        ],
    }
    for pass_name in RELATED_PASS_KEYS:
        entry = findings.get(pass_name)
        if entry is None:
            if perf is None:
                detail = "%s: performance report unavailable" % pass_name
            else:
                detail = ("%s: no structural finding in performance report"
                          % pass_name)
            warnings.append(builder_warning(
                "POSTPROCESS_PASS_EVIDENCE_MISSING", detail))
            context[pass_name] = {
                "available": False,
                "passName": pass_name,
                "metricFamily": None,
                "drawCount": None,
                "dispatchCount": None,
                "meshDispatchCount": None,
                "sumNumIndicesRaw": None,
                "rawElementInstanceWork": None,
                "executionEventId": None,
                "gpuTimeMs": None,
                "timingAvailable": False,
            }
            continue
        context[pass_name] = {
            "available": True,
            "passName": pass_name,
            "metricFamily": entry.get("metricFamily"),
            "drawCount": entry.get("drawCount"),
            "dispatchCount": entry.get("dispatchCount"),
            "meshDispatchCount": entry.get("meshDispatchCount"),
            "sumNumIndicesRaw": entry.get("sumNumIndicesRaw"),
            "rawElementInstanceWork": entry.get("rawElementInstanceWork"),
            "executionEventId": entry.get("executionEventId"),
            "gpuTimeMs": entry.get("gpuTimeMs"),
            "timingAvailable": entry.get("timingAvailable", False),
        }
    return context


def build_ue_configuration(source):
    s = source.get("summary", {})
    return {
        "postProcessVolumeCount": s.get("postProcessVolumeCount", 0),
        "enabledPostProcessVolumeCount": s.get("enabledPostProcessVolumeCount", 0),
        "disabledPostProcessVolumeCount": s.get("disabledPostProcessVolumeCount", 0),
        "unboundPostProcessVolumeCount": s.get("unboundPostProcessVolumeCount", 0),
        "boundedPostProcessVolumeCount": s.get("boundedPostProcessVolumeCount", 0),
        "cameraComponentCount": s.get("cameraComponentCount", 0),
        "cameraWithNonZeroPostProcessBlendWeightCount": s.get(
            "cameraWithNonZeroPostProcessBlendWeightCount", 0),
        "settingsSourceCount": s.get("settingsSourceCount", 0),
        "settingsSourceWithOverridesCount": s.get(
            "settingsSourceWithOverridesCount", 0),
        "totalSupportedOverrideCount": s.get("totalSupportedOverrideCount", 0),
        "weightedBlendableEntryCount": s.get("weightedBlendableEntryCount", 0),
        "nonZeroWeightedBlendableEntryCount": s.get(
            "nonZeroWeightedBlendableEntryCount", 0),
        "postProcessMaterialEntryCount": s.get("postProcessMaterialEntryCount", 0),
        "otherBlendableEntryCount": s.get("otherBlendableEntryCount", 0),
        "uniquePostProcessMaterialCount": s.get("uniquePostProcessMaterialCount", 0),
        "overrideCategoryBreakdown": s.get("overrideCategoryBreakdown", []),
        "postProcessLocationBreakdown": s.get("postProcessLocationBreakdown", []),
        "zeroOverridesSemantics": ZERO_OVERRIDES_SEMANTICS,
        "topByOverrideCountSemantics": TOP_BY_OVERRIDE_COUNT_SEMANTICS,
    }


def build_postprocess_factors(source):
    s = source.get("summary", {})

    def counted(name):
        field, scope = FACTOR_COUNTER_MAPPING[name]
        return {
            "count": s.get(field, 0),
            "countAvailable": True,
            "countScope": scope,
            "bucketRef": None,
            "semantics": "Full-scan counter mapped one-to-one to "
                         "ueConfiguration.%s (scope %s)." % (field, scope),
        }

    def context_factor(semantics):
        return {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": None,
            "semantics": semantics,
        }

    return {
        "settingsSourcePopulation": counted("settingsSourcePopulation"),
        "volumeSourcePopulation": counted("volumeSourcePopulation"),
        "enabledVolumePopulation": counted("enabledVolumePopulation"),
        "unboundVolumePopulation": counted("unboundVolumePopulation"),
        "cameraSourcePopulation": counted("cameraSourcePopulation"),
        "nonZeroCameraBlendWeightPopulation": counted(
            "nonZeroCameraBlendWeightPopulation"),
        "sourcesWithSupportedOverridesPopulation": counted(
            "sourcesWithSupportedOverridesPopulation"),
        "supportedOverrideFieldPopulation": counted(
            "supportedOverrideFieldPopulation"),
        "weightedBlendableEntryPopulation": counted(
            "weightedBlendableEntryPopulation"),
        "nonZeroWeightedBlendableEntryPopulation": counted(
            "nonZeroWeightedBlendableEntryPopulation"),
        "postProcessMaterialEntryPopulation": counted(
            "postProcessMaterialEntryPopulation"),
        "uniquePostProcessMaterialPopulation": counted(
            "uniquePostProcessMaterialPopulation"),
        "overrideCategoryContext": context_factor(
            "overrideCategoryBreakdown rows: sourceCount (a source counts "
            "once per category) and overrideFieldCount (field-level). "
            "Categories can overlap; no unified component count exists."),
        "postProcessLocationContext": context_factor(
            "postProcessLocationBreakdown is a PP material routing/"
            "configuration fact, never a GPU-cost ranking. Empty [] is "
            "kept as-is."),
        "captureCameraIdentity": context_factor(
            "currentCaptureCameraKnown is a coverage fact, not a "
            "population. No capture-camera identity is inferred."),
    }


def build_candidate_buckets(source, warnings):
    buckets = source.get("candidateBuckets", {})
    compacted = {}
    for key in BUCKET_KEYS:
        if key not in buckets:
            warnings.append(builder_warning(
                "POSTPROCESS_REQUIRED_BUCKET_MISSING",
                "source candidateBuckets is missing %r" % key))
            compacted[key] = []
            continue
        compacted[key] = [
            compact_bucket_entry(entry)
            for entry in buckets.get(key, [])[:MAX_BUCKET_ENTRIES]
        ]
    compacted["semantics"] = TOP_BY_OVERRIDE_COUNT_SEMANTICS
    return compacted


def build_diagnostic_candidates(source, evidence, perf):
    s = source.get("summary", {})
    coverage = source.get("coverage", {})

    def severity_hint(candidate_id):
        if perf is None:
            return None
        for entry in perf.get("diagnosticCandidates", []):
            if entry.get("id") == candidate_id:
                return entry.get("severityHint")
        return None

    def candidate(candidate_id, category, fact, inference,
                  requires, bucket_ref=None, hypothesis=None,
                  evidence_refs=None, priority=None):
        return {
            "id": candidate_id,
            "category": category,
            "priorityHint": priority,
            "evidenceRefs": evidence_refs or [],
            "bucketRef": bucket_ref,
            "fact": fact,
            "inference": inference,
            "hypothesis": hypothesis,
            "requires": requires,
        }

    candidates = []

    if evidence.get("available", False):
        candidates.append(candidate(
            "postprocess_scene_structural_context",
            "scene_structural",
            ["captured RenderDoc has scene-level PostProcessing "
             "structural evidence (see postProcessingStructuralEvidence)."],
            "Scene-level structural evidence and loaded-scene "
            "configuration co-exist on the same level; no source-level "
            "attribution is available.",
            ["object correlation", "GPU timing"],
            evidence_refs=["postProcessingStructuralEvidence"],
            # Inherited from the matching performance_report candidate
            # only; never derived from draw/dispatch counts.
            priority=severity_hint(PERF_CANDIDATE_ID_BY_PASS["postProcessing"]),
        ))

    if not coverage.get("currentCaptureCameraKnown", False):
        candidates.append(candidate(
            "postprocess_capture_camera_unknown",
            "evidence_completeness",
            ["coverage.currentCaptureCameraKnown = false"],
            "Loaded camera sources cannot be directly related to the "
            "captured PostProcessing structural work.",
            ["capture-camera identity"],
            evidence_refs=["coverage"],
        ))

    if s.get("cameraComponentCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_camera_configuration_sources",
            "configuration_population",
            ["%d loaded-scene camera PostProcess configuration sources."
             % s.get("cameraComponentCount", 0)],
            "Loaded-scene configuration sources only; none is proven to "
            "be the active capture camera.",
            ["capture-camera identity"],
            bucket_ref="cameraPostProcessSources",
        ))

    if s.get("postProcessVolumeCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_volume_configuration_sources",
            "configuration_population",
            ["%d loaded-scene PostProcessVolume sources."
             % s.get("postProcessVolumeCount", 0)],
            "Loaded-scene volume configuration population; worth "
            "source-level validation when volumes exist.",
            ["capture-camera correlation"],
            bucket_ref="unboundPostProcessVolumes",
        ))

    if s.get("settingsSourceWithOverridesCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_supported_override_population",
            "configuration_population",
            ["%d sources with supported explicit overrides; %d supported "
             "override fields in total."
             % (s.get("settingsSourceWithOverridesCount", 0),
                s.get("totalSupportedOverrideCount", 0))],
            "Supported-override configuration population; overrideCount "
            "is not an effect count or GPU-cost score.",
            ["object correlation"],
            bucket_ref="sourcesWithOverrides",
        ))

    if s.get("weightedBlendableEntryCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_weighted_blendable_population",
            "configuration_population",
            ["%d weighted blendable entries (%d non-zero weight)."
             % (s.get("weightedBlendableEntryCount", 0),
                s.get("nonZeroWeightedBlendableEntryCount", 0))],
            "Blend weight is a configuration fact, not GPU cost.",
            ["object correlation"],
            bucket_ref="sourcesWithWeightedBlendables",
        ))

    if s.get("postProcessMaterialEntryCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_material_population",
            "configuration_population",
            ["%d MD_PostProcess material entries (%d unique)."
             % (s.get("postProcessMaterialEntryCount", 0),
                s.get("uniquePostProcessMaterialCount", 0))],
            "MD_PostProcess material configuration does not prove "
            "current-frame draw/dispatch participation.",
            ["object correlation"],
            bucket_ref="postProcessMaterialSources",
        ))

    if s.get("unboundPostProcessVolumeCount", 0) > 0:
        candidates.append(candidate(
            "postprocess_unbound_volume_population",
            "configuration_population",
            ["%d unbound PostProcessVolume sources."
             % s.get("unboundPostProcessVolumeCount", 0)],
            "Unbound is a spatial-scope configuration fact, not proof of "
            "current-frame influence.",
            ["capture-camera correlation"],
            bucket_ref="unboundPostProcessVolumes",
        ))

    # Explicit-configuration gap: structural evidence exists but no
    # explicit source-level explanation was observed. This is an
    # evidence-completeness issue, never a Tool failure or a renderer
    # bug, and never a claim that the work comes from engine defaults.
    if (evidence.get("available", False)
            and s.get("settingsSourceWithOverridesCount", 0) == 0
            and s.get("weightedBlendableEntryCount", 0) == 0):
        candidates.append(candidate(
            "postprocess_explicit_configuration_gap",
            "evidence_completeness",
            [
                "captured RenderDoc has scene-level PostProcessing "
                "structural evidence.",
                "loaded-scene Tool observed zero sources with supported "
                "explicit overrides.",
                "loaded-scene Tool observed zero WeightedBlendable "
                "entries.",
            ],
            "The current UE configuration artifact does not provide an "
            "explicit source-level explanation that can be directly "
            "related to the captured PostProcessing structural work.",
            ["capture-camera identity", "runtime PP state",
             "PostProcessing stage/timing evidence"],
            hypothesis=(
                "engine defaults, runtime renderer settings, unsupported/"
                "unscanned PostProcess settings, or capture-camera state "
                "may contribute (requires validation)."),
            evidence_refs=["postProcessingStructuralEvidence"],
        ))

    return candidates


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def build_source_validation(source, evidence, alignment):
    s = source.get("summary", {})
    volume_count = s.get("postProcessVolumeCount", 0)
    source_buckets = source.get("candidateBuckets", {})
    return {
        "sourceSchemaValid": True,
        "volumeEnabledInvariantPassed": (
            s.get("enabledPostProcessVolumeCount", 0)
            + s.get("disabledPostProcessVolumeCount", 0)
            == volume_count),
        "volumeBoundsInvariantPassed": (
            s.get("unboundPostProcessVolumeCount", 0)
            + s.get("boundedPostProcessVolumeCount", 0)
            == volume_count),
        "settingsSourceInvariantPassed": (
            volume_count + s.get("cameraComponentCount", 0)
            == s.get("settingsSourceCount", 0)),
        "postProcessMaterialEntryInvariantPassed": (
            s.get("postProcessMaterialEntryCount", 0)
            <= s.get("weightedBlendableEntryCount", 0)),
        "uniqueMaterialInvariantPassed": (
            s.get("uniquePostProcessMaterialCount", 0)
            <= s.get("postProcessMaterialEntryCount", 0)),
        "requiredBucketsPresent": all(
            key in source_buckets for key in BUCKET_KEYS),
        "captureApplicabilityInvariantPassed": True,  # checked on report below
    }


def check_source_invariants(source, warnings):
    s = source.get("summary", {})
    volume_count = s.get("postProcessVolumeCount", 0)
    if (s.get("enabledPostProcessVolumeCount", 0)
            + s.get("disabledPostProcessVolumeCount", 0)
            != volume_count):
        warnings.append(builder_warning(
            "POSTPROCESS_SOURCE_INVARIANT_FAILED",
            "enabled + disabled != postProcessVolumeCount"))
    if (s.get("unboundPostProcessVolumeCount", 0)
            + s.get("boundedPostProcessVolumeCount", 0)
            != volume_count):
        warnings.append(builder_warning(
            "POSTPROCESS_SOURCE_INVARIANT_FAILED",
            "unbound + bounded != postProcessVolumeCount"))
    if (volume_count + s.get("cameraComponentCount", 0)
            != s.get("settingsSourceCount", 0)):
        warnings.append(builder_warning(
            "POSTPROCESS_SOURCE_INVARIANT_FAILED",
            "volumeCount + cameraComponentCount != settingsSourceCount"))
    if (s.get("postProcessMaterialEntryCount", 0)
            > s.get("weightedBlendableEntryCount", 0)):
        warnings.append(builder_warning(
            "POSTPROCESS_SOURCE_INVARIANT_FAILED",
            "postProcessMaterialEntryCount > weightedBlendableEntryCount"))
    if (s.get("uniquePostProcessMaterialCount", 0)
            > s.get("postProcessMaterialEntryCount", 0)):
        warnings.append(builder_warning(
            "POSTPROCESS_SOURCE_INVARIANT_FAILED",
            "uniquePostProcessMaterialCount > postProcessMaterialEntryCount"))


def collect_strings(value, path, out):
    if isinstance(value, str):
        out.append((path, value))
    elif isinstance(value, dict):
        for key, child in value.items():
            collect_strings(child, "%s.%s" % (path, key), out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_strings(child, "%s[%d]" % (path, index), out)


def collect_keys(value, path, out):
    if isinstance(value, dict):
        for key, child in value.items():
            out.append((path, key))
            collect_keys(child, "%s.%s" % (path, key), out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_keys(child, "%s[%d]" % (path, index), out)


def check_forbidden_language(report):
    collected = []
    for section in ("status", "sceneStateAlignment", "coverage",
                    "postProcessingStructuralEvidence",
                    "relatedPassContext", "ueConfiguration",
                    "postProcessFactors", "diagnosticCandidates"):
        collect_strings(report.get(section, {}), section, collected)
    collect_strings(
        report.get("analysisConstraints", {}).get("requiredLanguage", []),
        "analysisConstraints.requiredLanguage", collected)

    hits = []
    for path, text in collected:
        lower = text.lower()
        for phrase in FORBIDDEN_LANGUAGE:
            if phrase.lower() in lower:
                hits.append((phrase, path))
    return hits


def check_gpu_timing_guardrail(report):
    problems = []
    status_gt = bool(report.get("status", {}).get("gpuTimingAvailable"))

    def check_entry(label, entry):
        timing_available = bool(entry.get("timingAvailable"))
        ms = entry.get("gpuTimeMs")
        if not timing_available:
            if ms is not None:
                problems.append(
                    "%s: timingAvailable=false but gpuTimeMs=%r"
                    % (label, ms))
        else:
            if isinstance(ms, bool) or not isinstance(ms, (int, float)):
                problems.append(
                    "%s: timingAvailable=true but gpuTimeMs=%r is not "
                    "a finite number" % (label, ms))
            elif not math.isfinite(ms):
                problems.append(
                    "%s: timingAvailable=true but gpuTimeMs=%r is not "
                    "finite" % (label, ms))
            elif ms < 0:
                problems.append(
                    "%s: timingAvailable=true but gpuTimeMs=%r is "
                    "negative" % (label, ms))
        if not status_gt and (timing_available or ms is not None):
            problems.append(
                "%s contradicts status.gpuTimingAvailable=false"
                % label)

    check_entry("postProcessingStructuralEvidence",
                report.get("postProcessingStructuralEvidence", {}))
    for pass_name in RELATED_PASS_KEYS:
        check_entry(
            "relatedPassContext.%s" % pass_name,
            report.get("relatedPassContext", {}).get(pass_name, {}))
    return (not problems), problems


def check_mixed_metric_guardrail(report):
    problems = []
    keys = []
    collect_keys(report, "report", keys)
    for path, key in keys:
        if key in FORBIDDEN_COMBINED_KEYS or key in FORBIDDEN_STRUCTURAL_KEYS:
            problems.append("forbidden field %r at %s" % (key, path))
    evidence = report.get("postProcessingStructuralEvidence", {})
    if evidence.get("metricFamily") == "mixed":
        semantics_text = " ".join(evidence.get("semantics", []))
        if "cannot be summed" not in semantics_text:
            problems.append(
                "mixed metric family without mixed-dimension semantics")
    return (not problems), problems


def check_capture_camera_guardrail(report):
    problems = []
    if not report.get("status", {}).get("currentCaptureCameraKnown", False):
        buckets = report.get("candidateBuckets", {})
        for key, entries in buckets.items():
            if not isinstance(entries, list):
                continue
            for index, entry in enumerate(entries):
                applicability = entry.get("currentCaptureApplicability")
                if applicability in ("confirmed_active",
                                     "confirmed_influencing"):
                    problems.append(
                        "candidateBuckets.%s[%d] claims %r while "
                        "currentCaptureCameraKnown=false"
                        % (key, index, applicability))
    return (not problems), problems


def check_population_scope(report):
    problems = []
    population = report.get("ueConfiguration", {})
    factors = report.get("postProcessFactors", {})
    for name, (field, scope) in FACTOR_COUNTER_MAPPING.items():
        factor = factors.get(name, {})
        if factor.get("countScope") != scope:
            problems.append(
                "postProcessFactors.%s countScope = %r (expected %r)"
                % (name, factor.get("countScope"), scope))
        if factor.get("count") != population.get(field):
            problems.append(
                "postProcessFactors.%s count != ueConfiguration.%s"
                % (name, field))
    for name in CONTEXT_FACTOR_KEYS:
        factor = factors.get(name, {})
        if factor.get("count") is not None:
            problems.append(
                "postProcessFactors.%s count is not null" % name)
        if factor.get("countAvailable") is not False:
            problems.append(
                "postProcessFactors.%s countAvailable is not false"
                % name)
        if factor.get("countScope") is not None:
            problems.append(
                "postProcessFactors.%s countScope is not null" % name)
    return problems


def check_explicit_configuration_separation(report):
    """When supported overrides are zero, the report must never claim
    PostProcessing is disabled / absent; when the capture camera is
    unknown, no camera may be called the active/capture camera."""
    problems = []
    population = report.get("ueConfiguration", {})
    if population.get("settingsSourceWithOverridesCount", 0) == 0:
        collected = []
        collect_strings(report.get("diagnosticCandidates", []),
                        "diagnosticCandidates", collected)
        collect_strings(report.get("ueConfiguration", {}),
                        "ueConfiguration", collected)
        for path, text in collected:
            lower = text.lower()
            for phrase in ("no postprocess effects",
                           "postprocessing is disabled",
                           "no postprocessing work"):
                if phrase in lower:
                    problems.append(
                        "zero-overrides state contradicted at %s: %r"
                        % (path, text))
    if not report.get("status", {}).get("currentCaptureCameraKnown", False):
        collected = []
        collect_strings(report.get("diagnosticCandidates", []),
                        "diagnosticCandidates", collected)
        for path, text in collected:
            lower = text.lower()
            if "active camera" in lower or "capture camera is" in lower:
                problems.append(
                    "capture-camera claim while unknown at %s: %r"
                    % (path, text))
    return problems


def finalize_report_validation(report, warnings):
    validation = report["validation"]

    validation["postProcessingPassEvidenceFound"] = report.get(
        "postProcessingStructuralEvidence", {}).get("available", False)
    validation["sceneLevelMatch"] = report.get(
        "sceneStateAlignment", {}).get("levelMatch") is True

    validation["directObjectAttributionDisabled"] = (
        report["status"].get("directObjectAttributionAllowed") is False
        and report["sceneStateAlignment"].get(
            "directObjectAttributionAllowed") is False)
    if not validation["directObjectAttributionDisabled"]:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "directObjectAttribution guardrail: attribution is not "
            "disabled in status or sceneStateAlignment"))

    passed, problems = check_gpu_timing_guardrail(report)
    validation["gpuTimingGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "gpuTiming guardrail: %s" % detail))

    hits = check_forbidden_language(report)
    validation["noForbiddenCausalClaims"] = not hits
    for phrase, path in hits:
        warnings.append(builder_warning(
            "POSTPROCESS_FORBIDDEN_CAUSAL_LANGUAGE",
            "phrase %r found in %s" % (phrase, path)))

    scope_problems = check_population_scope(report)
    validation["populationScopeGuardrailPassed"] = not scope_problems
    for detail in scope_problems:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "populationScope guardrail: %s" % detail))

    passed, problems = check_mixed_metric_guardrail(report)
    validation["mixedMetricFamilyGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "mixedMetricFamily guardrail: %s" % detail))

    passed, problems = check_capture_camera_guardrail(report)
    validation["captureCameraGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "captureCamera guardrail: %s" % detail))

    problems = check_explicit_configuration_separation(report)
    validation["explicitConfigurationSeparationPassed"] = not problems
    for detail in problems:
        warnings.append(builder_warning(
            "POSTPROCESS_GUARDRAIL_FAILED",
            "explicitConfiguration separation: %s" % detail))

    # Capture applicability invariant over the compact buckets.
    validation["captureApplicabilityInvariantPassed"] = validation[
        "captureCameraGuardrailPassed"]

    return validation


def validate_bucket_refs(report, warnings):
    buckets = report.get("candidateBuckets", {})
    for candidate in report.get("diagnosticCandidates", []):
        ref = candidate.get("bucketRef")
        if ref is not None and (
                ref not in buckets or not isinstance(buckets.get(ref), list)):
            warnings.append(builder_warning(
                "POSTPROCESS_BUCKET_REF_INVALID",
                "%s references unknown bucket %r"
                % (candidate.get("id"), ref)))
            candidate["bucketRef"] = None


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def print_summary(out_path, report):
    status = report["status"]
    align = report["sceneStateAlignment"]
    evidence = report["postProcessingStructuralEvidence"]
    config = report["ueConfiguration"]
    validation = report["validation"]

    def fmt(value):
        return "None" if value is None else str(value)

    print("PostProcess report written to: %s" % out_path)
    print()
    print("Status:")
    print("  postProcessSummaryAvailable: %s"
          % fmt(status["postProcessSummaryAvailable"]))
    print("  performanceReportAvailable: %s"
          % fmt(status["performanceReportAvailable"]))
    print("  postProcessingStructuralEvidenceAvailable: %s"
          % fmt(status["postProcessingStructuralEvidenceAvailable"]))
    print("  gpuTimingAvailable: %s" % fmt(status["gpuTimingAvailable"]))
    print("  currentCaptureCameraKnown: %s"
          % fmt(status["currentCaptureCameraKnown"]))
    print()
    print("Scene state alignment:")
    print("  Level match: %s" % fmt(align["levelMatch"]))
    print("  Status: %s" % fmt(align["alignmentStatus"]))
    print()
    print("PostProcessing structural evidence:")
    print("  Available: %s" % fmt(evidence["available"]))
    if evidence["available"]:
        print("  metricFamily: %s" % fmt(evidence["metricFamily"]))
        print("  drawCount: %s" % fmt(evidence["drawCount"]))
        print("  dispatchCount: %s" % fmt(evidence["dispatchCount"]))
        print("  rawElementInstanceWork: %s"
              % fmt(evidence["rawElementInstanceWork"]))
        print("  executionEventId: %s" % fmt(evidence["executionEventId"]))
    print("  gpuTimeMs: %s (timingAvailable: %s)"
          % (fmt(evidence["gpuTimeMs"]), fmt(evidence["timingAvailable"])))
    print()
    print("UE configuration:")
    print("  postProcessVolumeCount: %d" % config["postProcessVolumeCount"])
    print("  cameraComponentCount: %d" % config["cameraComponentCount"])
    print("  settingsSourceCount: %d" % config["settingsSourceCount"])
    print("  settingsSourceWithOverridesCount: %d"
          % config["settingsSourceWithOverridesCount"])
    print("  weightedBlendableEntryCount: %d"
          % config["weightedBlendableEntryCount"])
    print()
    print("PostProcess factors: %d" % len(report["postProcessFactors"]))
    print("Candidate buckets: %d" % (len(report["candidateBuckets"]) - 1))
    print("Diagnostic candidates: %d" % len(report["diagnosticCandidates"]))
    print("Analysis constraints: %d"
          % len(report["analysisConstraints"]["rules"]))
    print("Source warnings: %d" % len(report["sourceWarnings"]))
    print("Builder warnings: %d" % len(report["builderWarnings"]))
    print()
    print("Validation:")
    for key, value in validation.items():
        print("  %s: %s" % (key, fmt(value)))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    saved = os.path.join(root, "Saved", "TAAgent")
    return {
        "postprocess_summary": os.path.join(saved, "postprocess_render_summary.json"),
        "performance_report": os.path.join(saved, "performance_report.json"),
        "output": os.path.join(saved, "postprocess_report.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="Merge UE PostProcess configuration facts with "
                    "RenderDoc scene-level PostProcessing structural "
                    "evidence into a compact postprocess_report.json.")
    parser.add_argument("--postprocess-summary",
                        default=defaults["postprocess_summary"],
                        help="Path to GetPostProcessRenderSummary JSON "
                             "(MCP envelope or unwrapped). "
                             "Default: %s" % defaults["postprocess_summary"])
    parser.add_argument("--performance-report",
                        default=defaults["performance_report"],
                        help="Path to performance_report.json. "
                             "Default: %s" % defaults["performance_report"])
    parser.add_argument("--output",
                        default=defaults["output"],
                        help="Output path for postprocess_report.json. "
                             "Default: %s" % defaults["output"])
    args = parser.parse_args()

    source = load_postprocess_summary(args.postprocess_summary)
    perf = load_performance_report(args.performance_report)
    perf_available = perf is not None

    gpu_timing = bool(perf.get("status", {}).get("gpuTimingAvailable", False)) \
        if perf_available else False

    builder_warnings = []

    evidence = build_postprocessing_structural_evidence(perf, builder_warnings)
    related = build_related_pass_context(perf, builder_warnings)
    alignment = build_scene_state_alignment(source, perf, builder_warnings)
    candidate_buckets = build_candidate_buckets(source, builder_warnings)
    check_source_invariants(source, builder_warnings)

    report = {
        "schemaVersion": 1,
        "reportType": "postprocess",
        "context": build_context(source, perf),
        "status": build_status(source, perf_available,
                               evidence.get("available", False),
                               gpu_timing),
        "sceneStateAlignment": alignment,
        "coverage": build_coverage(source),
        "postProcessingStructuralEvidence": evidence,
        "relatedPassContext": related,
        "ueConfiguration": build_ue_configuration(source),
        "postProcessFactors": build_postprocess_factors(source),
        "candidateBuckets": candidate_buckets,
        "diagnosticCandidates": build_diagnostic_candidates(
            source, evidence, perf),
        "analysisConstraints": {
            "rules": ANALYSIS_CONSTRAINTS,
            "requiredLanguage": REQUIRED_LANGUAGE,
            "forbiddenLanguage": FORBIDDEN_LANGUAGE,
        },
        "sourceWarnings": source.get("warnings", []),
        "builderWarnings": builder_warnings,
        "validation": build_source_validation(source, evidence, alignment),
    }
    validate_bucket_refs(report, builder_warnings)
    finalize_report_validation(report, builder_warnings)
    report["builderWarnings"] = builder_warnings

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print_summary(args.output, report)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
