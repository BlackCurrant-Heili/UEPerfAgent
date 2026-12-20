#!/usr/bin/env python3
r"""build_basepass_report.py - Deterministic BasePass Report Builder.

Merges UE loaded-scene BasePass-relevant configuration facts
(GetBasePassRenderSummary output, schemaVersion 2) with the RenderDoc
scene-level BasePass structural evidence already present in
performance_report.json into a compact, machine-readable
basepass_report.json for the DiagnoseBasePass Skill.

This builder is deterministic and only:
  - normalizes inputs
  - compresses UE BasePass configuration facts
  - merges RenderDoc scene-level pass structural context
  - annotates scene-state alignment
  - organizes candidate populations
  - runs data-quality checks
  - emits analysis constraints

It does NOT:
  - call Unreal MCP or RenderDoc MCP
  - rescan UE or re-traverse RenderDoc
  - recompute pass workload
  - read performance_snapshot.json
  - claim GPU bottlenecks, GPU ms, or optimization percentages
  - guess object -> draw attribution
  - infer semantics from actor/material names
  - do free-form root-cause inference

Usage:
  python Tools\TAAgent\build_basepass_report.py
  python Tools\TAAgent\build_basepass_report.py ^
      --basepass-summary Saved\TAAgent\basepass_render_summary.json ^
      --performance-report Saved\TAAgent\performance_report.json ^
      --output Saved\TAAgent\basepass_report.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# The 16 deterministic candidate buckets emitted by the UE tool (schema v2).
BUCKET_KEYS = [
    "topByInstanceCount",
    "topByLOD0TriangleCount",
    "topByBoundsSize",
    "topByMaterialSlotCount",
    "configuredMainPassCandidates",
    "opaqueComponents",
    "maskedComponents",
    "twoSidedComponents",
    "wpoComponents",
    "maskedTwoSidedWpoComponents",
    "translucentComponents",
    "mixedOpaqueMaskedComponents",
    "naniteComponents",
    "nonNaniteComponents",
    "renderInMainPassFalseComponents",
    "singleLayerWaterComponents",
]

# Compact per-bucket-entry fields only. No actorClass / componentClass, no
# full bounds xyz, no basePassRelevance.basis, no materials, no meshPath.
# materialSlotCount is hoisted from materialFeatures; materialFeatures keeps
# only the any* booleans.
COMPACT_BUCKET_ENTRY_FIELDS = [
    "actorLabel",
    "componentName",
    "componentCategory",
    "meshName",
    "mobility",
    "visible",
    "registered",
    "castShadow",
    "renderInMainPass",
    "renderInDepthPass",
    "naniteConfigured",
    "hasValidNaniteData",
    "instanceRankingValue",
    "instanceRankingSource",
    "lod0TriangleCount",
    "materialSlotCount",
    "materialFeatures",
    "configuredMainPassCandidate",
    "boundsMaxMeters",
]

COMPACT_MATERIAL_FEATURE_FIELDS = [
    "anyOpaque",
    "anyMasked",
    "anyTranslucent",
    "anyTwoSided",
    "anyWPO",
    "anyOpaqueOrMaskedSurface",
    "anySingleLayerWater",
]

# Spec allows up to 10 entries per bucket ("最多保留 10 个"). 7 keeps the
# compact report under the ~120 KB output target while staying a solid
# representative sample.
MAX_BUCKET_ENTRIES = 7

# Adjacent RenderDoc passes retained as scene-level structural context.
# prePass / velocity / singleLayerWater live in the draw family;
# naniteVisBuffer lives in the compute family.
ADJACENT_PASS_FAMILIES = {
    "prePass": "draw",
    "velocity": "draw",
    "naniteVisBuffer": "compute",
    "singleLayerWater": "draw",
}

ADJACENT_PASS_KEYS = ["prePass", "velocity", "naniteVisBuffer", "singleLayerWater"]

# Shared structural finding fields, per family.
DRAW_PASS_FIELDS = [
    "metricFamily",
    "drawCount",
    "dispatchCount",
    "meshDispatchCount",
    "sumNumIndicesRaw",
    "rawElementInstanceWork",
    "executionEventId",
    "gpuTimeMs",
]
COMPUTE_PASS_FIELDS = DRAW_PASS_FIELDS

# performance_report diagnostic candidate ids whose severityHint can be
# inherited as priorityHint (same house pattern as the foliage builder).
PERF_CANDIDATE_ID_BY_PASS = {
    "basePass": "draw_structural_basePass",
}

SCENE_STATE_ALIGNMENT_REASON = (
    "The UE BasePass summary is a loaded-scene snapshot and no shared "
    "capture/streaming-state identity proves that it matches the RenderDoc "
    "capture exactly."
)

BASEPASS_SEMANTICS = [
    "BasePass pass evidence is scene-level RenderDoc structural evidence.",
    "It is not object-level UE attribution.",
    "drawCount != object count",
    "sumNumIndicesRaw != triangle count",
    "rawElementInstanceWork != rasterized triangles",
    "rawElementInstanceWork != shaded pixels",
    "rawElementInstanceWork != GPU time",
    "UE candidate populations != components proven to have submitted "
    "BasePass draws",
]

ADJACENT_PASS_SEMANTICS = [
    "Adjacent passes are captured-scene structural context only, never "
    "recomputed by this builder.",
    "BasePass / PrePass / Velocity structural workloads must not be summed "
    "into one combined complexity score.",
    "Nanite VisBuffer compute metrics must not be combined with classic "
    "BasePass draw metrics.",
    "SingleLayerWater keeps its own pass structural evidence and must not "
    "be added into BasePass workload.",
]

BUCKET_SEMANTICS = {
    "general": (
        "candidateBuckets are representative investigation samples. They "
        "are not a population distribution, not a current-frame visible "
        "list, not a BasePass contributor list and not a GPU cost ranking."
    ),
    "topByLOD0TriangleCount": "asset-level geometry ordering only.",
    "topByMaterialSlotCount": "material-slot-count ordering only.",
    "topByBoundsSize": "spatial bounds ordering only.",
    "topByInstanceCount": "source instanceRankingValue ordering only.",
}

FEATURE_POPULATION_SCOPE = "all_scanned_loaded_scene_mesh_components"

MATERIAL_FEATURE_OVERLAP_SEMANTICS = (
    "Opaque, Masked, Two-Sided, WPO and Translucent populations can "
    "overlap. They are not mutually exclusive and must not be summed to "
    "meshComponentCount. mixedOpaqueMaskedComponentCount is an independent "
    "fact."
)

INSTANCE_FAMILIES_SEMANTICS = (
    "logical, render and procedural instance counts use different counting "
    "semantics and must never be summed into one total instance count. "
    "topByInstanceCount ordering uses the source-provided "
    "instanceRankingValue and instanceRankingSource only."
)

MASKED_TWO_SIDED_WPO_SAMPLE_SEMANTICS = (
    "The source bucket is truncated and this report retains only a compact "
    "representative subset. The full triple-intersection population count "
    "is not available in the source summary, so no population size can be "
    "inferred from the bucket."
)

SINGLE_LAYER_WATER_NOTE = (
    "Scene-level SingleLayerWater structural context co-exists with a "
    "loaded-scene SingleLayerWater configuration population. No "
    "object-level attribution exists."
)

NANITE_PATH_NOTE = (
    "NaniteConfigured UE population is not proven to participate in the "
    "current Nanite VisBuffer execution."
)

# Fixed analysis constraints: the mandated no-pseudo-correlation strings,
# streaming guardrails and per-configuration limits (spec 三十).
ANALYSIS_CONSTRAINTS = [
    "UE summary is a loaded-scene configuration snapshot.",
    "Loaded-scene visibility != current-frame camera visibility.",
    "configuredMainPassCandidate != confirmed current-frame BasePass participant.",
    "renderInMainPass != current-frame draw submission.",
    "renderInDepthPass != current-frame PrePass/depth submission.",
    "UE summary and RenderDoc capture may represent different streaming states.",
    "Same level package does not prove identical scene state.",
    "LandscapeGrass population is streaming-sensitive.",
    "Cross-run population comparison requires fixed camera and stable streaming.",
    "No direct UE component -> RenderDoc BasePass draw mapping exists.",
    "BasePass evidence is scene-level.",
    "drawCount != object count.",
    "sumNumIndicesRaw != triangle count.",
    "rawElementInstanceWork is structural only.",
    "LOD0 triangle count is asset-level, not current-frame submitted/rasterized/shaded triangles.",
    "logical/render/procedural instance counts must not be summed.",
    "Masked != confirmed overdraw/GPU cost.",
    "TwoSided != doubled cost.",
    "WPO != confirmed Velocity/VSM cost.",
    "large bounds != poor culling.",
    "NaniteConfigured=false != unsupported.",
    "NaniteConfigured=true != classic BasePass participation.",
    "Nanite VisBuffer metrics and classic BasePass metrics must not be combined into one score.",
    "feature population counts are scoped to all scanned mesh components unless explicitly stated otherwise.",
    "bucket samples cannot infer exact population distribution.",
    "SingleLayerWater pass evidence must remain separate from BasePass.",
    "GPU timing unavailable means no ms or confirmed bottleneck claims.",
]

REQUIRED_LANGUAGE = [
    "candidate",
    "configuration population",
    "structural evidence",
    "scene-level",
    "loaded-scene",
    "potential",
    "requires timing validation",
    "requires object correlation",
    "streaming state unverified",
]

FORBIDDEN_LANGUAGE = [
    "confirmed BasePass bottleneck",
    "confirmed object contributor",
    "OceanPlane caused BasePass",
    "foliage caused BasePass",
    "Masked caused overdraw",
    "WPO caused Velocity",
    "Nanite should be enabled",
    "LOD definitely wrong",
    "culling definitely bad",
    "GPU X ms",
    "X% optimization gain",
    "current-frame triangle count from LOD0",
]


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_json_file(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_basepass_summary(path):
    """Load the UE BasePass summary. Accepts both the raw MCP envelope
    {"returnValue": {...}} and an already-unwrapped JSON object.
    Fatal on missing/invalid input, and fatal when schemaVersion != 2."""
    if not os.path.isfile(path):
        print("ERROR [BASEPASS_SUMMARY_INPUT_MISSING]: BasePass summary file not found: %s" % path)
        sys.exit(1)
    try:
        data = load_json_file(path)
    except Exception as exc:  # noqa: BLE001 - report a clean fatal error
        print("ERROR [BASEPASS_SUMMARY_INPUT_MISSING]: cannot parse %s: %s" % (path, exc))
        sys.exit(1)
    if isinstance(data, dict) and isinstance(data.get("returnValue"), dict):
        data = data["returnValue"]
    if not isinstance(data, dict):
        print("ERROR [BASEPASS_SUMMARY_INPUT_MISSING]: root of %s is not a JSON object" % path)
        sys.exit(1)
    if data.get("schemaVersion") != 2:
        print("ERROR [BASEPASS_SUMMARY_SCHEMA_MISMATCH]: expected schemaVersion 2, "
              "got %r in %s" % (data.get("schemaVersion"), path))
        sys.exit(1)
    if not data.get("bSuccess", False):
        print("ERROR [BASEPASS_SUMMARY_NOT_SUCCESSFUL]: bSuccess is false in %s" % path)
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
    """Compact one source bucket entry (schema v2, 20 fields) down to the
    diagnostic whitelist. boundsMaxMeters = max(boundsSizeMeters.xyz);
    configuredMainPassCandidate is hoisted from basePassRelevance;
    materialSlotCount is hoisted from materialFeatures. Deterministic
    compaction, not a cost score."""
    compact = {key: entry[key] for key in COMPACT_BUCKET_ENTRY_FIELDS if key in entry}
    bounds = entry.get("boundsSizeMeters")
    if isinstance(bounds, dict):
        compact["boundsMaxMeters"] = max(
            float(bounds.get("x", 0.0)),
            float(bounds.get("y", 0.0)),
            float(bounds.get("z", 0.0)),
        )
    relevance = entry.get("basePassRelevance")
    if isinstance(relevance, dict):
        compact["configuredMainPassCandidate"] = relevance.get(
            "configuredMainPassCandidate", False)
    features = entry.get("materialFeatures")
    if isinstance(features, dict):
        compact["materialFeatures"] = {
            key: features[key] for key in COMPACT_MATERIAL_FEATURE_FIELDS
            if key in features
        }
        compact["materialSlotCount"] = features.get("materialSlotCount")
    return compact


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_provenance(args, basepass, perf):
    provenance = {
        "basepassSummaryFile": args.basepass_summary,
        "performanceReportFile": args.performance_report,
        "generatedAtUTC": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
    }
    try:
        mtime = os.path.getmtime(args.basepass_summary)
        provenance["basepassSummaryFileMtimeUTC"] = datetime.fromtimestamp(
            mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    except OSError:
        pass
    # Label the mtime explicitly: file modification time, not an engine
    # capture timestamp. No invented capture ID, no invented UE scan time.
    provenance["basepassSummaryTimestampNote"] = (
        "basepassSummaryFileMtimeUTC is the input file's modification "
        "time, not an engine capture timestamp.")
    # Keep the performance report's own provenance when present.
    if perf is not None and isinstance(perf.get("source"), dict):
        provenance["performanceReportProvenance"] = perf["source"]
    return provenance


def build_status(basepass, perf_available, basepass_evidence_available, gpu_timing):
    return {
        "basePassSummaryAvailable": True,
        "performanceReportAvailable": perf_available,
        "basePassStructuralEvidenceAvailable": basepass_evidence_available,
        # Inherited verbatim from performance_report.status.gpuTimingAvailable;
        # never self-judged.
        "gpuTimingAvailable": gpu_timing,
        "sceneStateAlignmentVerified": False,
        "directObjectAttributionAllowed": False,
    }


def build_context(basepass, perf):
    context = {}
    for key in ("levelPackage", "worldName", "naniteEnabled",
                "virtualShadowMapsEnabled", "featureLevel", "shaderPlatform"):
        context[key] = basepass.get("context", {}).get(key)
    # RenderDoc context: only copy fields that already exist in
    # performance_report. No invented capture identity.
    if perf is not None and isinstance(perf.get("sceneOverview"), dict):
        context["renderDocSceneOverview"] = {
            "worldName": perf["sceneOverview"].get("worldName"),
            "levelPackage": perf["sceneOverview"].get("levelPackage"),
        }
    else:
        context["renderDocSceneOverview"] = None
    return context


def build_scene_state_alignment(basepass, perf, warnings):
    basepass_level = basepass.get("context", {}).get("levelPackage")
    perf_level = None
    if perf is not None:
        perf_level = perf.get("sceneOverview", {}).get("levelPackage")

    if perf_level is None or basepass_level is None:
        level_match = None
        status = "unknown"
    elif basepass_level == perf_level:
        # Same levelPackage only ever means "same level, state unverified".
        # Never "aligned", never "same capture", never "same population".
        level_match = True
        status = "same_level_scene_state_unverified"
    else:
        level_match = False
        status = "level_mismatch"
        warnings.append(builder_warning(
            "BASEPASS_LEVEL_MISMATCH",
            "BasePass summary levelPackage %r != performance report levelPackage %r"
            % (basepass_level, perf_level)))
    return {
        "levelMatch": level_match,
        "alignmentStatus": status,
        "directObjectAttributionAllowed": False,
        "reason": SCENE_STATE_ALIGNMENT_REASON,
    }


def build_basepass_structural_evidence(perf, warnings):
    """Copy the canonical BasePass structural finding from
    performance_report only - never recompute workload, never re-traverse
    RenderDoc."""
    evidence = {
        "available": False,
        "passName": "BasePass",
        "metricFamily": None,
        "drawCount": None,
        "dispatchCount": None,
        "meshDispatchCount": None,
        "sumNumIndicesRaw": None,
        "rawElementInstanceWork": None,
        "executionEventId": None,
        "gpuTimeMs": None,
        "timingAvailable": False,
        "semantics": BASEPASS_SEMANTICS,
    }
    if perf is None:
        warnings.append(builder_warning(
            "BASEPASS_PERFORMANCE_REPORT_MISSING",
            "performance report unavailable; BasePass structural evidence omitted"))
        return evidence
    entry = None
    for family in ("draw",):
        for candidate in perf.get("structuralFindings", {}).get(family, []):
            if candidate.get("pass") == "basePass":
                entry = candidate
                break
    if entry is None:
        warnings.append(builder_warning(
            "BASEPASS_PASS_EVIDENCE_MISSING",
            "no basePass structural finding in performance report"))
        return evidence
    evidence["available"] = True
    evidence["metricFamily"] = entry.get("metricFamily")
    evidence["drawCount"] = entry.get("drawCount")
    evidence["dispatchCount"] = entry.get("dispatchCount")
    evidence["meshDispatchCount"] = entry.get("meshDispatchCount")
    evidence["sumNumIndicesRaw"] = entry.get("sumNumIndicesRaw")
    evidence["rawElementInstanceWork"] = entry.get("rawElementInstanceWork")
    evidence["executionEventId"] = entry.get("executionEventId")
    # gpuTimeMs stays null: timing is unavailable in the source report and
    # must never be fabricated from structural workload.
    evidence["gpuTimeMs"] = None
    return evidence


def build_adjacent_pass_context(perf, warnings):
    """Copy existing adjacent-pass facts from performance_report only.
    Missing passes are marked available=false with
    BASEPASS_PASS_EVIDENCE_MISSING. Families differ (draw vs compute) and
    are never merged into one score."""
    findings = {}
    if perf is not None:
        for family in ("draw", "compute", "mixed"):
            for entry in perf.get("structuralFindings", {}).get(family, []):
                pass_name = entry.get("pass")
                if pass_name:
                    findings[pass_name] = entry

    context = {"semantics": ADJACENT_PASS_SEMANTICS}
    for pass_name in ADJACENT_PASS_KEYS:
        family = ADJACENT_PASS_FAMILIES[pass_name]
        entry = findings.get(pass_name)
        if entry is None:
            if perf is None:
                detail = "%s: performance report unavailable" % pass_name
            else:
                detail = ("%s: no %s structural finding in performance report"
                          % (pass_name, family))
            warnings.append(builder_warning("BASEPASS_PASS_EVIDENCE_MISSING", detail))
            context[pass_name] = {
                "available": False,
                "passName": pass_name,
                "metricFamily": family,
                "drawCount": None,
                "dispatchCount": None,
                "meshDispatchCount": None,
                "sumNumIndicesRaw": None,
                "rawElementInstanceWork": None,
                "executionEventId": None,
                "timingAvailable": False,
                "gpuTimeMs": None,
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
            "timingAvailable": False,
            "gpuTimeMs": None,
        }
    return context


def build_ue_population(basepass):
    s = basepass.get("summary", {})
    return {
        "scanScope": "loaded_scene_mesh_components",
        "meshComponentCount": s.get("meshComponentCount", 0),
        "categories": {
            "landscapeGrass": s.get("landscapeGrassComponentCount", 0),
            "foliage": s.get("foliageComponentCount", 0),
            "pcgProceduralIsm": s.get("pcgProceduralIsmComponentCount", 0),
            "hism": s.get("hismComponentCount", 0),
            "ism": s.get("ismComponentCount", 0),
            "skeletalMesh": s.get("skeletalMeshComponentCount", 0),
            "staticMesh": s.get("staticMeshComponentCount", 0),
            "otherMesh": s.get("otherMeshComponentCount", 0),
        },
        "visibility": {
            "visible": s.get("visibleComponentCount", 0),
            "notVisible": s.get("notVisibleComponentCount", 0),
        },
        "registration": {
            "registered": s.get("registeredComponentCount", 0),
            "unregistered": s.get("unregisteredComponentCount", 0),
        },
        "mainPassConfiguration": {
            "trueCount": s.get("renderInMainPassTrueCount", 0),
            "falseCount": s.get("renderInMainPassFalseCount", 0),
            "unknownCount": s.get("renderInMainPassUnknownCount", 0),
        },
        "depthPassConfiguration": {
            "trueCount": s.get("renderInDepthPassTrueCount", 0),
            "falseCount": s.get("renderInDepthPassFalseCount", 0),
            "unknownCount": s.get("renderInDepthPassUnknownCount", 0),
        },
        "configuredMainPassCandidateCount": s.get("configuredMainPassCandidateCount", 0),
        "materialFeaturePopulations": {
            "featurePopulationScope": FEATURE_POPULATION_SCOPE,
            "overlapSemantics": MATERIAL_FEATURE_OVERLAP_SEMANTICS,
            "surfaceOpaqueOrMasked": s.get("surfaceOpaqueOrMaskedComponentCount", 0),
            "opaque": s.get("opaqueComponentCount", 0),
            "masked": s.get("maskedComponentCount", 0),
            "twoSided": s.get("twoSidedComponentCount", 0),
            "wpo": s.get("wpoComponentCount", 0),
            "translucent": s.get("translucentComponentCount", 0),
            "mixedOpaqueMasked": s.get("mixedOpaqueMaskedComponentCount", 0),
            "singleLayerWater": s.get("singleLayerWaterComponentCount", 0),
        },
        "nanitePopulation": {
            "naniteConfigured": s.get("naniteConfiguredComponentCount", 0),
            "nonNaniteConfigured": s.get("nonNaniteConfiguredComponentCount", 0),
            "naniteUnknown": s.get("naniteUnknownComponentCount", 0),
        },
        "uniqueMeshCount": s.get("uniqueMeshCount", 0),
        "uniqueMaterialCount": s.get("uniqueMaterialCount", 0),
        "shadowCastingComponentCount": s.get("shadowCastingComponentCount", 0),
        "instances": {
            "logical": s.get("totalLogicalInstances", 0),
            "render": s.get("totalRenderInstances", 0),
            "procedural": s.get("totalProceduralInstances", 0),
            "semantics": INSTANCE_FAMILIES_SEMANTICS,
        },
    }


def build_candidate_buckets(basepass, warnings):
    buckets = basepass.get("candidateBuckets", {})
    compacted = {}
    for key in BUCKET_KEYS:
        if key not in buckets:
            warnings.append(builder_warning(
                "BASEPASS_REQUIRED_BUCKET_MISSING",
                "source candidateBuckets is missing %r" % key))
            compacted[key] = []
            continue
        # Source order preserved; no re-sorting.
        compacted[key] = [
            compact_bucket_entry(entry)
            for entry in buckets.get(key, [])[:MAX_BUCKET_ENTRIES]
        ]
    return compacted


def build_basepass_factors(basepass):
    s = basepass.get("summary", {})
    def counted(name, key, bucket, semantics):
        return {
            "count": s.get(key, 0),
            "countAvailable": True,
            "countScope": FEATURE_POPULATION_SCOPE,
            "bucketRef": bucket,
            "semantics": semantics,
        }

    def sampled(name, bucket, semantics):
        # No full-scan count exists for these structural orderings; the
        # bucket is a truncated representative sample only.
        return {
            "count": None,
            "countAvailable": False,
            "countScope": None,
            "bucketRef": bucket,
            "semantics": semantics,
        }

    return {
        "configuredMainPassPopulation": counted(
            "configuredMainPassPopulation", "configuredMainPassCandidateCount",
            "configuredMainPassCandidates",
            "Passed the loaded-scene BasePass configuration gate. "
            "Configuration fact, not confirmed current-frame BasePass "
            "participation."),
        "opaquePopulation": counted(
            "opaquePopulation", "opaqueComponentCount", "opaqueComponents",
            "Components with at least one opaque material slot."),
        "maskedPopulation": counted(
            "maskedPopulation", "maskedComponentCount", "maskedComponents",
            "Components with at least one masked material slot. Masked "
            "configuration does not prove overdraw."),
        "twoSidedPopulation": counted(
            "twoSidedPopulation", "twoSidedComponentCount", "twoSidedComponents",
            "Components with at least one two-sided material slot. "
            "Two-sided configuration does not prove doubled cost."),
        "wpoPopulation": counted(
            "wpoPopulation", "wpoComponentCount", "wpoComponents",
            "Components with at least one WPO material slot. WPO "
            "configuration does not prove Velocity/VSM cost."),
        "mixedOpaqueMaskedPopulation": counted(
            "mixedOpaqueMaskedPopulation", "mixedOpaqueMaskedComponentCount",
            "mixedOpaqueMaskedComponents",
            "Components with both opaque and masked material slots."),
        "nonNanitePopulation": counted(
            "nonNanitePopulation", "nonNaniteConfiguredComponentCount",
            "nonNaniteComponents",
            "Components with NaniteConfigured=false (asset configuration). "
            "Not equal to unsupported."),
        "naniteConfiguredPopulation": counted(
            "naniteConfiguredPopulation", "naniteConfiguredComponentCount",
            "naniteComponents",
            "Components with NaniteConfigured=true (asset configuration). "
            "Not equal to classic BasePass participation."),
        "singleLayerWaterPopulation": counted(
            "singleLayerWaterPopulation", "singleLayerWaterComponentCount",
            "singleLayerWaterComponents",
            "Components with at least one SingleLayerWater shading model "
            "slot."),
        "highInstancePopulation": sampled(
            "highInstancePopulation", "topByInstanceCount",
            "Structural ordering by source instanceRankingValue only."),
        "highLOD0GeometryPopulation": sampled(
            "highLOD0GeometryPopulation", "topByLOD0TriangleCount",
            "Asset-level LOD0 geometry ordering only; not current-frame "
            "triangles."),
        "largeBoundsPopulation": sampled(
            "largeBoundsPopulation", "topByBoundsSize",
            "Spatial bounds ordering only; large bounds do not prove poor "
            "culling."),
        "highMaterialSlotPopulation": sampled(
            "highMaterialSlotPopulation", "topByMaterialSlotCount",
            "Material-slot-count ordering only; not a shader cost ranking."),
        "maskedTwoSidedWpoSample": sampled(
            "maskedTwoSidedWpoSample", "maskedTwoSidedWpoComponents",
            MASKED_TWO_SIDED_WPO_SAMPLE_SEMANTICS),
    }


def build_diagnostic_candidates(basepass, basepass_evidence, perf):
    s = basepass.get("summary", {})

    def severity_hint(candidate_id):
        if perf is None:
            return None
        for entry in perf.get("diagnosticCandidates", []):
            if entry.get("id") == candidate_id:
                return entry.get("severityHint")
        return None

    def population(candidate_id, category, facts, requires=None, notes=None):
        return {
            "id": candidate_id,
            "category": category,
            "priorityHint": None,
            "confidence": "configuration_population",
            "facts": facts,
            "requires": requires or ["object correlation"],
            "notes": notes or [],
        }

    candidates = []

    # 1. Scene structural context: inherits the matching performance_report
    #    BasePass candidate priorityHint; null when no matching candidate.
    if basepass_evidence.get("available", False):
        candidates.append({
            "id": "basepass_scene_structural_context",
            "category": "scene_structural",
            "priorityHint": severity_hint(PERF_CANDIDATE_ID_BY_PASS["basePass"]),
            "confidence": "scene_structural",
            "evidence": [
                {key: basepass_evidence[key] for key in
                 ("passName", "metricFamily", "drawCount", "dispatchCount",
                  "meshDispatchCount", "sumNumIndicesRaw",
                  "rawElementInstanceWork", "executionEventId", "gpuTimeMs")
                 if key in basepass_evidence}
            ],
            "requires": ["GPU timing", "object correlation"],
        })

    # 2. Non-Nanite large-geometry population: the two referenced buckets
    #    co-existing does not mean the intersection was computed.
    candidates.append(population(
        "basepass_nonnanite_large_geometry_population",
        "configuration_population",
        [
            {"bucketRef": "topByLOD0TriangleCount"},
            {"bucketRef": "nonNaniteComponents"},
        ],
        requires=["object correlation", "current-frame LOD evidence"],
        notes=["The two buckets co-existing does not mean the intersection "
               "was computed. Top LOD0 geometry is not automatically "
               "current-frame BasePass work."]))

    candidates.append(population(
        "basepass_masked_population",
        "configuration_population",
        [{"count": s.get("maskedComponentCount", 0),
          "bucketRef": "maskedComponents"}],
        requires=["object correlation", "pixel/overdraw evidence", "timing"]))

    candidates.append(population(
        "basepass_wpo_population",
        "configuration_population",
        [{"count": s.get("wpoComponentCount", 0),
          "bucketRef": "wpoComponents"}],
        requires=["object correlation", "timing"]))

    candidates.append(population(
        "basepass_two_sided_population",
        "configuration_population",
        [{"count": s.get("twoSidedComponentCount", 0),
          "bucketRef": "twoSidedComponents"}]))

    candidates.append(population(
        "basepass_high_material_slot_population",
        "configuration_population",
        [{"bucketRef": "topByMaterialSlotCount"}]))

    candidates.append(population(
        "basepass_high_instance_population",
        "configuration_population",
        [{"bucketRef": "topByInstanceCount"}]))

    candidates.append(population(
        "basepass_large_bounds_population",
        "configuration_population",
        [{"bucketRef": "topByBoundsSize"}]))

    candidates.append(population(
        "basepass_single_layer_water_population",
        "configuration_population",
        [{"count": s.get("singleLayerWaterComponentCount", 0),
          "bucketRef": "singleLayerWaterComponents"},
         {"adjacentPassContext": "singleLayerWater"}],
        notes=[SINGLE_LAYER_WATER_NOTE]))

    candidates.append(population(
        "basepass_nanite_path_context",
        "configuration_population",
        [{"count": s.get("naniteConfiguredComponentCount", 0),
          "bucketRef": "naniteComponents"},
         {"adjacentPassContext": "naniteVisBuffer"}],
        notes=[NANITE_PATH_NOTE]))

    return candidates


def build_source_validation(basepass, basepass_evidence, alignment, buckets_present):
    """Phase-1 validation: deterministic source-level checks. The four
    report-level guardrails (attribution / timing / scope / forbidden
    language) are computed in finalize_report_validation once the full
    report exists - never hardcoded."""
    s = basepass.get("summary", {})
    mesh = s.get("meshComponentCount", 0)
    categories = (
        s.get("landscapeGrassComponentCount", 0)
        + s.get("foliageComponentCount", 0)
        + s.get("pcgProceduralIsmComponentCount", 0)
        + s.get("hismComponentCount", 0)
        + s.get("ismComponentCount", 0)
        + s.get("skeletalMeshComponentCount", 0)
        + s.get("staticMeshComponentCount", 0)
        + s.get("otherMeshComponentCount", 0))
    nanite = (s.get("naniteConfiguredComponentCount", 0)
              + s.get("nonNaniteConfiguredComponentCount", 0)
              + s.get("naniteUnknownComponentCount", 0))
    main_pass = (s.get("renderInMainPassTrueCount", 0)
                 + s.get("renderInMainPassFalseCount", 0)
                 + s.get("renderInMainPassUnknownCount", 0))
    depth_pass = (s.get("renderInDepthPassTrueCount", 0)
                  + s.get("renderInDepthPassFalseCount", 0)
                  + s.get("renderInDepthPassUnknownCount", 0))
    return {
        # The loader already enforced schemaVersion == 2 and bSuccess ==
        # true (fatal), so a report reaching this point has a valid source.
        "sourceSchemaValid": True,
        "categoryInvariantPassed": categories == mesh,
        "naniteInvariantPassed": nanite == mesh,
        "mainPassInvariantPassed": main_pass == mesh,
        "depthPassInvariantPassed": depth_pass == mesh,
        "componentScanInvariantPassed": basepass.get("componentsScanned") == mesh,
        "requiredBucketsPresent": buckets_present,
        "basePassPassEvidenceFound": basepass_evidence.get("available", False),
        "sceneLevelMatch": alignment.get("levelMatch") is True,
    }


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


def check_forbidden_language(report):
    """Case-insensitive substring scan of the builder-generated
    user-consumable sections against FORBIDDEN_LANGUAGE.
    analysisConstraints.forbiddenLanguage itself is excluded so the
    phrase list cannot self-match. Returns [(phrase, path), ...]."""
    collected = []
    collect_strings(
        report.get("basePassStructuralEvidence", {}).get("semantics", []),
        "basePassStructuralEvidence.semantics", collected)
    collect_strings(
        report.get("adjacentPassContext", {}).get("semantics", []),
        "adjacentPassContext.semantics", collected)
    collect_strings(
        report.get("basePassFactors", {}),
        "basePassFactors", collected)
    collect_strings(
        report.get("bucketSemantics", {}),
        "bucketSemantics", collected)
    collect_strings(
        report.get("diagnosticCandidates", []),
        "diagnosticCandidates", collected)

    hits = []
    for path, text in collected:
        lower = text.lower()
        for phrase in FORBIDDEN_LANGUAGE:
            if phrase.lower() in lower:
                hits.append((phrase, path))
    return hits


def check_gpu_timing_guardrail(report):
    """The builder never derives ms from draw/raw workload. When the
    source status says timing is unavailable, every timing field in the
    report must be null/false; when the source says timing is available,
    any non-null gpuTimeMs is still a contradiction because this builder
    never fabricates one. Returns (passed, problems)."""
    problems = []

    def check_entry(label, entry):
        if entry.get("gpuTimeMs") is not None:
            problems.append("%s.gpuTimeMs is not null" % label)
        if entry.get("timingAvailable"):
            problems.append("%s.timingAvailable is true" % label)

    check_entry("basePassStructuralEvidence",
                report.get("basePassStructuralEvidence", {}))
    for pass_name in ADJACENT_PASS_KEYS:
        check_entry(
            "adjacentPassContext.%s" % pass_name,
            report.get("adjacentPassContext", {}).get(pass_name, {}))
    return (not problems), problems


def check_population_scope(report):
    """featurePopulationScope must be the canonical all-scanned-scope
    string; every countAvailable factor must carry that countScope;
    sampled factors must carry count == null (bucket length is never
    used as a population count). Returns [problems]."""
    problems = []
    scope = report.get("uePopulation", {}).get(
        "materialFeaturePopulations", {}).get("featurePopulationScope")
    if scope != FEATURE_POPULATION_SCOPE:
        problems.append(
            "uePopulation.materialFeaturePopulations.featurePopulationScope "
            "= %r" % (scope,))
    for name, factor in report.get("basePassFactors", {}).items():
        if factor.get("countAvailable"):
            if factor.get("countScope") != FEATURE_POPULATION_SCOPE:
                problems.append(
                    "basePassFactors.%s countScope = %r"
                    % (name, factor.get("countScope")))
        else:
            if factor.get("count") is not None:
                problems.append(
                    "basePassFactors.%s count is not null" % name)
    return problems


def finalize_report_validation(report, warnings):
    """Phase-2 validation over the complete report. Guardrail failures
    are non-fatal: validation.xxx is set false and a builder warning is
    appended; the report is still emitted. Only the source schemaVersion
    check stays fatal (in the loader)."""
    validation = report["validation"]

    # A. Attribution guardrail: both status and sceneStateAlignment must
    #    disable direct object attribution.
    validation["directObjectAttributionDisabled"] = (
        report["status"].get("directObjectAttributionAllowed") is False
        and report["sceneStateAlignment"].get(
            "directObjectAttributionAllowed") is False)
    if not validation["directObjectAttributionDisabled"]:
        warnings.append(builder_warning(
            "BASEPASS_GUARDRAIL_FAILED",
            "directObjectAttribution guardrail: attribution is not "
            "disabled in status or sceneStateAlignment"))

    # B. Timing guardrail: no fabricated ms anywhere; no timing fields
    #    contradicting the source gpuTimingAvailable state.
    passed, problems = check_gpu_timing_guardrail(report)
    validation["gpuTimingGuardrailPassed"] = passed
    for detail in problems:
        warnings.append(builder_warning(
            "BASEPASS_GUARDRAIL_FAILED",
            "gpuTiming guardrail: %s" % detail))

    # C. Population scope guardrail.
    scope_problems = check_population_scope(report)
    validation["populationScopeGuardrailPassed"] = not scope_problems
    for detail in scope_problems:
        warnings.append(builder_warning(
            "BASEPASS_GUARDRAIL_FAILED",
            "populationScope guardrail: %s" % detail))

    # D. Forbidden causal language guardrail.
    hits = check_forbidden_language(report)
    validation["noForbiddenCausalClaims"] = not hits
    for phrase, path in hits:
        warnings.append(builder_warning(
            "BASEPASS_FORBIDDEN_CAUSAL_LANGUAGE",
            "phrase %r found in %s" % (phrase, path)))

    return validation


def check_source_invariants(basepass, warnings):
    """Full-scan invariants of the source summary. Failures are
    non-fatal and reported as BASEPASS_SOURCE_INVARIANT_FAILED."""
    s = basepass.get("summary", {})
    mesh = s.get("meshComponentCount", 0)
    categories = (
        s.get("landscapeGrassComponentCount", 0)
        + s.get("foliageComponentCount", 0)
        + s.get("pcgProceduralIsmComponentCount", 0)
        + s.get("hismComponentCount", 0)
        + s.get("ismComponentCount", 0)
        + s.get("skeletalMeshComponentCount", 0)
        + s.get("staticMeshComponentCount", 0)
        + s.get("otherMeshComponentCount", 0))
    if categories != mesh:
        warnings.append(builder_warning(
            "BASEPASS_SOURCE_INVARIANT_FAILED",
            "category sum %d != meshComponentCount %d" % (categories, mesh)))
    nanite = (s.get("naniteConfiguredComponentCount", 0)
              + s.get("nonNaniteConfiguredComponentCount", 0)
              + s.get("naniteUnknownComponentCount", 0))
    if nanite != mesh:
        warnings.append(builder_warning(
            "BASEPASS_SOURCE_INVARIANT_FAILED",
            "nanite tri-state sum %d != meshComponentCount %d" % (nanite, mesh)))
    main_pass = (s.get("renderInMainPassTrueCount", 0)
                 + s.get("renderInMainPassFalseCount", 0)
                 + s.get("renderInMainPassUnknownCount", 0))
    if main_pass != mesh:
        warnings.append(builder_warning(
            "BASEPASS_SOURCE_INVARIANT_FAILED",
            "renderInMainPass tri-state sum %d != meshComponentCount %d"
            % (main_pass, mesh)))
    depth_pass = (s.get("renderInDepthPassTrueCount", 0)
                  + s.get("renderInDepthPassFalseCount", 0)
                  + s.get("renderInDepthPassUnknownCount", 0))
    if depth_pass != mesh:
        warnings.append(builder_warning(
            "BASEPASS_SOURCE_INVARIANT_FAILED",
            "renderInDepthPass tri-state sum %d != meshComponentCount %d"
            % (depth_pass, mesh)))
    if basepass.get("componentsScanned") != mesh:
        warnings.append(builder_warning(
            "BASEPASS_SOURCE_INVARIANT_FAILED",
            "componentsScanned %r != meshComponentCount %d"
            % (basepass.get("componentsScanned"), mesh)))


def validate_bucket_refs(report, warnings):
    """Every bucketRef emitted by this builder must point at an existing
    candidateBuckets key."""
    buckets = report.get("candidateBuckets", {})
    for name, factor in report.get("basePassFactors", {}).items():
        ref = factor.get("bucketRef")
        if ref is not None and ref not in buckets:
            warnings.append(builder_warning(
                "BASEPASS_BUCKET_REF_INVALID",
                "basePassFactors.%s references unknown bucket %r" % (name, ref)))
            factor["bucketRef"] = None
    for candidate in report.get("diagnosticCandidates", []):
        for fact in candidate.get("facts", []):
            ref = fact.get("bucketRef")
            if ref is not None and ref not in buckets:
                warnings.append(builder_warning(
                    "BASEPASS_BUCKET_REF_INVALID",
                    "%s references unknown bucket %r" % (candidate.get("id"), ref)))
                fact["bucketRef"] = None


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def print_summary(out_path, report):
    status = report["status"]
    align = report["sceneStateAlignment"]
    evidence = report["basePassStructuralEvidence"]
    adjacent = report["adjacentPassContext"]
    pop = report["uePopulation"]
    validation = report["validation"]

    def fmt(value):
        return "None" if value is None else str(value)

    print("BasePass report written to: %s" % out_path)
    print()
    print("Status:")
    print("  basePassSummaryAvailable: %s" % fmt(status["basePassSummaryAvailable"]))
    print("  performanceReportAvailable: %s" % fmt(status["performanceReportAvailable"]))
    print("  basePassStructuralEvidenceAvailable: %s"
          % fmt(status["basePassStructuralEvidenceAvailable"]))
    print("  gpuTimingAvailable: %s" % fmt(status["gpuTimingAvailable"]))
    print()
    print("Scene state alignment:")
    print("  Level match: %s" % fmt(align["levelMatch"]))
    print("  Status: %s" % fmt(align["alignmentStatus"]))
    print("  Verified: %s" % fmt(status["sceneStateAlignmentVerified"]))
    print()
    print("BasePass structural evidence:")
    print("  Available: %s" % fmt(evidence["available"]))
    if evidence["available"]:
        print("  metricFamily: %s" % fmt(evidence["metricFamily"]))
        print("  drawCount: %s" % fmt(evidence["drawCount"]))
        print("  sumNumIndicesRaw: %s" % fmt(evidence["sumNumIndicesRaw"]))
        print("  rawElementInstanceWork: %s" % fmt(evidence["rawElementInstanceWork"]))
        print("  executionEventId: %s" % fmt(evidence["executionEventId"]))
    print("  gpuTimeMs: %s (timingAvailable: %s)"
          % (fmt(evidence.get("gpuTimeMs")), fmt(evidence.get("timingAvailable"))))
    print()
    print("Adjacent pass context:")
    for pass_name in ADJACENT_PASS_KEYS:
        entry = adjacent[pass_name]
        print("  %s available: %s" % (pass_name, fmt(entry["available"])))
    print()
    print("UE population:")
    print("  meshComponentCount: %d" % pop["meshComponentCount"])
    print("  categories: %s" % json.dumps(pop["categories"], ensure_ascii=False))
    print("  configuredMainPassCandidateCount: %d"
          % pop["configuredMainPassCandidateCount"])
    print("  nanite: %s" % json.dumps(pop["nanitePopulation"], ensure_ascii=False))
    print("  materialFeaturePopulations: %s"
          % json.dumps({k: v for k, v in pop["materialFeaturePopulations"].items()
                        if not isinstance(v, str)}, ensure_ascii=False))
    print("  uniqueMeshCount: %d" % pop["uniqueMeshCount"])
    print("  uniqueMaterialCount: %d" % pop["uniqueMaterialCount"])
    print("  shadowCastingComponentCount: %d" % pop["shadowCastingComponentCount"])
    print("  instances: %s" % json.dumps(
        {k: v for k, v in pop["instances"].items() if not isinstance(v, str)},
        ensure_ascii=False))
    print()
    print("Candidate buckets: %d" % len(report["candidateBuckets"]))
    print("BasePass factors: %d" % len(report["basePassFactors"]))
    print("Diagnostic candidates: %d" % len(report["diagnosticCandidates"]))
    print("Analysis constraints: %d" % len(report["analysisConstraints"]["rules"]))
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
        "basepass_summary": os.path.join(saved, "basepass_render_summary.json"),
        "performance_report": os.path.join(saved, "performance_report.json"),
        "output": os.path.join(saved, "basepass_report.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="Merge UE BasePass configuration facts with RenderDoc "
                    "scene-level BasePass structural evidence into a compact "
                    "basepass_report.json.")
    parser.add_argument("--basepass-summary",
                        default=defaults["basepass_summary"],
                        help="Path to GetBasePassRenderSummary JSON "
                             "(MCP envelope or unwrapped). "
                             "Default: %s" % defaults["basepass_summary"])
    parser.add_argument("--performance-report",
                        default=defaults["performance_report"],
                        help="Path to performance_report.json. "
                             "Default: %s" % defaults["performance_report"])
    parser.add_argument("--output",
                        default=defaults["output"],
                        help="Output path for basepass_report.json. "
                             "Default: %s" % defaults["output"])
    args = parser.parse_args()

    basepass = load_basepass_summary(args.basepass_summary)
    perf = load_performance_report(args.performance_report)
    perf_available = perf is not None

    # Inherited from performance_report.status.gpuTimingAvailable; never
    # self-judged, never inferred from draw/raw workload.
    gpu_timing = bool(perf.get("status", {}).get("gpuTimingAvailable", False)) \
        if perf_available else False

    builder_warnings = []

    basepass_evidence = build_basepass_structural_evidence(perf, builder_warnings)
    adjacent = build_adjacent_pass_context(perf, builder_warnings)
    alignment = build_scene_state_alignment(basepass, perf, builder_warnings)
    candidate_buckets = build_candidate_buckets(basepass, builder_warnings)
    check_source_invariants(basepass, builder_warnings)

    source_buckets = basepass.get("candidateBuckets", {})
    buckets_present = all(key in source_buckets for key in BUCKET_KEYS)

    report = {
        "schemaVersion": 1,
        "reportType": "basepass",
        "status": build_status(basepass, perf_available,
                               basepass_evidence.get("available", False),
                               gpu_timing),
        "context": build_context(basepass, perf),
        "sceneStateAlignment": alignment,
        "basePassStructuralEvidence": basepass_evidence,
        "adjacentPassContext": adjacent,
        "uePopulation": build_ue_population(basepass),
        "basePassFactors": build_basepass_factors(basepass),
        "candidateBuckets": candidate_buckets,
        "bucketSemantics": BUCKET_SEMANTICS,
        "diagnosticCandidates": build_diagnostic_candidates(
            basepass, basepass_evidence, perf),
        "analysisConstraints": {
            "rules": ANALYSIS_CONSTRAINTS,
            "requiredLanguage": REQUIRED_LANGUAGE,
            "forbiddenLanguage": FORBIDDEN_LANGUAGE,
        },
        "validation": build_source_validation(
            basepass, basepass_evidence, alignment, buckets_present),
        # Source warnings copied verbatim (BASEPASS_MESH_QUERY_FAILED ...).
        "sourceWarnings": basepass.get("warnings", []),
        "builderWarnings": builder_warnings,
        "provenance": build_provenance(args, basepass, perf),
    }
    # Run the bucket-reference self-check, then the phase-2 guardrail
    # validation over the complete report, then refresh the warning list
    # so the final output includes everything.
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
