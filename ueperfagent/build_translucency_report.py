#!/usr/bin/env python3
r"""build_translucency_report.py - Deterministic Translucency Report Builder.

Merges UE loaded-scene Translucency configuration facts
(GetTranslucencyRenderSummary output, schemaVersion 2) with the RenderDoc
scene-level Translucency structural evidence already present in
performance_report.json into a compact, machine-readable
translucency_report.json for the DiagnoseTranslucency Skill.

This builder is deterministic and only:
  - normalizes inputs
  - compresses UE Translucency configuration facts
  - merges RenderDoc scene-level Translucency structural context
  - annotates scene-state alignment and material coverage
  - organizes candidate populations
  - runs data-quality checks
  - emits analysis constraints

It does NOT:
  - call Unreal MCP or RenderDoc MCP
  - rescan UE or re-traverse RenderDoc
  - read performance_snapshot.json
  - invent object -> draw attribution
  - claim GPU bottlenecks, GPU ms, or optimization percentages
  - hardcode any actor / mesh / material name

Usage:
  python Tools\TAAgent\build_translucency_report.py
  python Tools\TAAgent\build_translucency_report.py ^
      --translucency-summary Saved\TAAgent\translucency_render_summary.json ^
      --performance-report Saved\TAAgent\performance_report.json ^
      --output Saved\TAAgent\translucency_report.json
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

# The 16 deterministic candidate buckets emitted by the UE tool
# (schema v2). The four structural TopN buckets are GLOBAL
# scanned-population orderings, not Translucency-specific TopN.
BUCKET_KEYS = [
    "configuredTranslucencyCandidates",
    "translucentOnlyComponents",
    "mixedOpaqueOrMaskedAndTranslucentComponents",
    "twoSidedTranslucentComponents",
    "wpoTranslucentComponents",
    "shadowCastingTranslucentComponents",
    "nonZeroTranslucencySortPriorityComponents",
    "disableDepthTestTranslucentComponents",
    "additiveComponents",
    "modulateComponents",
    "alphaCompositeComponents",
    "alphaHoldoutComponents",
    "topByInstanceCount",
    "topByLOD0TriangleCount",
    "topByBoundsSize",
    "topByMaterialSlotCount",
]

GLOBAL_STRUCTURAL_CONTEXT_BUCKETS = [
    "topByInstanceCount",
    "topByLOD0TriangleCount",
    "topByBoundsSize",
    "topByMaterialSlotCount",
]

# Compact per-bucket-entry fields only. No meshPath, no full material
# arrays, no full LOD data, no relevance basis.
COMPACT_BUCKET_ENTRY_FIELDS = [
    "actorLabel",
    "componentName",
    "componentCategory",
    "meshName",
    "visible",
    "registered",
    "castShadow",
    "translucencySortPriority",
    "instanceRankingValue",
    "instanceRankingSource",
    "boundsMaxMeters",
    "naniteConfigured",
    "lod0TriangleCount",
    "materialSlotCount",
    "materialFeatures",
    "configuredTranslucencyCandidate",
]

COMPACT_MATERIAL_FEATURE_FIELDS = [
    "surfaceTranslucentMaterialCount",
    "surfaceOpaqueOrMaskedMaterialCount",
    "anySurfaceTranslucent",
    "anyOpaqueOrMaskedSurface",
    "anyTwoSidedTranslucent",
    "anyWPOTranslucent",
    "anySingleLayerWater",
    "anyDisableDepthTestTranslucent",
    "translucentBlendModes",
    "translucencyPasses",
    "anyAdditive",
    "anyModulate",
    "anyAlphaComposite",
    "anyAlphaHoldout",
]

# Spec allows up to 7 entries per bucket ("每桶最多 7"). 6 keeps the
# compact report under the ~120 KB output target while staying a solid
# representative sample.
MAX_BUCKET_ENTRIES = 6

# performance_report pass names retained as scene-level structural
# context. translucency is the canonical evidence; singleLayerWater and
# postProcessing are related scene-level context only.
TRANSLUCENCY_PASS_NAME = "translucency"
RELATED_PASS_KEYS = ["singleLayerWater", "postProcessing"]

PERF_CANDIDATE_ID_BY_PASS = {
    "translucency": "mixed_workload_translucency",
}

SCENE_STATE_ALIGNMENT_REASON = (
    "The UE Translucency summary is a loaded-scene snapshot and no shared "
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
    "Translucency pass evidence is scene-level RenderDoc structural "
    "evidence.",
    "It is not object-level UE attribution.",
    "drawCount != object count",
    "dispatchCount != object count",
    "structural evidence != GPU bottleneck",
]

GLOBAL_TOPN_SEMANTICS = (
    "The topBy* buckets are global scanned-population structural "
    "orderings (all scanned primitive components), not "
    "Translucency-specific TopN."
)

POPULATION_SEMANTICS = {
    "primitiveScanScope": "loaded-scene UPrimitiveComponent population",
    "materialBearing": "population with directly enumerated material facts",
    "surfaceTranslucent": (
        "population of components with at least one MD_Surface + "
        "IsTranslucentBlendMode material slot"),
    "configuredCandidate": (
        "registered + visible + directly verified Surface translucent "
        "material"),
    "currentFrameParticipation": "unknown",
}

DISABLE_DEPTH_TEST_SEMANTICS = (
    "Surface Translucent material configuration population. Worth further "
    "pixel-coverage / depth interaction validation; does not by itself "
    "prove overdraw or cost."
)

SORT_PRIORITY_SEMANTICS = (
    "Ordering configuration only. TranslucencySortPriority magnitude is "
    "not a GPU-cost or performance priority."
)

TWO_SIDED_SEMANTICS = (
    "Translucent material slots with Two-Sided configuration. Does not "
    "prove doubled cost or confirmed overdraw."
)

WPO_SEMANTICS = (
    "Translucent material slots themselves using WPO. Does not prove "
    "Velocity or Translucency cost."
)

MIXED_SURFACE_SEMANTICS = (
    "One loaded component holds both Surface Opaque/Masked and Surface "
    "Translucent material facts. Does not prove a current-frame BasePass "
    "+ Translucency draw."
)

SLOT_POPULATION_SEMANTICS = (
    "Slot-level count: MD_Surface + IsTranslucentBlendMode material slots "
    "across the loaded-scene primitive scan."
)

COMPONENT_SCOPE = "loaded_scene_UPrimitiveComponent"
SLOT_SCOPE = "surface_translucent_material_slots"

# Component-population factors: each countScope must be exactly
# COMPONENT_SCOPE, and each count must map one-to-one to the matching
# uePopulation field.
COMPONENT_POPULATION_FACTOR_KEYS = {
    "configuredCandidatePopulation": "configuredTranslucencyCandidateCount",
    "surfaceTranslucentPopulation": "surfaceTranslucentComponentCount",
    "translucentOnlyPopulation": "translucentOnlyComponentCount",
    "mixedSurfacePopulation": "mixedOpaqueOrMaskedAndTranslucentComponentCount",
    "twoSidedTranslucentPopulation": "twoSidedTranslucentComponentCount",
    "wpoTranslucentPopulation": "wpoTranslucentComponentCount",
    "shadowCastingTranslucentPopulation": "shadowCastingTranslucentComponentCount",
    "nonZeroSortPriorityPopulation": "nonZeroTranslucencySortPriorityComponentCount",
    "disableDepthTestPopulation": "disableDepthTestTranslucentComponentCount",
    "singleLayerWaterPopulation": "singleLayerWaterComponentCount",
}

SLOT_POPULATION_FACTOR_KEY = "surfaceTranslucentMaterialSlotPopulation"
SLOT_POPULATION_FIELD = "surfaceTranslucentMaterialSlotCount"

# Context factors: no fabricated population scope / count.
CONTEXT_FACTOR_KEYS = (
    "materialCoverage",
    "blendModeContext",
    "translucencyPassContext",
)

COVERAGE_FACTOR_SEMANTICS = (
    "Material coverage describes evidence completeness, not performance. "
    "Partial coverage means the configured translucency population may be "
    "incomplete for unsupported/unverified renderer material paths."
)

BLEND_MODE_CONTEXT_SEMANTICS = (
    "Two separate blend-mode breakdowns exist: the raw breakdown across "
    "all resolved material domains and the Surface Translucent breakdown. "
    "Raw counts must never be presented as a Surface Translucency "
    "population."
)

PASS_CONTEXT_SEMANTICS = (
    "translucencyPassBreakdown counts Surface Translucent material slots "
    "only. Component counts across passes can overlap and must not be "
    "summed."
)

ANALYSIS_CONSTRAINTS = [
    "loaded-scene != current-frame visible",
    "configured candidate != current-frame Translucency participant",
    "material-bearing != rendered",
    "coverage partial means population may be incomplete for unsupported/unverified renderer material paths",
    "no direct UE component -> RenderDoc draw mapping",
    "same-level != same scene state",
    "drawCount != object count",
    "dispatchCount != object count",
    "drawCount and dispatchCount cannot be summed",
    "mixed metric family has no unified score",
    "rawElementInstanceWork != GPU time",
    "rawElementInstanceWork does not include/represent compute dispatch cost unless source explicitly says so",
    "sumNumIndicesRaw != triangles",
    "Surface Translucent component != configured candidate",
    "blend-mode component counts may overlap",
    "TranslucencyPass component counts may overlap",
    "bucket length != population count",
    "global TopN != Translucency-specific TopN",
    "sort priority != GPU cost priority",
    "disable depth test != confirmed overdraw",
    "Two-Sided != doubled cost",
    "WPO != confirmed Velocity cost",
    "LOD0 != current-frame LOD",
    "LOD0 triangles != submitted/rasterized/shaded triangles",
    "large bounds != bad culling",
    "NaniteConfigured != ordinary Translucency participation",
    "SingleLayerWater separate from ordinary Translucency",
    "no GPU timing => no confirmed GPU bottleneck",
]

REQUIRED_LANGUAGE = [
    "loaded-scene configuration candidate",
    "scene-level structural evidence",
    "representative investigation sample",
    "requires current-frame validation",
    "requires timing validation",
    "coverage partial",
    "Surface Translucent material slot",
    "mixed metric family",
]

FORBIDDEN_LANGUAGE = [
    "Translucency is the bottleneck",
    "Translucency bottleneck",
    "caused overdraw",
    "causes overdraw",
    "expensive glass",
    "refraction is expensive",
    "Two-Sided doubles cost",
    "WPO caused Velocity",
    "this actor caused Translucency",
    "this component submitted",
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


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_json_file(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_translucency_summary(path):
    """Load the UE Translucency summary. Accepts both the raw MCP
    envelope and an unwrapped object. Fatal on missing/invalid input and
    fatal when schemaVersion != 2 (schemaVersion 1 is not accepted)."""
    if not os.path.isfile(path):
        print("ERROR [TRANSLUCENCY_SUMMARY_INPUT_MISSING]: translucency summary file not found: %s" % path)
        sys.exit(1)
    try:
        data = load_json_file(path)
    except Exception as exc:  # noqa: BLE001 - report a clean fatal error
        print("ERROR [TRANSLUCENCY_SUMMARY_INPUT_MISSING]: cannot parse %s: %s" % (path, exc))
        sys.exit(1)
    if isinstance(data, dict) and isinstance(data.get("returnValue"), dict):
        data = data["returnValue"]
    if not isinstance(data, dict):
        print("ERROR [TRANSLUCENCY_SUMMARY_INPUT_MISSING]: root of %s is not a JSON object" % path)
        sys.exit(1)
    if data.get("schemaVersion") != 2:
        print("ERROR [TRANSLUCENCY_SUMMARY_SCHEMA_MISMATCH]: expected schemaVersion 2, "
              "got %r in %s" % (data.get("schemaVersion"), path))
        sys.exit(1)
    if not data.get("bSuccess", False):
        print("ERROR [TRANSLUCENCY_SUMMARY_NOT_SUCCESSFUL]: bSuccess is false in %s" % path)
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
    """Compact one source bucket entry down to the diagnostic whitelist.
    boundsMaxMeters = max(boundsSizeMeters.xyz); materialFeatures keeps
    only the whitelisted fields. Deterministic compaction, not a cost
    score."""
    compact = {
        key: entry[key] for key in COMPACT_BUCKET_ENTRY_FIELDS
        if key in entry
    }
    bounds = entry.get("boundsSizeMeters")
    if isinstance(bounds, dict):
        compact["boundsMaxMeters"] = max(
            float(bounds.get("x", 0.0)),
            float(bounds.get("y", 0.0)),
            float(bounds.get("z", 0.0)),
        )
    features = entry.get("materialFeatures")
    if isinstance(features, dict):
        compact["materialFeatures"] = {
            key: features[key] for key in COMPACT_MATERIAL_FEATURE_FIELDS
            if key in features
        }
    return compact


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_status(source, perf_available, evidence_available, gpu_timing):
    coverage = source.get("coverage", {})
    return {
        "translucencySummaryAvailable": True,
        "performanceReportAvailable": perf_available,
        "translucencyStructuralEvidenceAvailable": evidence_available,
        # Inherited verbatim from performance_report.status.gpuTimingAvailable;
        # never self-judged.
        "gpuTimingAvailable": gpu_timing,
        "sceneStateAlignmentVerified": False,
        "directObjectAttributionAllowed": False,
        "materialCoverageStatus": coverage.get("materialCoverageStatus"),
        "niagaraMaterialCoverageStatus": coverage.get("niagaraMaterialCoverageStatus"),
    }


def build_context(source, perf):
    context = {}
    for key in ("levelPackage", "worldName", "naniteEnabled",
                "virtualShadowMapsEnabled", "featureLevel", "shaderPlatform"):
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
            "TRANSLUCENCY_LEVEL_MISMATCH",
            "translucency summary levelPackage %r != performance report levelPackage %r"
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
        "primitiveScanScope": coverage.get("primitiveScanScope"),
        "materialCoverageStatus": coverage.get("materialCoverageStatus"),
        "niagaraMaterialCoverageStatus": coverage.get("niagaraMaterialCoverageStatus"),
        "notes": list(coverage.get("notes", [])),
    }


def build_translucency_structural_evidence(perf, warnings):
    """Copy the canonical Translucency structural finding from
    performance_report only. The current historical capture uses the
    mixed metric family; the family is always read from the artifact,
    never guessed."""
    evidence = {
        "available": False,
        "canonicalName": "translucency",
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
            "TRANSLUCENCY_PERFORMANCE_REPORT_MISSING",
            "performance report unavailable; Translucency structural evidence omitted"))
        return evidence
    entry = None
    for family in ("draw", "compute", "mixed"):
        for candidate in perf.get("structuralFindings", {}).get(family, []):
            if candidate.get("pass") == TRANSLUCENCY_PASS_NAME:
                entry = candidate
                break
        if entry is not None:
            break
    if entry is None:
        warnings.append(builder_warning(
            "TRANSLUCENCY_PASS_EVIDENCE_MISSING",
            "no translucency structural finding in performance report"))
        return evidence
    evidence["available"] = True
    evidence["metricFamily"] = entry.get("metricFamily")
    evidence["drawCount"] = entry.get("drawCount")
    evidence["dispatchCount"] = entry.get("dispatchCount")
    evidence["meshDispatchCount"] = entry.get("meshDispatchCount")
    evidence["sumNumIndicesRaw"] = entry.get("sumNumIndicesRaw")
    evidence["rawElementInstanceWork"] = entry.get("rawElementInstanceWork")
    evidence["executionEventId"] = entry.get("executionEventId")
    # Source-driven timing only: never fabricated by this builder.
    evidence["timingAvailable"] = entry.get("timingAvailable", False)
    evidence["gpuTimeMs"] = entry.get("gpuTimeMs")
    # Mixed family: append the mixed-dimension semantics so no unified
    # score can be derived from the two metric families. GPU timing, if
    # ever present, remains an independent measurement and never a
    # draw+dispatch combined score.
    if entry.get("metricFamily") == "mixed":
        evidence["semantics"] = BASE_PASS_SEMANTICS + MIXED_FAMILY_SEMANTICS
    return evidence


def build_related_pass_context(perf, warnings):
    """SingleLayerWater must stay separate from ordinary Translucency;
    postProcessing is scene-level related context only, never a causal
    continuation of Translucency."""
    findings = {}
    if perf is not None:
        for family in ("draw", "compute", "mixed"):
            for entry in perf.get("structuralFindings", {}).get(family, []):
                pass_name = entry.get("pass")
                if pass_name:
                    findings[pass_name] = entry

    context = {
        "semantics": [
            "relatedPassContext passes are scene-level related context, "
            "never a causal continuation of Translucency.",
            "SingleLayerWater scene-level structural evidence must not be "
            "merged into ordinary Translucency structural evidence.",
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
                "TRANSLUCENCY_PASS_EVIDENCE_MISSING", detail))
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
            # Source-driven timing only: never fabricated by this
            # builder.
            "gpuTimeMs": entry.get("gpuTimeMs"),
            "timingAvailable": entry.get("timingAvailable", False),
        }
    return context


def build_ue_population(source):
    s = source.get("summary", {})
    return {
        "scannedPrimitiveComponentCount": s.get("scannedPrimitiveComponentCount", 0),
        "materialBearingPrimitiveCount": s.get("materialBearingPrimitiveCount", 0),
        "configuredTranslucencyCandidateCount": s.get("configuredTranslucencyCandidateCount", 0),
        "categories": {
            "landscapeGrass": s.get("landscapeGrassComponentCount", 0),
            "foliage": s.get("foliageComponentCount", 0),
            "pcgProceduralISM": s.get("pcgProceduralISMComponentCount", 0),
            "hism": s.get("hismComponentCount", 0),
            "ism": s.get("ismComponentCount", 0),
            "skeletalMesh": s.get("skeletalMeshComponentCount", 0),
            "staticMesh": s.get("staticMeshComponentCount", 0),
            "niagara": s.get("niagaraComponentCount", 0),
            "otherPrimitive": s.get("otherPrimitiveComponentCount", 0),
        },
        "surfaceTranslucentComponentCount": s.get("surfaceTranslucentComponentCount", 0),
        "translucentOnlyComponentCount": s.get("translucentOnlyComponentCount", 0),
        "mixedOpaqueOrMaskedAndTranslucentComponentCount": s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0),
        "twoSidedTranslucentComponentCount": s.get("twoSidedTranslucentComponentCount", 0),
        "wpoTranslucentComponentCount": s.get("wpoTranslucentComponentCount", 0),
        "shadowCastingTranslucentComponentCount": s.get("shadowCastingTranslucentComponentCount", 0),
        "singleLayerWaterComponentCount": s.get("singleLayerWaterComponentCount", 0),
        "nonZeroTranslucencySortPriorityComponentCount": s.get("nonZeroTranslucencySortPriorityComponentCount", 0),
        "disableDepthTestTranslucentComponentCount": s.get("disableDepthTestTranslucentComponentCount", 0),
        "surfaceTranslucentMaterialSlotCount": s.get("surfaceTranslucentMaterialSlotCount", 0),
        "uniqueMaterialCount": s.get("uniqueMaterialCount", 0),
        "uniqueMeshCount": s.get("uniqueMeshCount", 0),
        "instances": {
            "logical": s.get("totalLogicalInstances", 0),
            "render": s.get("totalRenderInstances", 0),
            "procedural": s.get("totalProceduralInstances", 0),
            "semantics": (
                "logical, render and procedural instance counts use "
                "different counting semantics and must never be summed."),
        },
        "translucencyCandidateRejectionBreakdown": s.get(
            "translucencyCandidateRejectionBreakdown", {}),
        "blendModeBreakdowns": {
            "raw": s.get("blendModeBreakdown", []),
            "rawScope": s.get("blendModeBreakdownScope"),
            "surfaceTranslucent": s.get("surfaceTranslucentBlendModeBreakdown", []),
            "surfaceTranslucentScope": "MD_Surface + IsTranslucentBlendMode",
        },
        "translucencyPassBreakdown": s.get("translucencyPassBreakdown", []),
        "translucencyPassBreakdownScope": s.get("translucencyPassBreakdownScope"),
        "translucencyPassUnknownMaterialSlotCount": s.get("translucencyPassUnknownMaterialSlotCount", 0),
        "populationSemantics": POPULATION_SEMANTICS,
    }


def build_translucency_factors(source):
    s = source.get("summary", {})
    # Component populations are scoped to the actual Tool scan:
    # loaded-scene UPrimitiveComponents (the old mesh-components scope
    # string must not appear anywhere).
    scope = "loaded_scene_UPrimitiveComponent"
    slot_scope = "surface_translucent_material_slots"

    def counted(count, bucket, semantics):
        return {
            "count": count,
            "countAvailable": True,
            "countScope": scope,
            "bucketRef": bucket,
            "semantics": semantics,
        }

    def sampled(bucket, semantics):
        return {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": bucket,
            "semantics": semantics,
        }

    return {
        "configuredCandidatePopulation": counted(
            s.get("configuredTranslucencyCandidateCount", 0),
            "configuredTranslucencyCandidates",
            "registered + visible + directly verified Surface translucent "
            "material. Loaded-scene configuration candidate, not "
            "current-frame Translucency participant."),
        "surfaceTranslucentPopulation": counted(
            s.get("surfaceTranslucentComponentCount", 0),
            None,
            "Components with at least one MD_Surface + "
            "IsTranslucentBlendMode material slot."),
        "translucentOnlyPopulation": counted(
            s.get("translucentOnlyComponentCount", 0),
            "translucentOnlyComponents",
            "Surface translucent slots and no Surface Opaque/Masked "
            "slots."),
        "mixedSurfacePopulation": counted(
            s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0),
            "mixedOpaqueOrMaskedAndTranslucentComponents",
            MIXED_SURFACE_SEMANTICS),
        "twoSidedTranslucentPopulation": counted(
            s.get("twoSidedTranslucentComponentCount", 0),
            "twoSidedTranslucentComponents",
            TWO_SIDED_SEMANTICS),
        "wpoTranslucentPopulation": counted(
            s.get("wpoTranslucentComponentCount", 0),
            "wpoTranslucentComponents",
            WPO_SEMANTICS),
        "shadowCastingTranslucentPopulation": counted(
            s.get("shadowCastingTranslucentComponentCount", 0),
            "shadowCastingTranslucentComponents",
            "Surface translucent components with castShadow = true."),
        "nonZeroSortPriorityPopulation": counted(
            s.get("nonZeroTranslucencySortPriorityComponentCount", 0),
            "nonZeroTranslucencySortPriorityComponents",
            SORT_PRIORITY_SEMANTICS),
        "disableDepthTestPopulation": counted(
            s.get("disableDepthTestTranslucentComponentCount", 0),
            "disableDepthTestTranslucentComponents",
            DISABLE_DEPTH_TEST_SEMANTICS),
        "singleLayerWaterPopulation": counted(
            s.get("singleLayerWaterComponentCount", 0),
            None,
            "SingleLayerWater shading-model components. Separate from "
            "ordinary Translucency classification."),
        "surfaceTranslucentMaterialSlotPopulation": {
            "count": s.get("surfaceTranslucentMaterialSlotCount", 0),
            "countAvailable": True,
            "countScope": slot_scope,
            "bucketRef": None,
            "semantics": SLOT_POPULATION_SEMANTICS,
        },
        "materialCoverage": {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": None,
            "semantics": COVERAGE_FACTOR_SEMANTICS,
        },
        "blendModeContext": {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": None,
            "semantics": BLEND_MODE_CONTEXT_SEMANTICS,
        },
        "translucencyPassContext": {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": None,
            "semantics": PASS_CONTEXT_SEMANTICS,
        },
    }


def build_candidate_buckets(source, warnings):
    buckets = source.get("candidateBuckets", {})
    compacted = {}
    for key in BUCKET_KEYS:
        if key not in buckets:
            warnings.append(builder_warning(
                "TRANSLUCENCY_REQUIRED_BUCKET_MISSING",
                "source candidateBuckets is missing %r" % key))
            compacted[key] = []
            continue
        compacted[key] = [
            compact_bucket_entry(entry)
            for entry in buckets.get(key, [])[:MAX_BUCKET_ENTRIES]
        ]
    compacted["globalStructuralContextBuckets"] = \
        list(GLOBAL_STRUCTURAL_CONTEXT_BUCKETS)
    compacted["semantics"] = GLOBAL_TOPN_SEMANTICS
    return compacted


def build_diagnostic_candidates(source, evidence, perf):
    s = source.get("summary", {})

    def severity_hint(candidate_id):
        if perf is None:
            return None
        for entry in perf.get("diagnosticCandidates", []):
            if entry.get("id") == candidate_id:
                return entry.get("severityHint")
        return None

    def population(candidate_id, category, fact, inference, requires,
                   bucket_ref=None, hypothesis=None, evidence_refs=None):
        return {
            "id": candidate_id,
            "category": category,
            "priorityHint": None,
            "evidenceRefs": evidence_refs or [],
            "bucketRef": bucket_ref,
            "fact": fact,
            "inference": inference,
            "hypothesis": hypothesis,
            "requires": requires,
        }

    candidates = []

    # Structural context: inherits the matching performance_report
    # Translucency candidate priorityHint; null when no matching
    # candidate exists. Never derived from draw/dispatch counts.
    if evidence.get("available", False):
        candidates.append({
            "id": "translucency_scene_structural_context",
            "category": "scene_structural",
            "priorityHint": severity_hint(
                PERF_CANDIDATE_ID_BY_PASS["translucency"]),
            "evidenceRefs": ["translucencyStructuralEvidence"],
            "bucketRef": None,
            "fact": [
                "captured RenderDoc has scene-level Translucency "
                "structural evidence (see "
                "translucencyStructuralEvidence).",
                "UE loaded-scene has %d configured translucency "
                "candidates." % s.get("configuredTranslucencyCandidateCount", 0),
            ],
            "inference": "Scene-level structural evidence and loaded-scene "
                         "configuration population co-exist on the same "
                         "level; direct attribution is unavailable.",
            "hypothesis": None,
            "requires": ["object correlation", "GPU timing"],
        })

    if s.get("configuredTranslucencyCandidateCount", 0) > 0:
        candidates.append(population(
            "translucency_configured_candidate_population",
            "configuration_population",
            ["%d loaded-scene configured translucency candidates."
             % s.get("configuredTranslucencyCandidateCount", 0)],
            "Worth object-level validation when Translucency is under "
            "investigation.",
            ["object correlation"],
            bucket_ref="configuredTranslucencyCandidates"))

    if s.get("disableDepthTestTranslucentComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_disable_depth_test_population",
            "configuration_population",
            ["%d Surface Translucent components have disableDepthTest = "
             "true." % s.get("disableDepthTestTranslucentComponentCount", 0)],
            DISABLE_DEPTH_TEST_SEMANTICS,
            ["pixel/overdraw evidence", "timing"],
            bucket_ref="disableDepthTestTranslucentComponents"))

    if s.get("nonZeroTranslucencySortPriorityComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_nonzero_sort_priority_population",
            "configuration_population",
            ["%d components have non-zero TranslucencySortPriority."
             % s.get("nonZeroTranslucencySortPriorityComponentCount", 0)],
            SORT_PRIORITY_SEMANTICS,
            ["object correlation"],
            bucket_ref="nonZeroTranslucencySortPriorityComponents"))

    if s.get("twoSidedTranslucentComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_two_sided_population",
            "configuration_population",
            ["%d components have translucent slots with Two-Sided "
             "configuration." % s.get("twoSidedTranslucentComponentCount", 0)],
            TWO_SIDED_SEMANTICS,
            ["object correlation", "pixel coverage evidence"],
            bucket_ref="twoSidedTranslucentComponents"))

    if s.get("wpoTranslucentComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_wpo_population",
            "configuration_population",
            ["%d components have translucent slots using WPO."
             % s.get("wpoTranslucentComponentCount", 0)],
            WPO_SEMANTICS,
            ["object correlation", "timing"],
            bucket_ref="wpoTranslucentComponents"))

    if s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_mixed_surface_population",
            "configuration_population",
            ["%d components hold both Surface Opaque/Masked and Surface "
             "Translucent material facts."
             % s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0)],
            MIXED_SURFACE_SEMANTICS,
            ["object correlation"],
            bucket_ref="mixedOpaqueOrMaskedAndTranslucentComponents"))

    if s.get("translucentOnlyComponentCount", 0) > 0:
        candidates.append(population(
            "translucency_translucent_only_population",
            "configuration_population",
            ["%d components are translucent-only (no Surface "
             "Opaque/Masked slots)."
             % s.get("translucentOnlyComponentCount", 0)],
            "Translucent-only configuration population; worth "
            "representative validation when ordinary Translucency is "
            "under investigation.",
            ["object correlation"],
            bucket_ref="translucentOnlyComponents"))

    candidates.append(population(
        "translucency_surface_blend_mode_context",
        "configuration_context",
        ["surfaceTranslucentBlendModeBreakdown lists the actual Surface "
         "Translucent blend-mode population (component counts can "
         "overlap)."],
        "Blend-mode context is a raw configuration fact; it never "
        "implies cost ordering.",
        ["object correlation"],
        evidence_refs=["uePopulation"]))

    coverage = source.get("coverage", {})
    if coverage.get("materialCoverageStatus") != "verified":
        candidates.append({
            "id": "translucency_material_coverage_gap",
            "category": "evidence_completeness",
            "priorityHint": None,
            "evidenceRefs": ["coverage"],
            "bucketRef": None,
            "fact": [
                "coverage.materialCoverageStatus = %r"
                % coverage.get("materialCoverageStatus"),
                "coverage.niagaraMaterialCoverageStatus = %r"
                % coverage.get("niagaraMaterialCoverageStatus"),
            ],
            "inference": "UE configured translucency population may not "
                         "cover all renderer-level translucent content.",
            "hypothesis": None,
            "requires": ["renderer-level material verification"],
        })

    return candidates


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def build_source_validation(source, evidence, alignment):
    s = source.get("summary", {})
    scanned = s.get("scannedPrimitiveComponentCount", 0)
    categories = (
        s.get("landscapeGrassComponentCount", 0)
        + s.get("foliageComponentCount", 0)
        + s.get("pcgProceduralISMComponentCount", 0)
        + s.get("hismComponentCount", 0)
        + s.get("ismComponentCount", 0)
        + s.get("skeletalMeshComponentCount", 0)
        + s.get("staticMeshComponentCount", 0)
        + s.get("niagaraComponentCount", 0)
        + s.get("otherPrimitiveComponentCount", 0))
    surface_breakdown = s.get("surfaceTranslucentBlendModeBreakdown", [])
    surface_slots = sum(
        entry.get("materialSlotCount", 0) for entry in surface_breakdown)
    pass_breakdown = s.get("translucencyPassBreakdown", [])
    pass_slots = sum(
        entry.get("materialSlotCount", 0) for entry in pass_breakdown)
    pass_unknown = s.get("translucencyPassUnknownMaterialSlotCount", 0)
    source_buckets = source.get("candidateBuckets", {})
    coverage = source.get("coverage", {})
    return {
        "sourceSchemaValid": True,
        "categoryInvariantPassed": categories == scanned,
        "surfaceClassificationInvariantPassed": (
            s.get("translucentOnlyComponentCount", 0)
            + s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0)
            == s.get("surfaceTranslucentComponentCount", 0)),
        "surfaceBlendSlotInvariantPassed": (
            surface_slots == s.get("surfaceTranslucentMaterialSlotCount", 0)),
        "translucencyPassSlotInvariantPassed": (
            pass_slots + pass_unknown
            == s.get("surfaceTranslucentMaterialSlotCount", 0)),
        "requiredBucketsPresent": all(
            key in source_buckets for key in BUCKET_KEYS),
        "primitiveScanScopeValid": coverage.get("primitiveScanScope")
            == "loaded_scene_UPrimitiveComponent",
        "blendModeBreakdownScopeValid": s.get("blendModeBreakdownScope")
            == "all_resolved_material_slots_all_domains",
        "translucencyPassBreakdownScopeValid": s.get(
            "translucencyPassBreakdownScope")
            == "surface_translucent_material_slots",
    }


def check_source_invariants(source, warnings):
    s = source.get("summary", {})
    scanned = s.get("scannedPrimitiveComponentCount", 0)
    categories = (
        s.get("landscapeGrassComponentCount", 0)
        + s.get("foliageComponentCount", 0)
        + s.get("pcgProceduralISMComponentCount", 0)
        + s.get("hismComponentCount", 0)
        + s.get("ismComponentCount", 0)
        + s.get("skeletalMeshComponentCount", 0)
        + s.get("staticMeshComponentCount", 0)
        + s.get("niagaraComponentCount", 0)
        + s.get("otherPrimitiveComponentCount", 0))
    if categories != scanned:
        warnings.append(builder_warning(
            "TRANSLUCENCY_SOURCE_INVARIANT_FAILED",
            "category sum %d != scannedPrimitiveComponentCount %d"
            % (categories, scanned)))
    if (s.get("translucentOnlyComponentCount", 0)
            + s.get("mixedOpaqueOrMaskedAndTranslucentComponentCount", 0)
            != s.get("surfaceTranslucentComponentCount", 0)):
        warnings.append(builder_warning(
            "TRANSLUCENCY_SOURCE_INVARIANT_FAILED",
            "translucentOnly + mixed != surfaceTranslucentComponentCount"))
    surface_slots = sum(
        entry.get("materialSlotCount", 0)
        for entry in s.get("surfaceTranslucentBlendModeBreakdown", []))
    if surface_slots != s.get("surfaceTranslucentMaterialSlotCount", 0):
        warnings.append(builder_warning(
            "TRANSLUCENCY_SLOT_INVARIANT_FAILED",
            "surface translucent blend-mode slots %d != "
            "surfaceTranslucentMaterialSlotCount %d"
            % (surface_slots,
               s.get("surfaceTranslucentMaterialSlotCount", 0))))
    pass_slots = sum(
        entry.get("materialSlotCount", 0)
        for entry in s.get("translucencyPassBreakdown", []))
    pass_unknown = s.get("translucencyPassUnknownMaterialSlotCount", 0)
    if pass_slots + pass_unknown != s.get("surfaceTranslucentMaterialSlotCount", 0):
        warnings.append(builder_warning(
            "TRANSLUCENCY_SLOT_INVARIANT_FAILED",
            "pass slots %d + unknown %d != surfaceTranslucentMaterialSlotCount %d"
            % (pass_slots, pass_unknown,
               s.get("surfaceTranslucentMaterialSlotCount", 0))))


def collect_strings(value, path, out):
    """Recursively collect (path, string) pairs from nested dict/list
    structures. Deterministic walk order."""
    if isinstance(value, str):
        out.append((path, value))
    elif isinstance(value, dict):
        for key, child in value.items():
            collect_strings(child, "%s.%s" % (path, key), out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_strings(child, "%s[%d]" % (path, index), out)


def collect_keys(value, path, out):
    """Recursively collect (path, key) pairs. Used to detect forbidden
    combined-score field names."""
    if isinstance(value, dict):
        for key, child in value.items():
            out.append((path, key))
            collect_keys(child, "%s.%s" % (path, key), out)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            collect_keys(child, "%s[%d]" % (path, index), out)


def check_forbidden_language(report):
    """Case-insensitive substring scan of the builder-generated
    user-consumable sections against FORBIDDEN_LANGUAGE.
    analysisConstraints.forbiddenLanguage itself is excluded so the
    phrase list cannot self-match."""
    collected = []
    for section in ("status", "sceneStateAlignment", "coverage",
                    "translucencyStructuralEvidence",
                    "relatedPassContext", "uePopulation",
                    "translucencyFactors", "diagnosticCandidates"):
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
    """Per-entry timing rules: timingAvailable=false forbids a
    fabricated gpuTimeMs; timingAvailable=true requires a finite
    numeric >= 0 gpuTimeMs. Status-level consistency: when
    status.gpuTimingAvailable=false, no entry may carry timing at all;
    when it is true, individual passes may still legitimately have no
    timing."""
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

    check_entry("translucencyStructuralEvidence",
                report.get("translucencyStructuralEvidence", {}))
    for pass_name in RELATED_PASS_KEYS:
        check_entry(
            "relatedPassContext.%s" % pass_name,
            report.get("relatedPassContext", {}).get(pass_name, {}))
    return (not problems), problems


def check_mixed_metric_guardrail(report):
    """No combined score fields anywhere; a mixed-family evidence
    section must carry the mixed-dimension semantics."""
    problems = []
    keys = []
    collect_keys(report, "report", keys)
    for path, key in keys:
        if key in FORBIDDEN_COMBINED_KEYS:
            problems.append("forbidden combined field %r at %s" % (key, path))
    evidence = report.get("translucencyStructuralEvidence", {})
    if evidence.get("metricFamily") == "mixed":
        semantics_text = " ".join(evidence.get("semantics", []))
        if "cannot be summed" not in semantics_text:
            problems.append(
                "mixed metric family without mixed-dimension semantics")
    return (not problems), problems


def check_single_layer_water_separation(report):
    """SingleLayerWater structural evidence must live only in
    relatedPassContext.singleLayerWater and never be merged into
    translucencyStructuralEvidence."""
    problems = []
    evidence = report.get("translucencyStructuralEvidence", {})
    if "singleLayerWater" in evidence:
        problems.append(
            "translucencyStructuralEvidence contains singleLayerWater")
    return (not problems), problems


def check_population_scope(report):
    """Deterministic expected-scope validation: component factors must
    carry the loaded-scene UPrimitiveComponent scope and map one-to-one
    to their uePopulation counters; the slot factor must carry the
    slot-level scope; context factors must carry no fabricated
    count/scope. Bucket length is never a population count."""
    problems = []
    population = report.get("uePopulation", {})
    factors = report.get("translucencyFactors", {})

    for name, field in COMPONENT_POPULATION_FACTOR_KEYS.items():
        factor = factors.get(name, {})
        if factor.get("countScope") != COMPONENT_SCOPE:
            problems.append(
                "translucencyFactors.%s countScope = %r (expected %r)"
                % (name, factor.get("countScope"), COMPONENT_SCOPE))
        if factor.get("count") != population.get(field):
            problems.append(
                "translucencyFactors.%s count != uePopulation.%s"
                % (name, field))

    slot_factor = factors.get(SLOT_POPULATION_FACTOR_KEY, {})
    if slot_factor.get("countScope") != SLOT_SCOPE:
        problems.append(
            "translucencyFactors.%s countScope = %r (expected %r)"
            % (SLOT_POPULATION_FACTOR_KEY,
               slot_factor.get("countScope"), SLOT_SCOPE))
    if slot_factor.get("count") != population.get(SLOT_POPULATION_FIELD):
        problems.append(
            "translucencyFactors.%s count != uePopulation.%s"
            % (SLOT_POPULATION_FACTOR_KEY, SLOT_POPULATION_FIELD))

    for name in CONTEXT_FACTOR_KEYS:
        factor = factors.get(name, {})
        if factor.get("count") is not None:
            problems.append(
                "translucencyFactors.%s count is not null" % name)
        if factor.get("countAvailable") is not False:
            problems.append(
                "translucencyFactors.%s countAvailable is not false"
                % name)
        if factor.get("countScope") is not None:
            problems.append(
                "translucencyFactors.%s countScope is not null" % name)

    return problems


def finalize_report_validation(report, warnings):
    """Phase-2 validation over the complete report. Guardrail failures
    are non-fatal: validation.xxx is set false and a builder warning is
    appended; the report is still emitted."""
    validation = report["validation"]

    validation["translucencyPassEvidenceFound"] = report.get(
        "translucencyStructuralEvidence", {}).get("available", False)
    validation["sceneLevelMatch"] = report.get(
        "sceneStateAlignment", {}).get("levelMatch") is True

    validation["directObjectAttributionDisabled"] = (
        report["status"].get("directObjectAttributionAllowed") is False
        and report["sceneStateAlignment"].get(
            "directObjectAttributionAllowed") is False)
    if not validation["directObjectAttributionDisabled"]:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "directObjectAttribution guardrail: attribution is not "
            "disabled in status or sceneStateAlignment"))

    passed, problems = check_gpu_timing_guardrail(report)
    validation["gpuTimingGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "gpuTiming guardrail: %s" % detail))

    hits = check_forbidden_language(report)
    validation["noForbiddenCausalClaims"] = not hits
    for phrase, path in hits:
        warnings.append(builder_warning(
            "TRANSLUCENCY_FORBIDDEN_CAUSAL_LANGUAGE",
            "phrase %r found in %s" % (phrase, path)))

    scope_problems = check_population_scope(report)
    validation["populationScopeGuardrailPassed"] = not scope_problems
    for detail in scope_problems:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "populationScope guardrail: %s" % detail))

    passed, problems = check_mixed_metric_guardrail(report)
    validation["mixedMetricFamilyGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "mixedMetricFamily guardrail: %s" % detail))

    passed, problems = check_single_layer_water_separation(report)
    validation["singleLayerWaterSeparationPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "singleLayerWater separation: %s" % detail))

    # Coverage guardrail: coverage and status sections must agree and
    # only carry the two legal values ("verified" / "partial"). The
    # builder never rewrites partial -> verified; this check makes that
    # consistency an actual computed fact.
    coverage_status = report.get("coverage", {}).get("materialCoverageStatus")
    status_coverage = report.get("status", {}).get("materialCoverageStatus")
    validation["coverageGuardrailPassed"] = (
        coverage_status in ("verified", "partial")
        and status_coverage in ("verified", "partial")
        and coverage_status == status_coverage)
    if not validation["coverageGuardrailPassed"]:
        warnings.append(builder_warning(
            "TRANSLUCENCY_GUARDRAIL_FAILED",
            "coverage guardrail: coverage/status sections are "
            "inconsistent or carry an invalid status value"))

    return validation


def validate_bucket_refs(report, warnings):
    buckets = report.get("candidateBuckets", {})
    for name, factor in report.get("translucencyFactors", {}).items():
        ref = factor.get("bucketRef")
        if ref is not None and (
                ref not in buckets or not isinstance(buckets.get(ref), list)):
            warnings.append(builder_warning(
                "TRANSLUCENCY_BUCKET_REF_INVALID",
                "translucencyFactors.%s references unknown bucket %r"
                % (name, ref)))
            factor["bucketRef"] = None
    for candidate in report.get("diagnosticCandidates", []):
        ref = candidate.get("bucketRef")
        if ref is not None and (
                ref not in buckets or not isinstance(buckets.get(ref), list)):
            warnings.append(builder_warning(
                "TRANSLUCENCY_BUCKET_REF_INVALID",
                "%s references unknown bucket %r"
                % (candidate.get("id"), ref)))
            candidate["bucketRef"] = None


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def print_summary(out_path, report):
    status = report["status"]
    align = report["sceneStateAlignment"]
    evidence = report["translucencyStructuralEvidence"]
    pop = report["uePopulation"]
    validation = report["validation"]

    def fmt(value):
        return "None" if value is None else str(value)

    print("Translucency report written to: %s" % out_path)
    print()
    print("Status:")
    print("  translucencySummaryAvailable: %s"
          % fmt(status["translucencySummaryAvailable"]))
    print("  performanceReportAvailable: %s"
          % fmt(status["performanceReportAvailable"]))
    print("  translucencyStructuralEvidenceAvailable: %s"
          % fmt(status["translucencyStructuralEvidenceAvailable"]))
    print("  gpuTimingAvailable: %s" % fmt(status["gpuTimingAvailable"]))
    print("  materialCoverageStatus: %s" % fmt(status["materialCoverageStatus"]))
    print("  niagaraMaterialCoverageStatus: %s"
          % fmt(status["niagaraMaterialCoverageStatus"]))
    print()
    print("Scene state alignment:")
    print("  Level match: %s" % fmt(align["levelMatch"]))
    print("  Status: %s" % fmt(align["alignmentStatus"]))
    print()
    print("Translucency structural evidence:")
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
    print("UE population:")
    print("  scannedPrimitiveComponentCount: %d"
          % pop["scannedPrimitiveComponentCount"])
    print("  materialBearingPrimitiveCount: %d"
          % pop["materialBearingPrimitiveCount"])
    print("  configuredTranslucencyCandidateCount: %d"
          % pop["configuredTranslucencyCandidateCount"])
    print("  surfaceTranslucentComponentCount: %d"
          % pop["surfaceTranslucentComponentCount"])
    print("  translucentOnly: %d / mixed: %d"
          % (pop["translucentOnlyComponentCount"],
             pop["mixedOpaqueOrMaskedAndTranslucentComponentCount"]))
    print("  surfaceTranslucentMaterialSlotCount: %d"
          % pop["surfaceTranslucentMaterialSlotCount"])
    print("  instances: %s" % json.dumps(
        {k: v for k, v in pop["instances"].items()
         if not isinstance(v, str)}, ensure_ascii=False))
    print()
    print("Candidate buckets: %d" % (len(report["candidateBuckets"]) - 2))
    print("Translucency factors: %d" % len(report["translucencyFactors"]))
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
        "translucency_summary": os.path.join(saved, "translucency_render_summary.json"),
        "performance_report": os.path.join(saved, "performance_report.json"),
        "output": os.path.join(saved, "translucency_report.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="Merge UE Translucency configuration facts with "
                    "RenderDoc scene-level Translucency structural "
                    "evidence into a compact translucency_report.json.")
    parser.add_argument("--translucency-summary",
                        default=defaults["translucency_summary"],
                        help="Path to GetTranslucencyRenderSummary JSON "
                             "(MCP envelope or unwrapped). "
                             "Default: %s" % defaults["translucency_summary"])
    parser.add_argument("--performance-report",
                        default=defaults["performance_report"],
                        help="Path to performance_report.json. "
                             "Default: %s" % defaults["performance_report"])
    parser.add_argument("--output",
                        default=defaults["output"],
                        help="Output path for translucency_report.json. "
                             "Default: %s" % defaults["output"])
    args = parser.parse_args()

    source = load_translucency_summary(args.translucency_summary)
    perf = load_performance_report(args.performance_report)
    perf_available = perf is not None

    gpu_timing = bool(perf.get("status", {}).get("gpuTimingAvailable", False)) \
        if perf_available else False

    builder_warnings = []

    evidence = build_translucency_structural_evidence(perf, builder_warnings)
    related = build_related_pass_context(perf, builder_warnings)
    alignment = build_scene_state_alignment(source, perf, builder_warnings)
    candidate_buckets = build_candidate_buckets(source, builder_warnings)
    check_source_invariants(source, builder_warnings)

    coverage = build_coverage(source)

    report = {
        "schemaVersion": 1,
        "reportType": "translucency",
        "context": build_context(source, perf),
        "status": build_status(source, perf_available,
                               evidence.get("available", False),
                               gpu_timing),
        "sceneStateAlignment": alignment,
        "coverage": coverage,
        "translucencyStructuralEvidence": evidence,
        "relatedPassContext": related,
        "uePopulation": build_ue_population(source),
        "translucencyFactors": build_translucency_factors(source),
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
