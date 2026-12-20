#!/usr/bin/env python3
r"""build_foliage_report.py - Deterministic Foliage Report Builder.

Merges UE Foliage / Grass / PCG deterministic facts
(GetFoliageRenderSummary output) with the RenderDoc scene-pass structural
evidence already present in performance_report.json into a compact,
machine-readable foliage_report.json.

This builder is deterministic and only:
  - normalizes inputs
  - compresses current UE foliage facts
  - merges RenderDoc scene-pass structural context
  - annotates scene-state alignment
  - organizes candidate populations
  - runs data-quality checks
  - emits analysis constraints

It does NOT:
  - call MCP tools or rescan UE
  - traverse RenderDoc or recompute workload
  - claim GPU bottlenecks or confirmed overdraw / LOD / culling errors
  - claim WPO / VSM invalidation has happened
  - pseudo-correlate a foliage component with a RenderDoc draw
  - estimate optimization gains
  - do free-form root-cause inference

Usage:
  python Tools\TAAgent\build_foliage_report.py ^
      --foliage-summary Saved\TAAgent\foliage_render_summary.json ^
      --performance-report Saved\TAAgent\performance_report.json ^
      --out Saved\TAAgent\foliage_report.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# The 9 deterministic candidate buckets emitted by the UE tool.
BUCKET_KEYS = [
    "topByInstanceCount",
    "topByLOD0TriangleCount",
    "maskedComponents",
    "twoSidedComponents",
    "wpoComponents",
    "maskedTwoSidedWpoComponents",
    "shadowCasters",
    "nonNaniteComponents",
    "noFiniteCullDistance",
]

# Essential per-bucket-entry fields only. No full LOD array, no meshPath,
# no materials array, no parent chain.
COMPACT_BUCKET_ENTRY_FIELDS = [
    "actorLabel",
    "componentName",
    "sourceCategory",
    "instanceComponentType",
    "meshName",
    "mobility",
    "castShadow",
    "instanceRankingValue",
    "instanceRankingSource",
    "naniteConfigured",
    "lod0TriangleCount",
    "finiteEndCullDistance",
    "endCullDistanceMeters",
    "materialFeatures",
]

MAX_BUCKET_ENTRIES = 10

# The four RenderDoc passes foliage V1 focuses on.
RENDERDOC_PASS_KEYS = ["prePass", "basePass", "velocity", "vsmNonNanite"]

# Actual performance_report structural finding fields, per metric family.
# Read from the real schema - never guessed.
DRAW_PASS_FIELDS = [
    "metricFamily",
    "drawCount",
    "sumNumIndicesRaw",
    "rawElementInstanceWork",
    "executionEventId",
]
MIXED_PASS_FIELDS = [
    "metricFamily",
    "drawCount",
    "dispatchCount",
    "rawElementInstanceWork",
    "executionEventId",
]

# performance_report diagnostic candidate ids whose severityHint can be
# inherited as priorityHint. prePass has no matching candidate in the
# current performance_report, so its priorityHint stays null.
PERF_CANDIDATE_ID_BY_PASS = {
    "prePass": "draw_structural_prePass",
    "basePass": "draw_structural_basePass",
    "velocity": "draw_structural_velocity",
    "vsmNonNanite": "mixed_workload_vsmNonNanite",
}

SCENE_STATE_ALIGNMENT_REASON = (
    "The UE foliage summary is a loaded-scene snapshot and no shared "
    "capture/streaming-state identity proves that it matches the RenderDoc "
    "capture exactly."
)

PASS_SEMANTICS = (
    "PrePass, BasePass, Velocity and VSM Non-Nanite data are captured-scene "
    "pass-level structural evidence, not foliage-only workload. "
    "BasePass has scene-level structural workload that is relevant to "
    "investigate when a large categorized instancing population with "
    "Masked/Two-Sided features is also present, but direct foliage or PCG "
    "attribution is unavailable."
)

VSM_NANITE_OMITTED_NOTE = (
    "vsmNanite is omitted from foliage V1 renderdocContext. Nanite compute "
    "passes are retained in performance_report.json as scene-level context "
    "only; no foliage correlation is established."
)

FOLIAGE_SUMMARY_MTIME_NOTE = (
    "foliageSummaryFileMtimeUTC is the input file's modification time, "
    "not an engine capture timestamp."
)

BUCKET_REF_SEMANTICS = (
    "References a key under candidateBuckets. Component detail is stored "
    "only in that bucket to avoid duplicated diagnostic context."
)

BUCKETS_SEMANTICS = (
    "candidateBuckets are truncated representative bucket entries "
    "(up to 10 per bucket, preserved in source order). They must not be "
    "used to infer exact population proportions."
)

CONFIRMED_FOLIAGE_SEMANTICS = (
    "confirmedFoliageComponentCount = landscapeGrassComponentCount + "
    "foliageInstancedComponentCount. PCGProceduralISM is excluded: the "
    "category does not prove every component is vegetation."
)

PCG_POPULATION_SEMANTICS = (
    "PCGProceduralISM is retained as a procedural investigation population. "
    "The category does not prove every PCG component is vegetation, even "
    "when its mesh name looks like grass."
)

INSTANCE_FAMILIES_SEMANTICS = (
    "totalLogicalInstances, totalRenderInstances and "
    "totalProceduralInstances use different counting semantics and must "
    "not be summed into one total instance count."
)

CULL_POPULATION_SEMANTICS = (
    "0 / disabled cull configuration does not equal infinite current-frame "
    "visibility and does not prove high GPU cost."
)

CATEGORIZED_FEATURE_POPULATIONS_SEMANTICS = (
    "Masked, Two-Sided, WPO, shadow-caster, non-Nanite and cull-distance "
    "counts are measured across all categorized components, including "
    "PCGProceduralISM. They must not be described as confirmed foliage-only "
    "counts."
)

# Fixed analysis constraints: the mandated no-pseudo-correlation strings,
# streaming/freshness guardrails, and per-configuration limits.
ANALYSIS_CONSTRAINTS = [
    "UE foliage population facts are loaded-scene facts, not current-frame visible instance counts.",
    "LandscapeGrass loaded-scene counts are streaming-sensitive and may change between scans.",
    "Cross-run population comparisons require fixed camera and streaming conditions.",
    "Do not compare current UE foliage population counts numerically against older RenderDoc or Shadow snapshots as if they were captured simultaneously.",
    "UE foliage facts and RenderDoc pass facts may come from different loaded-scene or streaming states.",
    "No direct foliage-component-to-RenderDoc draw correlation is available in this report.",
    "PrePass, BasePass, Velocity and VSM Non-Nanite data are scene-level structural evidence, not foliage-only workload.",
    "Masked configuration does not prove high overdraw or GPU cost.",
    "Two-Sided configuration does not prove doubled rendering cost.",
    "WPO configuration does not prove high vertex cost or VSM invalidation.",
    "LOD0 triangle count is an asset-level fact and must not be treated as submitted, rasterized or shaded triangles.",
    "Instance ranking values are structural scene facts and not current-frame visible instance counts.",
    "No finite end cull distance does not by itself prove poor culling or high GPU cost.",
    "NaniteConfigured=false is a configuration fact and does not mean Nanite is unsupported.",
    "Feature-population counts span all categorized components, including PCGProceduralISM, and must not be described as confirmed foliage-only counts.",
    "PCGProceduralISM classification does not prove every PCG component is vegetation.",
    "Draw and compute metric families must not be combined into one score.",
]

REQUIRED_LANGUAGE = [
    "candidate",
    "structural evidence",
    "potential",
    "requires timing validation",
    "requires object correlation",
    "streaming state unverified",
]

FORBIDDEN_LANGUAGE = [
    "confirmed foliage bottleneck",
    "confirmed overdraw bottleneck",
    "this foliage component caused BasePass",
    "this foliage component caused Velocity",
    "GPU cost is X ms",
    "LOD is definitely wrong",
    "culling is definitely bad",
    "WPO caused VSM invalidation",
]


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_json_file(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def load_foliage_summary(path):
    """Load the UE foliage summary. Accepts both the raw MCP envelope
    {"returnValue": {...}} and an already-unwrapped JSON object.
    Fatal on missing or invalid input."""
    if not os.path.isfile(path):
        print("ERROR [FOLIAGE_SUMMARY_INPUT_MISSING]: foliage summary file not found: %s" % path)
        sys.exit(1)
    try:
        data = load_json_file(path)
    except Exception as exc:  # noqa: BLE001 - report a clean fatal error
        print("ERROR [FOLIAGE_SUMMARY_INPUT_MISSING]: cannot parse %s: %s" % (path, exc))
        sys.exit(1)
    # Auto-detect the MCP envelope.
    if isinstance(data, dict) and isinstance(data.get("returnValue"), dict):
        data = data["returnValue"]
    if not isinstance(data, dict):
        print("ERROR [FOLIAGE_SUMMARY_INPUT_MISSING]: root of %s is not a JSON object" % path)
        sys.exit(1)
    return data


def load_performance_report(path):
    """Load the performance report. Non-fatal: returns None when missing
    or unparseable so the builder can still emit partial foliage facts."""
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
    """Keep only the whitelisted fields of a bucket entry. The whitelist is
    the full bucket-entry schema minus actorClass / componentClass; it never
    carries full LOD arrays, meshPath, materials or parent chains."""
    return {key: entry[key] for key in COMPACT_BUCKET_ENTRY_FIELDS if key in entry}


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_source(args, perf):
    source = {
        "foliageSummaryFile": args.foliage_summary,
        "performanceReportFile": args.performance_report,
        "generatedAtUTC": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
    }
    try:
        mtime = os.path.getmtime(args.foliage_summary)
        source["foliageSummaryFileMtimeUTC"] = datetime.fromtimestamp(
            mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    except OSError:
        pass
    # Label the mtime explicitly: file modification time, not an engine
    # capture timestamp. No invented capture ID, no invented UE scan time.
    source["foliageSummaryTimestampNote"] = FOLIAGE_SUMMARY_MTIME_NOTE
    # Keep the performance report's own source when present.
    if perf is not None and isinstance(perf.get("source"), dict):
        source["provenance"] = {"performanceReport": perf["source"]}
    return source


def build_status(foliage, perf_available, gpu_timing):
    context = foliage.get("context", {})
    return {
        "foliageSummaryAvailable": True,
        "performanceReportAvailable": perf_available,
        # Inherited verbatim from performance_report.status.gpuTimingAvailable.
        "gpuTimingAvailable": gpu_timing,
        "naniteEnabled": context.get("naniteEnabled"),
        "virtualShadowMapsEnabled": context.get("virtualShadowMapsEnabled"),
        "componentDetailsTruncated": bool(foliage.get("componentDetailsTruncated", False)),
        "candidateBucketsTruncated": bool(foliage.get("candidateBucketsTruncated", False)),
        # Fixed false: no shared capture / streaming-state identity exists.
        "sceneStateAlignmentVerified": False,
        "foliageSummarySchemaVersion": foliage.get("schemaVersion"),
    }


def build_scene(foliage):
    context = foliage.get("context", {})
    return {
        "levelPackage": context.get("levelPackage"),
        "worldName": context.get("worldName"),
        "featureLevel": context.get("featureLevel"),
        "shaderPlatform": context.get("shaderPlatform"),
        "naniteEnabled": context.get("naniteEnabled"),
        "virtualShadowMapsEnabled": context.get("virtualShadowMapsEnabled"),
    }


def build_scene_state_alignment(foliage, perf, warnings):
    foliage_level = foliage.get("context", {}).get("levelPackage")
    perf_level = None
    if perf is not None:
        perf_level = perf.get("sceneOverview", {}).get("levelPackage")

    if perf_level is None or foliage_level is None:
        level_match = None
        status = "unknown"
    elif foliage_level == perf_level:
        # Same levelPackage only ever means "same level, state unverified".
        # Never "aligned", never "same capture", never "same population".
        level_match = True
        status = "same_level_scene_state_unverified"
    else:
        level_match = False
        status = "level_mismatch"
        warnings.append(builder_warning(
            "FOLIAGE_LEVEL_MISMATCH",
            "foliage summary levelPackage %r != performance report levelPackage %r"
            % (foliage_level, perf_level)))
    return {
        "levelMatch": level_match,
        "alignmentStatus": status,
        "directObjectAttributionAllowed": False,
        "reason": SCENE_STATE_ALIGNMENT_REASON,
    }


def build_population(foliage):
    s = foliage.get("summary", {})
    grass = s.get("landscapeGrassComponentCount", 0)
    instanced = s.get("foliageInstancedComponentCount", 0)
    return {
        # categorizedComponentCount is the UE tool's foliageComponentCount:
        # the three categorized component classes (LandscapeGrass / Foliage /
        # PCGProceduralISM). It is NOT all confirmed vegetation.
        "categorizedComponentCount": s.get("foliageComponentCount", 0),
        "confirmedFoliageComponentCount": grass + instanced,
        "landscapeGrassComponentCount": grass,
        "foliageInstancedComponentCount": instanced,
        # PCGProceduralISM kept separate: procedural investigation
        # population, not claimed as vegetation.
        "pcgProceduralISMComponentCount": s.get("pcgProceduralIsmComponentCount", 0),
        "instanceTypes": {
            "ism": s.get("ismComponentCount", 0),
            "hism": s.get("hismComponentCount", 0),
            "other": s.get("otherInstanceComponentCount", 0),
        },
        # Scan background fact only; not part of the foliage population.
        "uncategorizedISMFamilyComponentCount": s.get("uncategorizedISMFamilyComponentCount", 0),
        "uniqueMeshCount": s.get("uniqueMeshCount", 0),
        # Different counting semantics - never summed into one total.
        "totalLogicalInstances": s.get("totalLogicalInstances", 0),
        "totalRenderInstances": s.get("totalRenderInstances", 0),
        "totalProceduralInstances": s.get("totalProceduralInstances", 0),
        "shadowCastingComponentCount": s.get("shadowCastingComponentCount", 0),
        "naniteConfiguredComponentCount": s.get("naniteConfiguredComponentCount", 0),
        "nonNaniteConfiguredComponentCount": s.get("nonNaniteConfiguredComponentCount", 0),
        "maskedComponentCount": s.get("maskedComponentCount", 0),
        "twoSidedComponentCount": s.get("twoSidedComponentCount", 0),
        "wpoComponentCount": s.get("wpoComponentCount", 0),
        "maskedTwoSidedWpoComponentCount": s.get("maskedTwoSidedWpoComponentCount", 0),
        "componentsWithFiniteCullDistance": s.get("componentsWithFiniteCullDistance", 0),
        "componentsWithoutFiniteCullDistance": s.get("componentsWithoutFiniteCullDistance", 0),
    }


def build_candidate_buckets(foliage):
    buckets = foliage.get("candidateBuckets", {})
    return {
        key: [compact_bucket_entry(entry)
              for entry in buckets.get(key, [])[:MAX_BUCKET_ENTRIES]]
        for key in BUCKET_KEYS
    }


def build_renderdoc_context(perf, warnings):
    """Copy existing pass facts from performance_report only - never
    recompute workload, never re-traverse RenderDoc. Missing passes are
    marked available=false with FOLIAGE_PASS_DATA_MISSING."""
    findings = {"draw": {}, "mixed": {}}
    if perf is not None:
        for family in ("draw", "mixed"):
            for entry in perf.get("structuralFindings", {}).get(family, []):
                pass_name = entry.get("pass")
                if pass_name:
                    findings[family][pass_name] = entry

    context = {}
    for pass_name in RENDERDOC_PASS_KEYS:
        family = "mixed" if pass_name == "vsmNonNanite" else "draw"
        entry = findings[family].get(pass_name)
        if entry is None:
            if perf is None:
                detail = "%s: performance report unavailable" % pass_name
            else:
                detail = ("%s: no %s structural finding in performance report"
                          % (pass_name, family))
            warnings.append(builder_warning("FOLIAGE_PASS_DATA_MISSING", detail))
            context[pass_name] = {"available": False}
            continue
        fields = MIXED_PASS_FIELDS if family == "mixed" else DRAW_PASS_FIELDS
        context[pass_name] = {"available": True}
        for field in fields:
            if field in entry:
                context[pass_name][field] = entry[field]
    context["passSemantics"] = PASS_SEMANTICS
    context["omittedPasses"] = {"vsmNanite": VSM_NANITE_OMITTED_NOTE}
    return context


def build_foliage_factors(foliage):
    s = foliage.get("summary", {})
    # Candidate detail lives only in candidateBuckets; factors reference
    # their bucket instead of copying examples. Every factor is explicitly
    # named "categorized": these counts span all categorized components,
    # including PCGProceduralISM, and are not confirmed foliage-only.
    return {
        "categorizedHighInstancePopulation": {"bucketRef": "topByInstanceCount"},
        "categorizedLOD0GeometryPopulation": {"bucketRef": "topByLOD0TriangleCount"},
        "categorizedMaskedPopulation": {"count": s.get("maskedComponentCount", 0),
                                        "bucketRef": "maskedComponents"},
        "categorizedTwoSidedPopulation": {"count": s.get("twoSidedComponentCount", 0),
                                          "bucketRef": "twoSidedComponents"},
        "categorizedWPOPopulation": {"count": s.get("wpoComponentCount", 0),
                                     "bucketRef": "wpoComponents"},
        "categorizedMaskedTwoSidedWpoPopulation": {"count": s.get("maskedTwoSidedWpoComponentCount", 0),
                                                   "bucketRef": "maskedTwoSidedWpoComponents"},
        "categorizedShadowCasterPopulation": {"count": s.get("shadowCastingComponentCount", 0),
                                              "bucketRef": "shadowCasters"},
        "categorizedNonNanitePopulation": {"count": s.get("nonNaniteConfiguredComponentCount", 0),
                                           "bucketRef": "nonNaniteComponents"},
        "categorizedNoFiniteCullDistancePopulation": {"count": s.get("componentsWithoutFiniteCullDistance", 0),
                                                      "bucketRef": "noFiniteCullDistance"},
    }


def build_diagnostic_candidates(foliage, rd_context, perf):
    def severity_hint(candidate_id):
        if perf is None:
            return None
        for entry in perf.get("diagnosticCandidates", []):
            if entry.get("id") == candidate_id:
                return entry.get("severityHint")
        return None

    def structural_candidate(candidate_id, category, rd_entry, perf_id, fields):
        if not rd_entry.get("available", False):
            return None
        return {
            "id": candidate_id,
            "category": category,
            # Inherited from the matching performance_report diagnostic
            # candidate; null when no matching candidate exists.
            "priorityHint": severity_hint(perf_id),
            "confidence": "scene_structural",
            "facts": [{key: rd_entry[key] for key in fields if key in rd_entry}],
            "requiresTimingValidation": True,
            "requiresObjectCorrelation": True,
        }

    def population_candidate(candidate_id, category, facts,
                             confidence="configuration_population"):
        # Configuration populations get no priority: a high count does not
        # prove cost. Rule Engine / Budget are not implemented yet.
        return {
            "id": candidate_id,
            "category": category,
            "priorityHint": None,
            "confidence": confidence,
            "facts": facts,
            "requiresTimingValidation": True,
        }

    candidates = []
    structural_specs = [
        ("foliage_scene_basepass_structural_context",
         "scene_basepass_structural_context",
         rd_context["basePass"], "basePass", DRAW_PASS_FIELDS),
        ("foliage_scene_velocity_structural_context",
         "scene_velocity_structural_context",
         rd_context["velocity"], "velocity", DRAW_PASS_FIELDS),
        ("foliage_scene_prepass_structural_context",
         "scene_prepass_structural_context",
         rd_context["prePass"], "prePass", DRAW_PASS_FIELDS),
        ("foliage_scene_vsm_nonnanite_structural_context",
         "scene_vsm_nonnanite_structural_context",
         rd_context["vsmNonNanite"], "vsmNonNanite", MIXED_PASS_FIELDS),
    ]
    for candidate_id, category, rd_entry, pass_name, fields in structural_specs:
        candidate = structural_candidate(
            candidate_id, category, rd_entry,
            PERF_CANDIDATE_ID_BY_PASS[pass_name], fields)
        if candidate is not None:
            candidates.append(candidate)

    s = foliage.get("summary", {})
    # Population candidates are explicitly "categorized": the counts span
    # all categorized components, including PCGProceduralISM, and are not
    # confirmed foliage-only counts.
    population_specs = [
        ("categorized_masked_population", "categorized_masked_population",
         [{"count": s.get("maskedComponentCount", 0),
           "bucketRef": "maskedComponents"}]),
        ("categorized_wpo_population", "categorized_wpo_population",
         [{"count": s.get("wpoComponentCount", 0),
           "bucketRef": "wpoComponents"}]),
        ("categorized_shadow_caster_population", "categorized_shadow_caster_population",
         [{"count": s.get("shadowCastingComponentCount", 0),
           "bucketRef": "shadowCasters"}]),
        ("categorized_no_finite_cull_population", "categorized_no_finite_cull_population",
         [{"count": s.get("componentsWithoutFiniteCullDistance", 0),
           "bucketRef": "noFiniteCullDistance"}]),
        ("categorized_high_instance_population", "categorized_high_instance_population",
         [{"bucketRef": "topByInstanceCount"}]),
    ]
    for candidate_id, category, facts in population_specs:
        candidates.append(population_candidate(candidate_id, category, facts))

    # PCG population: procedural investigation confidence, never
    # "foliage_confirmed" - the category does not prove vegetation. The id
    # carries no foliage prefix so it is not implied to be vegetation.
    candidates.append(population_candidate(
        "pcg_procedural_instancing_population", "pcg_procedural_population",
        [{"componentCount": s.get("pcgProceduralIsmComponentCount", 0),
          "totalProceduralInstances": s.get("totalProceduralInstances", 0)}],
        confidence="procedural_instancing_population"))

    return candidates


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_consistency(foliage, warnings):
    s = foliage.get("summary", {})
    total = s.get("foliageComponentCount", 0)
    grass = s.get("landscapeGrassComponentCount", 0)
    instanced = s.get("foliageInstancedComponentCount", 0)
    pcg = s.get("pcgProceduralIsmComponentCount", 0)
    if grass + instanced + pcg != total:
        warnings.append(builder_warning(
            "FOLIAGE_REPORT_DATA_INCONSISTENCY",
            "landscapeGrass (%d) + foliageInstanced (%d) + pcgProceduralIsm (%d) "
            "!= foliageComponentCount (%d)" % (grass, instanced, pcg, total)))
    ism = s.get("ismComponentCount", 0)
    hism = s.get("hismComponentCount", 0)
    other = s.get("otherInstanceComponentCount", 0)
    if ism + hism + other != total:
        warnings.append(builder_warning(
            "FOLIAGE_REPORT_DATA_INCONSISTENCY",
            "ism (%d) + hism (%d) + other (%d) "
            "!= foliageComponentCount (%d)" % (ism, hism, other, total)))
    nanite = s.get("naniteConfiguredComponentCount", 0)
    non_nanite = s.get("nonNaniteConfiguredComponentCount", 0)
    if nanite + non_nanite != total:
        warnings.append(builder_warning(
            "FOLIAGE_REPORT_DATA_INCONSISTENCY",
            "naniteConfigured (%d) + nonNaniteConfigured (%d) "
            "!= foliageComponentCount (%d)" % (nanite, non_nanite, total)))
    # No shadowCasting + nonShadow check: the source has no explicit
    # non-shadow-casting count.


def validate_bucket_refs(report, warnings):
    """Every bucketRef emitted by this builder must point at an existing
    candidateBuckets key."""
    buckets = report.get("candidateBuckets", {})
    for population, factor in report.get("foliageFactors", {}).items():
        ref = factor.get("bucketRef")
        if ref is not None and ref not in buckets:
            warnings.append(builder_warning(
                "FOLIAGE_BUCKET_REF_INVALID",
                "foliageFactors.%s references unknown bucket %r" % (population, ref)))
            factor["bucketRef"] = None
    for candidate in report.get("diagnosticCandidates", []):
        for fact in candidate.get("facts", []):
            ref = fact.get("bucketRef")
            if ref is not None and ref not in buckets:
                warnings.append(builder_warning(
                    "FOLIAGE_BUCKET_REF_INVALID",
                    "%s references unknown bucket %r" % (candidate.get("id"), ref)))
                fact["bucketRef"] = None


def build_validation(foliage, builder_warnings):
    # Foliage summary warnings are inherited verbatim (e.g. the two
    # FOLIAGE_MESH_QUERY_FAILED null-mesh components and the
    # UNSUPPORTED_FOLIAGE_COMPONENT_TYPE scan-background note). They are
    # source warnings, distinct from builder warnings.
    source_warnings = foliage.get("warnings", [])
    return {
        "sourceWarnings": source_warnings,
        "builderWarnings": builder_warnings,
        "warningCount": len(source_warnings) + len(builder_warnings),
    }


# ---------------------------------------------------------------------------
# Semantics / constraints
# ---------------------------------------------------------------------------

def build_semantics(foliage, perf):
    source_semantics = foliage.get("semantics", {})
    semantics = {}
    # Pass through the UE tool's own fact semantics.
    for key in ("instanceCount", "naniteConfigured", "cullDistance", "lod",
                "materialFeatures", "bounds", "instanceRanking"):
        if key in source_semantics:
            semantics[key] = source_semantics[key]
    # The source says "Top 20 per bucket"; the report caps at 10, so the
    # buckets semantics is restated by the builder.
    semantics["buckets"] = BUCKETS_SEMANTICS
    semantics["bucketRef"] = BUCKET_REF_SEMANTICS
    semantics["confirmedFoliage"] = CONFIRMED_FOLIAGE_SEMANTICS
    semantics["categorizedFeaturePopulations"] = CATEGORIZED_FEATURE_POPULATIONS_SEMANTICS
    semantics["pcgPopulation"] = PCG_POPULATION_SEMANTICS
    semantics["instanceCountFamilies"] = INSTANCE_FAMILIES_SEMANTICS
    semantics["noFiniteCullDistancePopulation"] = CULL_POPULATION_SEMANTICS
    semantics["sceneStateAlignment"] = SCENE_STATE_ALIGNMENT_REASON
    if perf is not None and isinstance(perf.get("semantics"), dict):
        if "severityHint" in perf["semantics"]:
            semantics["severityHint"] = perf["semantics"]["severityHint"]
    return semantics


def build_analysis_constraints(gpu_timing):
    constraints = {
        "gpuTimingAvailable": gpu_timing,
        "rules": ANALYSIS_CONSTRAINTS,
    }
    if not gpu_timing:
        constraints["requiredLanguage"] = REQUIRED_LANGUAGE
        constraints["forbiddenLanguage"] = FORBIDDEN_LANGUAGE
    return constraints


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def print_summary(out_path, report):
    status = report["status"]
    align = report["sceneStateAlignment"]
    pop = report["population"]
    rd = report["renderdocContext"]
    validation = report["validation"]

    def fmt(value):
        return "None" if value is None else str(value)

    print("Foliage report written to: %s" % out_path)
    print()
    print("Scene state alignment:")
    print("  Level match: %s" % fmt(align["levelMatch"]))
    print("  Status: %s" % fmt(align["alignmentStatus"]))
    print("  Verified: %s" % fmt(status["sceneStateAlignmentVerified"]))
    print()
    print("Population:")
    print("  Categorized: %d" % pop["categorizedComponentCount"])
    print("  Confirmed foliage: %d" % pop["confirmedFoliageComponentCount"])
    print("  LandscapeGrass: %d" % pop["landscapeGrassComponentCount"])
    print("  Foliage: %d" % pop["foliageInstancedComponentCount"])
    print("  PCG Procedural: %d" % pop["pcgProceduralISMComponentCount"])
    print("  ISM: %d" % pop["instanceTypes"]["ism"])
    print("  HISM: %d" % pop["instanceTypes"]["hism"])
    print("  Other: %d" % pop["instanceTypes"]["other"])
    print("  Uncategorized ISM family: %d" % pop["uncategorizedISMFamilyComponentCount"])
    print("  Logical instances: %d" % pop["totalLogicalInstances"])
    print("  Render instances: %d" % pop["totalRenderInstances"])
    print("  Procedural instances: %d" % pop["totalProceduralInstances"])
    print("  Masked: %d" % pop["maskedComponentCount"])
    print("  Two-Sided: %d" % pop["twoSidedComponentCount"])
    print("  WPO: %d" % pop["wpoComponentCount"])
    print("  Shadow casters: %d" % pop["shadowCastingComponentCount"])
    print("  No finite cull: %d" % pop["componentsWithoutFiniteCullDistance"])
    print()
    print("RenderDoc:")
    print("  PrePass available: %s" % fmt(rd["prePass"]["available"]))
    print("  BasePass available: %s" % fmt(rd["basePass"]["available"]))
    print("  Velocity available: %s" % fmt(rd["velocity"]["available"]))
    print("  VSM Non-Nanite available: %s" % fmt(rd["vsmNonNanite"]["available"]))
    print()
    print("Diagnostic candidates: %d" % len(report["diagnosticCandidates"]))
    print("Source warnings: %d" % len(validation["sourceWarnings"]))
    print("Builder warnings: %d" % len(validation["builderWarnings"]))
    print("Validation warnings: %d" % validation["warningCount"])


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Merge UE foliage facts with RenderDoc scene-pass "
                    "structural evidence into a compact foliage_report.json.")
    parser.add_argument("--foliage-summary", required=True,
                        help="Path to GetFoliageRenderSummary JSON "
                             "(MCP envelope or unwrapped).")
    parser.add_argument("--performance-report", required=True,
                        help="Path to performance_report.json.")
    parser.add_argument("--out", required=True,
                        help="Output path for foliage_report.json.")
    args = parser.parse_args()

    foliage = load_foliage_summary(args.foliage_summary)
    perf = load_performance_report(args.performance_report)
    perf_available = perf is not None

    # Inherited from performance_report.status.gpuTimingAvailable; never
    # self-judged. Conservative false only when there is nothing to inherit.
    gpu_timing = bool(perf.get("status", {}).get("gpuTimingAvailable", False)) \
        if perf_available else False

    builder_warnings = []

    rd_context = build_renderdoc_context(perf, builder_warnings)
    validate_consistency(foliage, builder_warnings)

    report = {
        "schemaVersion": 2,
        "source": build_source(args, perf),
        "status": build_status(foliage, perf_available, gpu_timing),
        "scene": build_scene(foliage),
        "sceneStateAlignment": build_scene_state_alignment(
            foliage, perf, builder_warnings),
        "population": build_population(foliage),
        "candidateBuckets": build_candidate_buckets(foliage),
        "renderdocContext": rd_context,
        "foliageFactors": build_foliage_factors(foliage),
        "diagnosticCandidates": build_diagnostic_candidates(
            foliage, rd_context, perf),
        "validation": build_validation(foliage, builder_warnings),
        "semantics": build_semantics(foliage, perf),
        "analysisConstraints": build_analysis_constraints(gpu_timing),
    }
    # Run the bucket-reference self-check, then rebuild validation in place
    # so the final warning list includes it.
    validate_bucket_refs(report, builder_warnings)
    report["validation"] = build_validation(foliage, builder_warnings)

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print_summary(args.out, report)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
