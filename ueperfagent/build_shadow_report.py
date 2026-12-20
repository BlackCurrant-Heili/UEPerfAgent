#!/usr/bin/env python3
"""build_shadow_report.py - Deterministic Shadow Report Builder.

Merges UE Shadow Facts (GetShadowRenderSummary output) with the RenderDoc
shadow structural evidence already present in performance_report.json into a
compact, machine-readable shadow_report.json.

This builder is deterministic and only:
  - normalizes inputs
  - merges UE / RenderDoc shadow evidence
  - organizes candidate populations
  - runs data-quality checks
  - emits analysis constraints

It does NOT:
  - claim GPU bottlenecks or real GPU ms
  - claim VSM invalidation has happened
  - attribute a specific caster to a specific RenderDoc pass
  - generate optimization advice
  - do free-form root-cause inference

Usage:
  python Tools\\TAAgent\\build_shadow_report.py \\
      --shadow-summary Tools\\TAAgent\\20261107_GetShadowRenderSummary_0828.json \\
      --performance-report Saved\\TAAgent\\performance_report.json \\
      --out Saved\\TAAgent\\shadow_report.json
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Light types recognized by GetShadowRenderSummary.
VALID_LIGHT_TYPES = {"Directional", "Point", "Spot", "Rect", "Other"}
# Deterministic filter for direct/local shadow-map light types.
DIRECT_SHADOW_MAP_LIGHT_TYPES = {"Directional", "Point", "Spot", "Rect"}

# The 17 deterministic caster population counters emitted by the UE tool.
CASTER_SUMMARY_KEYS = [
    "shadowCasterComponentCount",
    "staticMeshCasterCount",
    "ismCasterCount",
    "hismCasterCount",
    "pcgProceduralCasterCount",
    "staticMobilityCasterCount",
    "stationaryMobilityCasterCount",
    "movableMobilityCasterCount",
    "naniteConfiguredCasterCount",
    "nonNaniteConfiguredCasterCount",
    "maskedCasterCount",
    "twoSidedCasterCount",
    "wpoCasterCount",
    "maskedAndWpoCasterCount",
    "totalLogicalInstances",
    "totalRenderInstances",
    "totalProceduralInstances",
]

CASTER_BUCKET_KEYS = [
    "topByInstanceCount",
    "topByBoundsSize",
    "wpoCasters",
    "maskedCasters",
    "twoSidedCasters",
    "movableCasters",
    "nonNaniteCasters",
]

# Essential per-caster fields only. No full material texture information.
COMPACT_CASTER_FIELDS = [
    "actorLabel",
    "componentName",
    "componentType",
    "meshName",
    "mobility",
    "boundsSizeMeters",
    "naniteConfigured",
    "hasValidNaniteData",
    "logicalInstanceCount",
    "renderInstanceCount",
    "proceduralInstanceCount",
    "materialFeatures",
]

MAX_BUCKET_ENTRIES = 10

DIRECT_LIGHT_SEMANTICS = (
    "directShadowMapLightCandidates identifies direct/local light types "
    "relevant for shadow-map investigation; membership alone does not "
    "prove that the light generated VSM work in the captured frame."
)

SHADOW_DEPTHS_CONTAINER_SEMANTICS = (
    "ShadowDepths is a semantic container. "
    "Child pass workloads must not be summed with the parent."
)

EXCLUDED_BY_CAST_SHADOW_SEMANTICS = (
    "The shadow summary does not record components excluded by "
    "CastShadow=false, so excludedByCastShadow stays 'unknown' rather "
    "than being fabricated from scene data."
)

BUCKET_REF_SEMANTICS = (
    "References a key under casters.candidateBuckets. Caster detail is "
    "stored only in that bucket to avoid duplicated diagnostic context."
)

# Fixed analysis constraints (section 19).
ANALYSIS_CONSTRAINTS = [
    "Structural shadow workload is not GPU time.",
    "Dispatch count and draw count are different metric families and must not be combined into one score.",
    "WPO on a shadow caster does not prove Virtual Shadow Map invalidation.",
    "Masked or Two-Sided shadow casters do not prove high shadow GPU cost.",
    "Loaded-scene caster counts are not the same as current-frame visible shadow caster counts.",
    "Large bounds do not prove poor culling or shadow cost.",
    "NaniteConfigured=false is a configuration fact and does not mean Nanite is unsupported.",
    "No direct UE caster-to-RenderDoc shadow draw correlation is available unless explicit object-level evidence exists.",
    "SkyLight CastShadows configuration is retained as a UE fact but is not treated as equivalent to a direct/local VSM shadow-map light.",
    SHADOW_DEPTHS_CONTAINER_SEMANTICS,
]

REQUIRED_LANGUAGE = [
    "candidate",
    "structural evidence",
    "potential",
    "requires timing validation",
    "requires VSM invalidation validation",
]

FORBIDDEN_LANGUAGE = [
    "confirmed shadow bottleneck",
    "confirmed VSM invalidation",
    "this caster caused the VSM pass",
    "GPU cost is X ms",
    "VSM Nanite is slower than VSM NonNanite",
]


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def load_json_file(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def load_shadow_summary(path):
    """Load the UE shadow summary. Accepts both the raw MCP envelope
    {"returnValue": {...}} and an already-unwrapped JSON object.
    Fatal on missing or invalid input."""
    if not os.path.isfile(path):
        print("ERROR [SHADOW_SUMMARY_INPUT_MISSING]: shadow summary file not found: %s" % path)
        sys.exit(1)
    try:
        data = load_json_file(path)
    except Exception as exc:  # noqa: BLE001 - report a clean fatal error
        print("ERROR [SHADOW_SUMMARY_INPUT_MISSING]: cannot parse %s: %s" % (path, exc))
        sys.exit(1)
    # Auto-detect the MCP envelope.
    if isinstance(data, dict) and isinstance(data.get("returnValue"), dict):
        data = data["returnValue"]
    if not isinstance(data, dict):
        print("ERROR [SHADOW_SUMMARY_INPUT_MISSING]: root of %s is not a JSON object" % path)
        sys.exit(1)
    return data


def load_performance_report(path):
    """Load the performance report. Non-fatal: returns None when missing
    or unparseable so the builder can still emit partial shadow facts."""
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


def compact_caster(caster):
    """Keep only the essential fields of a caster detail entry."""
    return {key: caster[key] for key in COMPACT_CASTER_FIELDS if key in caster}


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_status(shadow, perf_available, gpu_timing):
    return {
        "shadowSummaryAvailable": True,
        "performanceReportAvailable": perf_available,
        "virtualShadowMapsEnabled": shadow.get("context", {}).get("virtualShadowMapsEnabled"),
        # Inherited verbatim from performance_report.status.gpuTimingAvailable.
        "gpuTimingAvailable": gpu_timing,
        "casterDetailsTruncated": bool(shadow.get("casterDetailsTruncated", False)),
        "candidateBucketsTruncated": bool(shadow.get("candidateBucketsTruncated", False)),
    }


def build_lights(shadow, warnings):
    shadowed = shadow.get("shadowedLights", [])
    direct = []
    other = []
    for light in shadowed:
        light_type = light.get("lightType")
        if light_type in DIRECT_SHADOW_MAP_LIGHT_TYPES:
            direct.append(light)
        else:
            other.append(light)
            if light_type not in VALID_LIGHT_TYPES:
                warnings.append(builder_warning(
                    "SHADOW_LIGHT_TYPE_UNKNOWN",
                    "%s: unrecognized lightType %r"
                    % (light.get("componentName", "?"), light_type),
                ))
    summary = shadow.get("summary", {})
    return {
        "summary": {
            "totalLightCount": summary.get("totalLightCount", 0),
            "shadowCastingLightCount": summary.get("shadowCastingLightCount", 0),
            "directShadowMapCandidateCount": len(direct),
            "otherShadowCastingLightCount": len(other),
        },
        "shadowCastingLights": shadowed,
        "directShadowMapLightCandidates": direct,
        "otherShadowCastingLights": other,
    }


def build_casters(shadow):
    summary = shadow.get("summary", {})
    buckets = shadow.get("casterCandidates", {})
    return {
        # Population facts only - inherited verbatim, never re-derived.
        "summary": {key: summary.get(key, 0) for key in CASTER_SUMMARY_KEYS},
        # The UE tool does not report CastShadow=false exclusions, so this
        # stays 'unknown' instead of being fabricated.
        "excludedByCastShadow": "unknown",
        "candidateBuckets": {
            key: [compact_caster(entry)
                  for entry in buckets.get(key, [])[:MAX_BUCKET_ENTRIES]]
            for key in CASTER_BUCKET_KEYS
        },
    }


def build_renderdoc_shadow(perf, warnings):
    section = {
        "shadowDepthsContainerSemantics": SHADOW_DEPTHS_CONTAINER_SEMANTICS,
        "vsmNanite": {"available": False},
        "vsmNonNanite": {"available": False},
    }
    if perf is None:
        warnings.append(builder_warning(
            "SHADOW_PASS_DATA_MISSING", "vsmNanite: performance report unavailable"))
        warnings.append(builder_warning(
            "SHADOW_PASS_DATA_MISSING", "vsmNonNanite: performance report unavailable"))
        return section

    findings = perf.get("structuralFindings", {})
    nanite = next((e for e in findings.get("compute", [])
                   if e.get("pass") == "vsmNanite"), None)
    non_nanite = next((e for e in findings.get("mixed", [])
                       if e.get("pass") == "vsmNonNanite"), None)

    if nanite is not None:
        section["vsmNanite"] = {
            "available": True,
            "metricFamily": nanite.get("metricFamily"),
            "dispatchCount": nanite.get("dispatchCount"),
            "meshDispatchCount": nanite.get("meshDispatchCount"),
            "executionEventId": nanite.get("executionEventId"),
            "substageEvidence": nanite.get("substageEvidence", []),
        }
    else:
        warnings.append(builder_warning(
            "SHADOW_PASS_DATA_MISSING",
            "vsmNanite: no compute structural finding in performance report"))

    if non_nanite is not None:
        section["vsmNonNanite"] = {
            "available": True,
            "metricFamily": non_nanite.get("metricFamily"),
            "drawCount": non_nanite.get("drawCount"),
            "dispatchCount": non_nanite.get("dispatchCount"),
            "meshDispatchCount": non_nanite.get("meshDispatchCount"),
            "rawElementInstanceWork": non_nanite.get("rawElementInstanceWork"),
            "executionEventId": non_nanite.get("executionEventId"),
        }
    else:
        warnings.append(builder_warning(
            "SHADOW_PASS_DATA_MISSING",
            "vsmNonNanite: no mixed structural finding in performance report"))

    return section


def build_shadow_factors(shadow):
    summary = shadow.get("summary", {})
    wpo_count = summary.get("wpoCasterCount", 0)
    movable_count = summary.get("movableMobilityCasterCount", 0)
    return {
        # Caster detail lives only in casters.candidateBuckets; these
        # populations reference their bucket instead of copying examples.
        "wpoCasterPopulation": {"count": wpo_count, "bucketRef": "wpoCasters"},
        "maskedCasterPopulation": {"count": summary.get("maskedCasterCount", 0),
                                   "bucketRef": "maskedCasters"},
        "twoSidedCasterPopulation": {"count": summary.get("twoSidedCasterCount", 0),
                                     "bucketRef": "twoSidedCasters"},
        "maskedAndWpoCasterPopulation": {"count": summary.get("maskedAndWpoCasterCount", 0)},
        "movableCasterPopulation": {"count": movable_count, "bucketRef": "movableCasters"},
        "nonNaniteCasterPopulation": {"count": summary.get("nonNaniteConfiguredCasterCount", 0),
                                      "bucketRef": "nonNaniteCasters"},
        # Population facts that may matter for VSM update behavior. These are
        # factors, not root causes, and carry no risk scores.
        "potentialUpdateFactors": [
            {"type": "wpo_shadow_caster_population", "count": wpo_count,
             "statement": "%d shadow-casting components use at least one WPO material." % wpo_count},
            {"type": "movable_shadow_caster_population", "count": movable_count,
             "statement": "%d shadow-casting components have Movable mobility." % movable_count},
        ],
        "requiresVSMInvalidationValidation": True,
    }


def build_diagnostic_candidates(shadow, rd_shadow, perf):
    candidates = []

    def severity_hint(candidate_id):
        if perf is None:
            return None
        for entry in perf.get("diagnosticCandidates", []):
            if entry.get("id") == candidate_id:
                return entry.get("severityHint")
        return None

    def structural_candidate(candidate_id, category, rd_entry, perf_id, facts):
        if not rd_entry.get("available", False):
            return None
        return {
            "id": candidate_id,
            "category": category,
            # Inherited from the matching performance_report diagnostic
            # candidate; never re-computed.
            "priorityHint": severity_hint(perf_id),
            "confidence": "structural",
            "facts": facts,
            "requiresTimingValidation": True,
        }

    def population_candidate(candidate_id, category, count, bucket_key):
        # Caster detail lives only in casters.candidateBuckets; reference
        # the bucket instead of duplicating examples in the candidate.
        return {
            "id": candidate_id,
            "category": category,
            # Population facts get no priority: a high count does not prove cost.
            "priorityHint": None,
            "confidence": "configuration_population",
            "facts": [{"count": count, "bucketRef": bucket_key}],
            "requiresTimingValidation": True,
        }

    nanite = rd_shadow["vsmNanite"]
    nanite_candidate = structural_candidate(
        "shadow_vsm_nanite_structural", "vsm_nanite_structural", nanite,
        "compute_structural_vsmNanite",
        [{"metricFamily": nanite.get("metricFamily"),
          "dispatchCount": nanite.get("dispatchCount"),
          "meshDispatchCount": nanite.get("meshDispatchCount"),
          "executionEventId": nanite.get("executionEventId")}])
    if nanite_candidate:
        candidates.append(nanite_candidate)

    non_nanite = rd_shadow["vsmNonNanite"]
    non_nanite_candidate = structural_candidate(
        "shadow_vsm_nonnanite_structural", "vsm_nonnanite_structural", non_nanite,
        "mixed_workload_vsmNonNanite",
        [{"metricFamily": non_nanite.get("metricFamily"),
          "drawCount": non_nanite.get("drawCount"),
          "dispatchCount": non_nanite.get("dispatchCount"),
          "meshDispatchCount": non_nanite.get("meshDispatchCount"),
          "rawElementInstanceWork": non_nanite.get("rawElementInstanceWork"),
          "executionEventId": non_nanite.get("executionEventId")}])
    if non_nanite_candidate:
        candidates.append(non_nanite_candidate)

    summary = shadow.get("summary", {})
    population_specs = [
        ("shadow_wpo_caster_population", "wpo_shadow_caster_population",
         summary.get("wpoCasterCount", 0), "wpoCasters"),
        ("shadow_masked_caster_population", "masked_shadow_caster_population",
         summary.get("maskedCasterCount", 0), "maskedCasters"),
        ("shadow_twosided_caster_population", "two_sided_shadow_caster_population",
         summary.get("twoSidedCasterCount", 0), "twoSidedCasters"),
        ("shadow_movable_caster_population", "movable_shadow_caster_population",
         summary.get("movableMobilityCasterCount", 0), "movableCasters"),
        ("shadow_nonnanite_caster_population", "non_nanite_shadow_caster_population",
         summary.get("nonNaniteConfiguredCasterCount", 0), "nonNaniteCasters"),
    ]
    for candidate_id, category, count, bucket_key in population_specs:
        candidates.append(population_candidate(candidate_id, category, count, bucket_key))

    return candidates


def validate_consistency(shadow, warnings):
    summary = shadow.get("summary", {})
    total = summary.get("shadowCasterComponentCount", 0)
    nanite = summary.get("naniteConfiguredCasterCount", 0)
    non_nanite = summary.get("nonNaniteConfiguredCasterCount", 0)
    if nanite + non_nanite != total:
        warnings.append(builder_warning(
            "SHADOW_REPORT_DATA_INCONSISTENCY",
            "naniteConfiguredCasterCount (%d) + nonNaniteConfiguredCasterCount (%d) "
            "!= shadowCasterComponentCount (%d)" % (nanite, non_nanite, total)))
    static = summary.get("staticMobilityCasterCount", 0)
    stationary = summary.get("stationaryMobilityCasterCount", 0)
    movable = summary.get("movableMobilityCasterCount", 0)
    if static + stationary + movable != total:
        warnings.append(builder_warning(
            "SHADOW_REPORT_DATA_INCONSISTENCY",
            "static (%d) + stationary (%d) + movable (%d) "
            "!= shadowCasterComponentCount (%d)" % (static, stationary, movable, total)))


def build_validation(perf, builder_warnings):
    # performance_report warnings are inherited as-is (e.g.
    # PASS_TRIANGLE_METRIC_MISMATCH) - they are not Shadow Builder errors.
    inherited = []
    if perf is not None:
        inherited = perf.get("validation", {}).get("warnings", [])
    return {
        "warningCount": len(inherited) + len(builder_warnings),
        "warnings": inherited + builder_warnings,
    }


def build_semantics(shadow, perf):
    semantics = {
        "directShadowMapLightCandidates": DIRECT_LIGHT_SEMANTICS,
        "excludedByCastShadow": EXCLUDED_BY_CAST_SHADOW_SEMANTICS,
        "bucketRef": BUCKET_REF_SEMANTICS,
    }
    # Pass through the UE tool's own fact semantics.
    for key in ("wpoCaster", "maskedCaster", "twoSidedCaster",
                "nonNaniteCaster", "bounds", "instanceCount"):
        if key in shadow.get("semantics", {}):
            semantics[key] = shadow["semantics"][key]
    if perf is not None and isinstance(perf.get("semantics"), dict):
        if "severityHint" in perf["semantics"]:
            semantics["severityHint"] = perf["semantics"]["severityHint"]
    return semantics


def build_source(args, perf):
    source = {
        "shadowSummaryFile": args.shadow_summary,
        "performanceReportFile": args.performance_report,
        "generatedAtUTC": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
    }
    # Keep the performance report's own provenance when present; never invent fields.
    if perf is not None and isinstance(perf.get("source"), dict):
        source["provenance"] = {"performanceReport": perf["source"]}
    return source


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def print_summary(out_path, report):
    status = report["status"]
    lights = report["lights"]["summary"]
    casters = report["casters"]["summary"]
    rd = report["renderdocShadow"]
    builder_count = sum(1 for w in report["validation"]["warnings"]
                        if w.get("source") == "builder")

    def fmt(value):
        return "None" if value is None else str(value)

    print("Shadow report written to: %s" % out_path)
    print()
    print("VSM enabled: %s" % fmt(status["virtualShadowMapsEnabled"]))
    print("GPU timing available: %s" % fmt(status["gpuTimingAvailable"]))
    print()
    print("Lights:")
    print("  Total: %d" % lights["totalLightCount"])
    print("  Shadow casting: %d" % lights["shadowCastingLightCount"])
    print("  Direct shadow-map candidates: %d" % lights["directShadowMapCandidateCount"])
    print("  Other shadow-casting lights: %d" % lights["otherShadowCastingLightCount"])
    print()
    print("Casters:")
    print("  Total: %d" % casters["shadowCasterComponentCount"])
    print("  Nanite: %d" % casters["naniteConfiguredCasterCount"])
    print("  Non-Nanite: %d" % casters["nonNaniteConfiguredCasterCount"])
    print("  Masked: %d" % casters["maskedCasterCount"])
    print("  Two-Sided: %d" % casters["twoSidedCasterCount"])
    print("  WPO: %d" % casters["wpoCasterCount"])
    print("  Masked+WPO: %d" % casters["maskedAndWpoCasterCount"])
    print("  Movable: %d" % casters["movableMobilityCasterCount"])
    print()
    print("RenderDoc Shadow:")
    print("  VSM Nanite available: %s" % fmt(rd["vsmNanite"]["available"]))
    print("  VSM Non-Nanite available: %s" % fmt(rd["vsmNonNanite"]["available"]))
    print()
    print("Diagnostic candidates: %d" % len(report["diagnosticCandidates"]))
    print("Validation warnings: %d" % report["validation"]["warningCount"])
    print("Builder warnings: %d" % builder_count)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Merge UE shadow facts with RenderDoc shadow structural "
                    "evidence into a compact shadow_report.json.")
    parser.add_argument("--shadow-summary", required=True,
                        help="Path to GetShadowRenderSummary JSON "
                             "(MCP envelope or unwrapped).")
    parser.add_argument("--performance-report", required=True,
                        help="Path to performance_report.json.")
    parser.add_argument("--out", required=True,
                        help="Output path for shadow_report.json.")
    args = parser.parse_args()

    shadow = load_shadow_summary(args.shadow_summary)
    perf = load_performance_report(args.performance_report)
    perf_available = perf is not None

    # Inherited from performance_report.status.gpuTimingAvailable; never
    # self-judged. Conservative false only when there is nothing to inherit.
    gpu_timing = bool(perf.get("status", {}).get("gpuTimingAvailable", False)) \
        if perf_available else False

    builder_warnings = []

    rd_shadow = build_renderdoc_shadow(perf, builder_warnings)
    validate_consistency(shadow, builder_warnings)
    lights = build_lights(shadow, builder_warnings)

    context = shadow.get("context", {})
    report = {
        "schemaVersion": 2,
        "source": build_source(args, perf),
        "status": build_status(shadow, perf_available, gpu_timing),
        "scene": {
            "worldName": context.get("worldName"),
            "levelPackage": context.get("levelPackage"),
            "featureLevel": context.get("featureLevel"),
            "shaderPlatform": context.get("shaderPlatform"),
            "virtualShadowMapsEnabled": context.get("virtualShadowMapsEnabled"),
        },
        "lights": lights,
        "casters": build_casters(shadow),
        "renderdocShadow": rd_shadow,
        "shadowFactors": build_shadow_factors(shadow),
        "diagnosticCandidates": build_diagnostic_candidates(shadow, rd_shadow, perf),
        "validation": build_validation(perf, builder_warnings),
        "semantics": build_semantics(shadow, perf),
        "analysisConstraints": {
            "gpuTimingAvailable": gpu_timing,
            "rules": ANALYSIS_CONSTRAINTS,
        },
    }
    if not gpu_timing:
        report["analysisConstraints"]["requiredLanguage"] = REQUIRED_LANGUAGE
        report["analysisConstraints"]["forbiddenLanguage"] = FORBIDDEN_LANGUAGE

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
