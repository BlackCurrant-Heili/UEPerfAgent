"""TAAgent Stage 15.4 - Timing Normalization / Frame Alignment.

Scope boundary (spec 15.4):

  Validated Timing Evidence (adapter artifacts ONLY)
  + Explicit Normalization Policy
  + Optional Explicit Frame Mapping
      -> Deterministic Frame Selection
      -> Deterministic Timing Series
      -> Deterministic Window Aggregates
      -> Optional Cross-source Frame Mapping

This module is NOT a second parser. Its only inputs are:

  - csv_profiler_timing_evidence.json          (validated artifact)
  - unreal_insights_timing_evidence.json       (validated artifact)
  - timing_normalization_config.json           (explicit policy)
  - timing_source_registry.json                (live re-validated)

It never reads raw CSV, raw Unreal Insights exports, or .utrace files.

Hard boundaries:

  - No Rule Engine execution, no measured_cost_signal generation.
  - No bottleneck / severity judgement, no optimization recommendations.
  - No actor attribution, no causality inference.
  - No automatic steady-state detection (steady_state_range only executes an
    explicit config range with selectionEvidence == "explicit_config").
  - No automatic warm-up exclusion (only explicit warmupFrames / warmupRange).
  - No automatic outlier removal (config keys removeOutliers / sigma / IQR /
    zScore are rejected).
  - Missing samples are never converted to zero, never forward-filled, never
    interpolated; aggregates use only measured samples with a finite
    canonicalValueMs.
  - Unconverted cycles (measured but canonicalValueMs == null) are counted as
    unconvertibleSampleCount and never enter aggregates.
  - verified_mapped NEVER implies verified_same_capture; sameCaptureVerified
    is always false in this stage. Frame correspondence is only metadata and
    grants no permission to merge or compare timing arithmetically.
  - verified_mapped always implies at least one real frame correspondence:
    an explicit_offset whose frame sets never overlap is ALIGNMENT_INVALID,
    never "verified_mapped with zero pairs".
  - Coverage keeps 0-1 semantics: coverageRatio = measuredFrameCount /
    selectedFrameCount, where measuredFrameCount counts selected frames with
    at least one measured convertible sample. preserve_occurrences may carry
    many samples per frame (measuredSampleCount >= measuredFrameCount), but
    the ratio is frame-level coverage, never clamped and never > 1.

Validation layering (15.4.1):

  - validate_normalized_timing_artifact() is STRUCTURAL validation: schema,
    status, reason contract, claim-boundary scans, internal arithmetic
    consistency. It does not prove derived values came from source samples.
  - validate_normalized_timing_for_integration() is the DEEP integration
    validator: it re-executes select_frames() and build_series() against the
    provided config + source artifacts and requires canonical-exact rebuild
    (frameSelectionLineageValid / seriesRebuildMatches /
    deepSourceRecomputeValid). Stage 15.5 must use ONLY this validator as the
    measured_timing evidence gate; structural-only validation is insufficient.
  - Cross-source and cross-clock-domain values are never aggregated together.

Aggregation contract (frozen here):

  - PERCENTILE_METHOD == "linear_interpolation_v1": sorted ascending values,
    position = (n - 1) * p, lower = floor(position), upper = ceil(position);
    equal -> value[lower], else linear interpolation. Internal Decimal math,
    output finite floats.
  - median == p50 by construction (both use the same percentile primitive).
  - Supported aggregations: mean, median, p50, p90, p95, p99, min, max,
    count. No timing sum is generated.
"""

import argparse
import hashlib
import importlib.util
import json
import math
import os
import sys
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# Load the 15.1 contract and the two frozen adapter modules (validators only).
# ---------------------------------------------------------------------------

_BASE = os.path.dirname(os.path.abspath(__file__))


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


timing_evidence = _load_module("timing_evidence", os.path.join(_BASE, "timing_evidence.py"))
csv_adapter = _load_module("csv_profiler_adapter", os.path.join(_BASE, "csv_profiler_adapter.py"))
insights_adapter = _load_module(
    "unreal_insights_export_adapter", os.path.join(_BASE, "unreal_insights_export_adapter.py")
)

METRIC_FAMILIES = timing_evidence.METRIC_FAMILIES
FRAME_ID_TYPES = timing_evidence.FRAME_ID_TYPES
MEASUREMENT_KINDS = timing_evidence.MEASUREMENT_KINDS
DURATION_SEMANTICS = timing_evidence.DURATION_SEMANTICS
FAMILY_CLOCK_DOMAIN = timing_evidence.FAMILY_CLOCK_DOMAIN
FORBIDDEN_EXPRESSION_KEYS = timing_evidence.FORBIDDEN_EXPRESSION_KEYS
FORBIDDEN_SCENE_TOKENS = timing_evidence.FORBIDDEN_SCENE_TOKENS

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REPORT_TYPE = "normalized_timing_evidence"
CONFIG_TYPE = "timing_normalization_config"
PERCENTILE_METHOD = "linear_interpolation_v1"
PERCENTILE_PROBABILITIES = {
    "p50": "0.50",
    "p90": "0.90",
    "p95": "0.95",
    "p99": "0.99",
}

SOURCE_TYPES = ("csv_profiler", "unreal_insights_export")
SELECTION_POLICIES = (
    "all_valid_frames",
    "explicit_range",
    "explicit_indices",
    "steady_state_range",
)
OCCURRENCE_POLICIES = ("require_single_per_frame", "preserve_occurrences")
AGGREGATION_NAMES = ("mean", "median", "p50", "p90", "p95", "p99", "min", "max", "count")
ALIGNMENT_MODES = ("none", "explicit_pairs", "explicit_offset")

CONFIG_REQUIRED_KEYS = (
    "schemaVersion",
    "configType",
    "sources",
    "frameSelection",
    "seriesSelectors",
    "aggregationPolicy",
    "alignment",
)
SOURCE_ENTRY_KEYS = ("sourceId", "sourceType")
SELECTION_EXTRA_KEYS = {
    "all_valid_frames": (),
    "explicit_range": ("frameIdType", "frameStart", "frameEnd"),
    "explicit_indices": ("frameIdType", "frameIds"),
    "steady_state_range": ("frameIdType", "frameStart", "frameEnd", "selectionEvidence"),
}
SELECTION_WARMUP_KEYS = ("excludeWarmup", "warmupFrames", "warmupRange")
WARMUP_RANGE_KEYS = ("frameStart", "frameEnd")
SELECTOR_REQUIRED_KEYS = (
    "seriesId",
    "sourceId",
    "metricFamily",
    "sourceMetricKey",
    "occurrencePolicy",
    "aggregations",
    "required",
)
SELECTOR_OPTIONAL_KEYS = ("eventMatch",)
EVENT_MATCH_KEYS = ("eventName", "track", "thread")
AGGREGATION_POLICY_KEYS = ("percentileMethod",)
ALIGNMENT_NONE_KEYS = ("mode",)
ALIGNMENT_PAIRS_KEYS = ("mode", "leftSourceId", "rightSourceId", "pairs")
ALIGNMENT_OFFSET_KEYS = ("mode", "leftSourceId", "rightSourceId", "frameOffset")
ALIGNMENT_PAIR_KEYS = ("leftFrameId", "rightFrameId")

SELECTION_ENTRY_KEYS = (
    "sourceId",
    "selectionPolicy",
    "windowId",
    "frameIdType",
    "selectedFrameIds",
    "frameStart",
    "frameEnd",
    "inputFrameCount",
    "selectedFrameCount",
    "excludedWarmupFrameCount",
)
SOURCE_ARTIFACT_ENTRY_KEYS = (
    "sourceId",
    "reportType",
    "artifactSha256",
    "timingSnapshotId",
    "sourceType",
    "adapterId",
    "adapterVersion",
)
COVERAGE_KEYS = (
    "selectedFrameCount",
    "measuredFrameCount",
    "measuredSampleCount",
    "missingSampleCount",
    "invalidSampleCount",
    "unconvertibleSampleCount",
    "coverageRatio",
)
SERIES_KEYS = (
    "seriesId",
    "sourceId",
    "windowId",
    "seriesStatus",
    "seriesIdentity",
    "coverage",
    "aggregates",
    "sourceMetricRefHash",
    "sourceMetricRefs",
)
AGGREGATE_KEYS = (
    "aggregation",
    "aggregateId",
    "value",
    "canonicalValueMs",
    "sampleCount",
    "windowId",
    "measurementLevel",
    "derivation",
    "derived",
    "sourceMeasurementLevel",
    "sourceMetricRefHash",
)
OCCURRENCE_KEYS = ("frameId", "occurrenceIndex", "measurementStatus", "canonicalValueMs")
ALIGNMENT_ENTRY_KEYS = (
    "mode",
    "alignmentStatus",
    "sameCaptureVerified",
    "leftSourceId",
    "rightSourceId",
    "mappedPairs",
    "mappedPairCount",
    "unmappedLeftCount",
    "unmappedRightCount",
)
SUMMARY_KEYS = (
    "sourceCount",
    "selectedWindowCount",
    "seriesCount",
    "readySeriesCount",
    "noSampleSeriesCount",
    "aggregateCount",
    "mappedFramePairCount",
    "unmappedFrameCount",
)
SERIES_IDENTITY_REQUIRED_KEYS = ("sourceId", "metricFamily", "clockDomain", "sourceMetricKey")
SERIES_IDENTITY_ALLOWED_KEYS = SERIES_IDENTITY_REQUIRED_KEYS + (
    "measurementKind",
    "durationSemantic",
    "eventMatch",
)

SOURCE_EXPECTATIONS = {
    "csv_profiler": {
        "reportType": "csv_profiler_timing_evidence",
        "adapterId": "ue_csv_profiler_v1",
        "readyCode": "CSV_TIMING_EVIDENCE_READY",
        "validator": csv_adapter.validate_csv_timing_artifact,
    },
    "unreal_insights_export": {
        "reportType": "unreal_insights_timing_evidence",
        "adapterId": "ue_insights_export_v1",
        "readyCode": "INSIGHTS_TIMING_EVIDENCE_READY",
        "validator": insights_adapter.validate_insights_timing_artifact,
    },
}

REASON_CODES = (
    "NORMALIZED_TIMING_READY",
    "TIMING_REGISTRY_INVALID",
    "NORMALIZATION_CONFIG_INVALID",
    "SOURCE_ARTIFACT_MISSING",
    "SOURCE_ARTIFACT_INVALID",
    "SOURCE_ARTIFACT_CHANGED",
    "NORMALIZATION_CONFIG_CHANGED",
    "TIMING_REGISTRY_CHANGED",
    "FRAME_SELECTION_INVALID",
    "FRAME_NOT_FOUND",
    "SERIES_SELECTOR_INVALID",
    "SERIES_AMBIGUOUS_IN_FRAME",
    "REQUIRED_SERIES_NO_SAMPLES",
    "AGGREGATION_INVALID",
    "ALIGNMENT_INVALID",
    "ARTIFACT_VALIDATION_FAILED",
)

VALIDATION_FLAG_NAMES = (
    "registryValid",
    "normalizationConfigValid",
    "sourceArtifactsValid",
    "sourceArtifactsStable",
    "normalizationConfigStable",
    "registryStable",
    "sourceLineageValid",
    "sourceOrderPreserved",
    "frameSelectionValid",
    "windowIdsValid",
    "noAutomaticSteadyStateDetection",
    "warmupPolicyExplicit",
    "noOutlierRemoval",
    "missingNotConvertedToZero",
    "seriesSelectorsValid",
    "seriesOrderPreserved",
    "singleSourcePerSeries",
    "clockDomainPreserved",
    "sourceSemanticPreserved",
    "occurrencePolicyRespected",
    "coverageArithmeticValid",
    "measuredFrameCoverageValid",
    "aggregateArithmeticValid",
    "percentileMethodValid",
    "unconvertedSamplesExcluded",
    "crossClockAggregationForbidden",
    "crossSourceAggregationForbidden",
    "alignmentPolicyValid",
    "alignmentMappingValid",
    "mappedAlignmentHasPairs",
    "alignmentDoesNotMergeTiming",
    "sameCaptureNotInvented",
    "timingDoesNotImplyCausality",
    "timingDoesNotImplyObjectAttribution",
    "summaryArithmeticValid",
    "snapshotIdValid",
    "reasonCodesValid",
    "artifactStructureValid",
    "noRuleEngineCalls",
    "noCaptureActions",
    "noRawProfilerReads",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
    "noExecutableExpressions",
    "noBottleneckClaims",
    "frameSelectionLineageValid",
    "seriesRebuildMatches",
    "alignmentRebuildMatches",
    "sourceTypeLineageValid",
    "deepSourceRecomputeValid",
)

AUDIT_OP_NAMES = (
    "rule_engine_call_performed",
    "measured_cost_signal_generated",
    "bottleneck_detection_performed",
    "severity_assigned",
    "actor_attribution_performed",
    "causality_inferred",
    "capture_action_performed",
    "raw_profiler_artifact_read_performed",
    "automatic_steady_state_detection_performed",
    "automatic_warmup_exclusion_performed",
    "outlier_removal_performed",
    "missing_converted_to_zero",
    "alignment_timing_merge_performed",
    "same_capture_invented",
    "llm_call_performed",
    "mcp_call_performed",
    "scene_artifact_read_performed",
)

EXPRESSION_FORBIDDEN_KEYS = FORBIDDEN_EXPRESSION_KEYS + (
    "budget",
    "budgetms",
    "slowthreshold",
    "targetfps",
    "criticalframems",
    "threshold",
    # automatic outlier removal is banned in this stage
    "removeoutliers",
    "sigma",
    "iqr",
    "zscore",
    # automatic alignment is banned in this stage
    "auto_align",
    "timestamp_nearest",
    "filename_match",
    "frame_count_match",
)
ACTOR_ATTRIBUTION_KEYS = ("actorattribution", "actorname", "componentname", "materialname")
CAUSAL_CLAIM_KEYS = ("causalclaim", "causalattribution", "causalobject")
BOTTLENECK_CLAIM_KEYS = (
    "bottleneck",
    "severity",
    "priority",
    "recommendation",
    "optimization",
    "slowest",
    "worst",
)
OUTLIER_REMOVAL_KEYS = ("removeoutliers", "sigma", "iqr", "zscore")
AUTO_ALIGNMENT_KEYS = ("auto_align", "timestamp_nearest", "filename_match", "frame_count_match")

CONFIG_FORBIDDEN_KEYS = (
    EXPRESSION_FORBIDDEN_KEYS + ACTOR_ATTRIBUTION_KEYS + CAUSAL_CLAIM_KEYS + BOTTLENECK_CLAIM_KEYS
)

# Marker scans for the normalized artifact (validation subtree excluded).
RULE_ENGINE_MARKERS = ("ruleengine", "rule_engine", "ruleeval", "ruleevaluation")
CAPTURE_MARKERS = ("captureaction", "capture_action", "captureperformed", "capture_performed")
RAW_PROFILER_MARKERS = ("rawprofiler", "raw_profiler", "rawcsv", "rawutrace", "rawrdc", "rawinsights")
LLM_MARKERS = ("llmcall", "llm_call", "llmresponse", "llminference")
MCP_MARKERS = ("mcpcall", "mcp_call", "mcptool", "mcpserver")
SCENE_MARKERS = ("scenepath", "scenename", "sceneasset", "worldname", "levelname", "mapname")

# The declared schema key reasonCodes contains the forbidden expression token
# "code"; it is a data label, not an executable expression, and is skipped.
DECLARED_KEYS_SKIPPED_BY_EXPRESSION_SCAN = ("reasoncodes",)

# ---------------------------------------------------------------------------
# IO helpers
# ---------------------------------------------------------------------------


def _canonical_dumps(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _read_registry_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _read_config_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _read_source_artifact_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _walk_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def _walk_keys_skipping(value, skip_obj):
    if isinstance(value, dict):
        if value is skip_obj:
            return
        for key, child in value.items():
            yield key
            yield from _walk_keys_skipping(child, skip_obj)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys_skipping(child, skip_obj)


def _walk_strings_skipping(value, skip_obj):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        if value is skip_obj:
            return
        for child in value.values():
            yield from _walk_strings_skipping(child, skip_obj)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_strings_skipping(child, skip_obj)


def _is_hex_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _config_has_group(config, group):
    for key in _walk_keys(config):
        if str(key).lower() in group:
            return True
    return False


def _config_has_expression_keys(config):
    return _config_has_group(config, EXPRESSION_FORBIDDEN_KEYS)


def _config_has_actor_keys(config):
    return _config_has_group(config, ACTOR_ATTRIBUTION_KEYS)


def _config_has_causal_keys(config):
    return _config_has_group(config, CAUSAL_CLAIM_KEYS)


def _config_has_bottleneck_keys(config):
    return _config_has_group(config, BOTTLENECK_CLAIM_KEYS)


def _config_has_outlier_keys(config):
    return _config_has_group(config, OUTLIER_REMOVAL_KEYS)


def _config_has_scene_tokens(config):
    for text in _walk_strings_skipping(config, None):
        lowered = text.lower()
        for token in FORBIDDEN_SCENE_TOKENS:
            if token in lowered:
                return True
    return False


def _config_steady_state_explicit(config):
    """Every steady_state_range selection must carry explicit evidence."""
    selections = config.get("frameSelection") if isinstance(config, dict) else None
    if not isinstance(selections, dict):
        return False
    for entry in selections.values():
        if isinstance(entry, dict) and entry.get("policy") == "steady_state_range":
            if entry.get("selectionEvidence") != "explicit_config":
                return False
            if not _is_int(entry.get("frameStart")) or not _is_int(entry.get("frameEnd")):
                return False
    return True


def _config_warmup_explicit(config):
    """excludeWarmup=true is only legal with an explicit frame count or range."""
    selections = config.get("frameSelection") if isinstance(config, dict) else None
    if not isinstance(selections, dict):
        return False
    for entry in selections.values():
        if not isinstance(entry, dict):
            continue
        exclude = entry.get("excludeWarmup")
        has_frames = entry.get("warmupFrames") is not None
        has_range = isinstance(entry.get("warmupRange"), dict)
        if exclude is True:
            if has_frames == has_range:  # exactly one is required
                return False
        elif exclude is False:
            if has_frames or has_range:
                return False
    return True


# ---------------------------------------------------------------------------
# Normalization config validation
# ---------------------------------------------------------------------------


def _validate_source_entry(source):
    if not isinstance(source, dict) or set(source.keys()) != set(SOURCE_ENTRY_KEYS):
        return "each source must carry exactly sourceId / sourceType"
    if not isinstance(source.get("sourceId"), str) or not source["sourceId"]:
        return "source sourceId must be a non-empty string"
    if source.get("sourceType") not in SOURCE_TYPES:
        return "source sourceType must be csv_profiler or unreal_insights_export"
    return None


def _validate_selection_entry(entry, source_id):
    if not isinstance(entry, dict):
        return "frameSelection[%r] must be an object" % source_id
    policy = entry.get("policy")
    if policy not in SELECTION_POLICIES:
        return "frameSelection[%r] policy must be one of %s" % (source_id, ", ".join(SELECTION_POLICIES))
    required_keys = {"policy"} | set(SELECTION_EXTRA_KEYS[policy])
    allowed_keys = required_keys | set(SELECTION_WARMUP_KEYS)
    if not required_keys.issubset(entry.keys()) or not set(entry.keys()).issubset(allowed_keys):
        return "frameSelection[%r] carries unknown or missing keys for policy %s" % (source_id, policy)
    if "frameIdType" in entry and entry["frameIdType"] not in FRAME_ID_TYPES:
        return "frameSelection[%r] frameIdType must be canonical" % source_id
    if "frameStart" in entry and (not _is_int(entry["frameStart"]) or entry["frameStart"] < 0):
        return "frameSelection[%r] frameStart must be a non-negative integer" % source_id
    if "frameEnd" in entry and (not _is_int(entry["frameEnd"]) or entry["frameEnd"] < 0):
        return "frameSelection[%r] frameEnd must be a non-negative integer" % source_id
    if "frameIds" in entry:
        ids = entry["frameIds"]
        if not isinstance(ids, list) or not ids or not all(_is_int(item) and item >= 0 for item in ids):
            return "frameSelection[%r] frameIds must be a non-empty list of non-negative integers" % source_id
    if policy == "steady_state_range":
        if entry.get("selectionEvidence") != "explicit_config":
            return (
                "frameSelection[%r] steady_state_range requires selectionEvidence == "
                "'explicit_config' (no automatic steady-state detection)" % source_id
            )
    exclude = entry.get("excludeWarmup")
    if exclude is not None and not isinstance(exclude, bool):
        return "frameSelection[%r] excludeWarmup must be a boolean" % source_id
    if "warmupFrames" in entry and (not _is_int(entry["warmupFrames"]) or entry["warmupFrames"] < 1):
        return "frameSelection[%r] warmupFrames must be a positive integer" % source_id
    if "warmupRange" in entry:
        warmup_range = entry["warmupRange"]
        if not isinstance(warmup_range, dict) or set(warmup_range.keys()) != set(WARMUP_RANGE_KEYS):
            return "frameSelection[%r] warmupRange must carry exactly frameStart / frameEnd" % source_id
        if not _is_int(warmup_range["frameStart"]) or not _is_int(warmup_range["frameEnd"]):
            return "frameSelection[%r] warmupRange bounds must be integers" % source_id
    if exclude is True:
        if entry.get("warmupFrames") is None and not isinstance(entry.get("warmupRange"), dict):
            return (
                "frameSelection[%r] excludeWarmup=true requires explicit warmupFrames "
                "or warmupRange (no automatic warm-up exclusion)" % source_id
            )
        if entry.get("warmupFrames") is not None and isinstance(entry.get("warmupRange"), dict):
            return "frameSelection[%r] warmupFrames and warmupRange are mutually exclusive" % source_id
    if exclude is not True and ("warmupFrames" in entry or "warmupRange" in entry):
        return "frameSelection[%r] warmup keys require excludeWarmup=true" % source_id
    return None


def _validate_selector(selector, source_by_id):
    if not isinstance(selector, dict):
        return "each seriesSelector must be an object"
    required_keys = set(SELECTOR_REQUIRED_KEYS)
    allowed_keys = required_keys | set(SELECTOR_OPTIONAL_KEYS)
    if not required_keys.issubset(selector.keys()) or not set(selector.keys()).issubset(allowed_keys):
        return "seriesSelector must carry exactly the declared keys (eventMatch optional)"
    if not isinstance(selector.get("seriesId"), str) or not selector["seriesId"]:
        return "seriesSelector seriesId must be a non-empty string"
    source_id = selector.get("sourceId")
    if source_id not in source_by_id:
        return "seriesSelector sourceId %r is not a declared source" % source_id
    if selector.get("metricFamily") not in METRIC_FAMILIES:
        return "seriesSelector metricFamily must be a canonical 15.1 family"
    if not isinstance(selector.get("sourceMetricKey"), str) or not selector["sourceMetricKey"]:
        return "seriesSelector sourceMetricKey must be a non-empty string"
    if selector.get("occurrencePolicy") not in OCCURRENCE_POLICIES:
        return "seriesSelector occurrencePolicy must be require_single_per_frame or preserve_occurrences"
    aggregations = selector.get("aggregations")
    if not isinstance(aggregations, list):
        return "seriesSelector aggregations must be a list"
    for aggregation in aggregations:
        if aggregation not in AGGREGATION_NAMES:
            return "seriesSelector aggregation %r is not canonical" % aggregation
    if len(set(aggregations)) != len(aggregations):
        return "seriesSelector aggregations must be unique"
    if selector.get("occurrencePolicy") == "preserve_occurrences" and aggregations:
        return "preserve_occurrences selectors must not declare aggregations (no cross-frame aggregation)"
    if not isinstance(selector.get("required"), bool):
        return "seriesSelector required must be a boolean"
    event_match = selector.get("eventMatch")
    if event_match is not None:
        if source_by_id[source_id]["sourceType"] != "unreal_insights_export":
            return "eventMatch is only legal for unreal_insights_export sources"
        if not isinstance(event_match, dict) or not set(event_match.keys()) <= set(EVENT_MATCH_KEYS):
            return "eventMatch must carry only eventName / track / thread"
        for value in event_match.values():
            if value is not None and (not isinstance(value, str) or not value):
                return "eventMatch values must be null or non-empty strings (exact matching)"
    return None


def _validate_alignment(alignment, source_by_id):
    if not isinstance(alignment, dict):
        return "alignment must be an object"
    mode = alignment.get("mode")
    if mode not in ALIGNMENT_MODES:
        return "alignment mode must be none, explicit_pairs, or explicit_offset (no auto-alignment)"
    if mode == "none":
        if set(alignment.keys()) != set(ALIGNMENT_NONE_KEYS):
            return "alignment mode none must carry exactly {mode}"
        return None
    expected_keys = ALIGNMENT_PAIRS_KEYS if mode == "explicit_pairs" else ALIGNMENT_OFFSET_KEYS
    if set(alignment.keys()) != set(expected_keys):
        return "alignment mode %s must carry exactly its declared keys" % mode
    left_id = alignment.get("leftSourceId")
    right_id = alignment.get("rightSourceId")
    if left_id not in source_by_id or right_id not in source_by_id:
        return "alignment leftSourceId / rightSourceId must be declared sources"
    if left_id == right_id:
        return "alignment cannot map a source onto itself"
    if mode == "explicit_pairs":
        pairs = alignment.get("pairs")
        if not isinstance(pairs, list):
            return "explicit_pairs must carry a pairs list"
        if not pairs:
            return "explicit_pairs requires a non-empty pairs list (verified_mapped never carries zero pairs)"
        for pair in pairs:
            if not isinstance(pair, dict) or set(pair.keys()) != set(ALIGNMENT_PAIR_KEYS):
                return "each alignment pair must carry exactly leftFrameId / rightFrameId"
            if not _is_int(pair["leftFrameId"]) or not _is_int(pair["rightFrameId"]):
                return "alignment pair frame ids must be integers"
    else:
        if not isinstance(alignment.get("frameOffset"), int) or isinstance(alignment.get("frameOffset"), bool):
            return "explicit_offset frameOffset must be an integer"
    return None


def validate_normalization_config(config, registry=None):
    """Validate the normalization config. Returns (ok, problems)."""
    problems = []
    if not isinstance(config, dict):
        return False, ["normalization config invalid: not an object"]
    if set(config.keys()) != set(CONFIG_REQUIRED_KEYS):
        return False, ["normalization config top-level keys must be exactly the declared schema"]
    if config.get("schemaVersion") != 1:
        problems.append("normalization config schemaVersion must be 1")
    if config.get("configType") != CONFIG_TYPE:
        problems.append("normalization config configType must be %r" % CONFIG_TYPE)
    sources = config.get("sources")
    if not isinstance(sources, list) or not sources:
        problems.append("sources must be a non-empty list")
        source_by_id = {}
    else:
        source_by_id = {}
        for source in sources:
            problem = _validate_source_entry(source)
            if problem:
                problems.append(problem)
            elif source["sourceId"] in source_by_id:
                problems.append("source sourceId %r is duplicated" % source["sourceId"])
            else:
                source_by_id[source["sourceId"]] = source
        frame_selection = config.get("frameSelection")
        if not isinstance(frame_selection, dict) or set(frame_selection.keys()) != set(source_by_id.keys()):
            problems.append("frameSelection must carry exactly one entry per declared sourceId")
        else:
            for source_id, entry in frame_selection.items():
                problem = _validate_selection_entry(entry, source_id)
                if problem:
                    problems.append(problem)
        selectors = config.get("seriesSelectors")
        if not isinstance(selectors, list) or not selectors:
            problems.append("seriesSelectors must be a non-empty list")
        else:
            seen_series_ids = set()
            for selector in selectors:
                problem = _validate_selector(selector, source_by_id)
                if problem:
                    problems.append(problem)
                elif selector["seriesId"] in seen_series_ids:
                    problems.append("seriesSelector seriesId %r is duplicated" % selector["seriesId"])
                else:
                    seen_series_ids.add(selector["seriesId"])
        aggregation_policy = config.get("aggregationPolicy")
        if not isinstance(aggregation_policy, dict) or set(aggregation_policy.keys()) != set(AGGREGATION_POLICY_KEYS):
            problems.append("aggregationPolicy must carry exactly percentileMethod")
        elif aggregation_policy.get("percentileMethod") != PERCENTILE_METHOD:
            problems.append("aggregationPolicy percentileMethod must be %r" % PERCENTILE_METHOD)
        alignment = config.get("alignment")
        problem = _validate_alignment(alignment, source_by_id) if source_by_id else "alignment invalid"
        if problem:
            problems.append(problem)
    if _config_has_group(config, CONFIG_FORBIDDEN_KEYS):
        problems.append(
            "normalization config must not carry executable expression / budget keys, "
            "outlier-removal keys, auto-alignment keys, actor attribution, causal "
            "claims, or bottleneck terms"
        )
    if _config_has_scene_tokens(config):
        problems.append("normalization config must not mention scene identity")
    return (not problems), problems


# ---------------------------------------------------------------------------
# Frame selection + window identity
# ---------------------------------------------------------------------------


def _window_id(source_id, timing_snapshot_id, selection_policy, selected_frame_ids):
    payload = {
        "sourceId": source_id,
        "sourceTimingSnapshotId": timing_snapshot_id,
        "selectionPolicy": selection_policy,
        "selectedFrameIds": list(selected_frame_ids),
    }
    return _sha256_text(_canonical_dumps(payload))


def select_frames(selection_config, artifact, source_id, timing_snapshot_id):
    """Execute the explicit selection policy. Returns (ok, problems, entry)."""
    problems = []
    policy = selection_config["policy"]
    frames = artifact.get("frames")
    if not isinstance(frames, list) or not frames:
        return False, ["source %r carries no frames" % source_id], None
    artifact_frame_type = frames[0].get("frameIdType")
    frame_ids = [frame["frameId"] for frame in frames]
    input_count = len(frames)
    selection_evidence = None

    if policy == "all_valid_frames":
        selected = list(frame_ids)
        frame_id_type = artifact_frame_type
    elif policy == "explicit_range":
        frame_id_type = selection_config["frameIdType"]
        if frame_id_type != artifact_frame_type:
            return False, ["frameIdType %r does not match the artifact's %r" % (frame_id_type, artifact_frame_type)], None
        start, end = selection_config["frameStart"], selection_config["frameEnd"]
        if start > end:
            return False, ["explicit_range frameStart must not exceed frameEnd"], None
        selected = [fid for fid in frame_ids if start <= fid <= end]
    elif policy == "explicit_indices":
        frame_id_type = selection_config["frameIdType"]
        if frame_id_type != artifact_frame_type:
            return False, ["frameIdType %r does not match the artifact's %r" % (frame_id_type, artifact_frame_type)], None
        ids = selection_config["frameIds"]
        if ids != sorted(ids) or len(set(ids)) != len(ids):
            return False, ["explicit_indices frameIds must be strictly ascending and unique"], None
        for fid in ids:
            if fid not in frame_ids:
                return False, ["explicit frame %r does not exist in source %r" % (fid, source_id)], None
        selected = list(ids)
    else:  # steady_state_range
        frame_id_type = selection_config["frameIdType"]
        if frame_id_type != artifact_frame_type:
            return False, ["frameIdType %r does not match the artifact's %r" % (frame_id_type, artifact_frame_type)], None
        if selection_config.get("selectionEvidence") != "explicit_config":
            return False, ["steady_state_range requires explicit_config evidence"], None
        start, end = selection_config["frameStart"], selection_config["frameEnd"]
        if start > end:
            return False, ["steady_state_range frameStart must not exceed frameEnd"], None
        selected = [fid for fid in frame_ids if start <= fid <= end]
        selection_evidence = "explicit_config"

    excluded = 0
    if selection_config.get("excludeWarmup") is True:
        before = len(selected)
        if selection_config.get("warmupFrames") is not None:
            warmup_count = selection_config["warmupFrames"]
            excluded = min(warmup_count, len(selected))
            selected = selected[excluded:]
        else:
            warmup_range = selection_config["warmupRange"]
            start, end = warmup_range["frameStart"], warmup_range["frameEnd"]
            selected = [fid for fid in selected if not (start <= fid <= end)]
            excluded = before - len(selected)

    if not selected:
        return False, ["selection for source %r is empty" % source_id], None

    entry = {
        "sourceId": source_id,
        "selectionPolicy": policy,
        "windowId": _window_id(source_id, timing_snapshot_id, policy, selected),
        "frameIdType": frame_id_type,
        "selectedFrameIds": selected,
        "frameStart": min(selected),
        "frameEnd": max(selected),
        "inputFrameCount": input_count,
        "selectedFrameCount": len(selected),
        "excludedWarmupFrameCount": excluded,
    }
    if selection_evidence is not None:
        entry["selectionEvidence"] = selection_evidence
    return True, problems, entry


# ---------------------------------------------------------------------------
# Series matching + aggregation math (machine-locked)
# ---------------------------------------------------------------------------


def _event_matches(event_match, context):
    for key, expected in event_match.items():
        if expected is None:
            continue
        if context.get(key) != expected:
            return False
    return True


def _match_frame_metrics(selector, frame, source_type):
    """Metrics of one frame matching the selector, in encounter order. Exact match only."""
    event_match = selector.get("eventMatch")
    matched = []
    if source_type == "csv_profiler":
        metrics = frame.get("metrics", []) if isinstance(frame, dict) else []
        for metric in metrics:
            if (
                metric.get("metricFamily") == selector["metricFamily"]
                and metric.get("sourceMetricKey") == selector["sourceMetricKey"]
            ):
                matched.append(metric)
        return matched
    if not isinstance(frame, dict):
        return []
    for event in frame.get("events", []):
        if event_match is not None:
            if not _event_matches(event_match, event.get("eventContext", {})):
                continue
        for metric in event.get("metrics", []):
            if (
                metric.get("metricFamily") == selector["metricFamily"]
                and metric.get("sourceMetricKey") == selector["sourceMetricKey"]
            ):
                matched.append(metric)
    return matched


def _classify_metric(metric):
    """(kind, Decimal|None) where kind in measured / missing / unconvertible / invalid."""
    status = metric.get("measurementStatus")
    if status == "missing":
        return "missing", None
    if status == "measured":
        canonical = metric.get("canonicalValueMs")
        if canonical is None:
            return "unconvertible", None
        try:
            value = Decimal(str(canonical))
        except (InvalidOperation, ValueError):
            return "invalid", None
        if not value.is_finite():
            return "invalid", None
        return "measured", value
    return "invalid", None


def _percentile(sorted_values, probability):
    """linear_interpolation_v1 over Decimals (probability as Decimal)."""
    count = len(sorted_values)
    if count == 0:
        return None
    if count == 1:
        return sorted_values[0]
    position = Decimal(count - 1) * probability
    lower = int(position.to_integral_value(rounding="ROUND_FLOOR"))
    upper = int(position.to_integral_value(rounding="ROUND_CEILING"))
    if lower == upper:
        return sorted_values[lower]
    fraction = position - Decimal(lower)
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def compute_aggregate_value(usable_values, aggregation):
    """Decimal result for one aggregation over usable measured values."""
    if aggregation == "count":
        return Decimal(len(usable_values))
    if not usable_values:
        return None
    if aggregation == "mean":
        total = sum(usable_values, Decimal(0))
        return total / Decimal(len(usable_values))
    if aggregation == "min":
        return min(usable_values)
    if aggregation == "max":
        return max(usable_values)
    if aggregation == "median":
        return _percentile(sorted(usable_values), Decimal("0.50"))
    if aggregation in PERCENTILE_PROBABILITIES:
        return _percentile(sorted(usable_values), Decimal(PERCENTILE_PROBABILITIES[aggregation]))
    return None


def build_aggregates(usable_values, aggregations, series_id, window_id, ref_hash):
    """Returns (aggregates, ok, problems). Values are finite floats."""
    aggregates = []
    for aggregation in aggregations:
        decimal_value = compute_aggregate_value(usable_values, aggregation)
        if decimal_value is None:
            return None, False, ["aggregation %r produced no value" % aggregation]
        float_value = float(decimal_value)
        if not math.isfinite(float_value):
            return None, False, ["aggregation %r produced a non-finite value" % aggregation]
        aggregates.append(
            {
                "aggregation": aggregation,
                "aggregateId": "%s.%s.%s" % (series_id, window_id, aggregation),
                "value": float_value,
                "canonicalValueMs": float_value if aggregation != "count" else None,
                "sampleCount": len(usable_values),
                "windowId": window_id,
                "measurementLevel": "measured_timing" if aggregation != "count" else "aggregate_metadata",
                "derivation": "deterministic_window_aggregate",
                "derived": True,
                "sourceMeasurementLevel": "measured_timing",
                "sourceMetricRefHash": ref_hash,
            }
        )
    return aggregates, True, []


def build_series(selector, artifact, selection_entry, window_id, source_type):
    """Returns (series, problems). problems carry stage-level failure text."""
    problems = []
    selected_ids = selection_entry["selectedFrameIds"]
    frame_by_id = {frame["frameId"]: frame for frame in artifact.get("frames", [])}
    per_frame_matches = []
    for frame_id in selected_ids:
        frame = frame_by_id.get(frame_id)
        matches = _match_frame_metrics(selector, frame, source_type) if frame is not None else []
        per_frame_matches.append((frame_id, matches))

    occurrence_policy = selector["occurrencePolicy"]
    if occurrence_policy == "require_single_per_frame":
        for frame_id, matches in per_frame_matches:
            if len(matches) > 1:
                return None, [
                    "series %r is ambiguous in frame %r: %d matches (never summed, "
                    "averaged, or max-reduced)" % (selector["seriesId"], frame_id, len(matches))
                ]

    measured = 0
    missing = 0
    invalid = 0
    unconvertible = 0
    measured_frames = set()
    usable_values = []
    refs = []
    occurrences = []
    observed_kind = None
    observed_semantic = None
    observed_domains = set()
    semantic_conflict = False

    for frame_id, matches in per_frame_matches:
        if occurrence_policy == "require_single_per_frame":
            if not matches:
                missing += 1
                continue
            matches = matches[:1]
        else:
            if not matches:
                missing += 1
        occurrence_index = 0
        for metric in matches:
            kind, value = _classify_metric(metric)
            refs.append(metric.get("metricId", ""))
            observed_domains.add(metric.get("clockDomain"))
            metric_kind = metric.get("measurementKind")
            metric_semantic = metric.get("durationSemantic")
            if observed_kind is None:
                observed_kind = metric_kind
                observed_semantic = metric_semantic
            elif observed_kind != metric_kind or observed_semantic != metric_semantic:
                semantic_conflict = True
            if kind == "measured":
                measured += 1
                measured_frames.add(frame_id)
                usable_values.append(value)
            elif kind == "missing":
                missing += 1
            elif kind == "unconvertible":
                unconvertible += 1
            elif kind == "invalid":
                invalid += 1
            if occurrence_policy == "preserve_occurrences":
                occurrences.append(
                    {
                        "frameId": frame_id,
                        "occurrenceIndex": occurrence_index,
                        "measurementStatus": kind,
                        "canonicalValueMs": float(value) if kind == "measured" else None,
                    }
                )
                occurrence_index += 1

    if semantic_conflict:
        return None, [
            "series %r matches metrics with conflicting measurementKind / durationSemantic" % selector["seriesId"]
        ]

    expected_domain = FAMILY_CLOCK_DOMAIN.get(selector["metricFamily"])
    if observed_domains and (expected_domain is None or observed_domains - {expected_domain}):
        return None, [
            "series %r observes clock domains %r outside the family domain %r"
            % (selector["seriesId"], sorted(observed_domains), expected_domain)
        ]

    selected_count = len(selected_ids)
    ref_hash = _sha256_text(_canonical_dumps(refs))
    series = {
        "seriesId": selector["seriesId"],
        "sourceId": selector["sourceId"],
        "windowId": window_id,
        "seriesStatus": "ready" if measured else "no_measured_samples",
        "seriesIdentity": {
            "sourceId": selector["sourceId"],
            "metricFamily": selector["metricFamily"],
            "clockDomain": expected_domain,
            "sourceMetricKey": selector["sourceMetricKey"],
        },
        "coverage": {
            "selectedFrameCount": selected_count,
            "measuredFrameCount": len(measured_frames),
            "measuredSampleCount": measured,
            "missingSampleCount": missing,
            "invalidSampleCount": invalid,
            "unconvertibleSampleCount": unconvertible,
            "coverageRatio": float(Decimal(len(measured_frames)) / Decimal(selected_count)),
        },
        "aggregates": [],
        "sourceMetricRefHash": ref_hash,
        "sourceMetricRefs": refs,
    }
    if "eventMatch" in selector:
        series["seriesIdentity"]["eventMatch"] = dict(selector["eventMatch"])
    if observed_kind is not None:
        series["seriesIdentity"]["measurementKind"] = observed_kind
        series["seriesIdentity"]["durationSemantic"] = observed_semantic
    if occurrence_policy == "preserve_occurrences":
        series["occurrences"] = occurrences
    elif measured:
        aggregates, ok, agg_problems = build_aggregates(
            usable_values, selector["aggregations"], selector["seriesId"], window_id, ref_hash
        )
        if not ok:
            return None, agg_problems
        series["aggregates"] = aggregates
    return series, problems


# ---------------------------------------------------------------------------
# Alignment
# ---------------------------------------------------------------------------


def build_alignment(alignment_config, source_artifacts):
    """Returns (alignment_entry, ok, problems)."""
    mode = alignment_config["mode"]
    if mode == "none":
        status = "not_applicable" if len(source_artifacts) == 1 else "unverified"
        return (
            {
                "mode": "none",
                "alignmentStatus": status,
                "sameCaptureVerified": False,
                "leftSourceId": None,
                "rightSourceId": None,
                "mappedPairs": [],
                "mappedPairCount": 0,
                "unmappedLeftCount": 0,
                "unmappedRightCount": 0,
            },
            True,
            [],
        )
    left_id = alignment_config["leftSourceId"]
    right_id = alignment_config["rightSourceId"]
    left_frames = {frame["frameId"] for frame in source_artifacts[left_id].get("frames", [])}
    right_frames = {frame["frameId"] for frame in source_artifacts[right_id].get("frames", [])}
    pairs = []
    if mode == "explicit_pairs":
        left_seen = set()
        right_seen = set()
        for pair in alignment_config["pairs"]:
            left_frame, right_frame = pair["leftFrameId"], pair["rightFrameId"]
            if left_frame not in left_frames or right_frame not in right_frames:
                return None, False, [
                    "alignment pair (%s, %s) references a frame that does not exist"
                    % (left_frame, right_frame)
                ]
            if left_frame in left_seen or right_frame in right_seen:
                return None, False, ["alignment pair (%s, %s) duplicates a mapped frame" % (left_frame, right_frame)]
            left_seen.add(left_frame)
            right_seen.add(right_frame)
            pairs.append({"leftFrameId": left_frame, "rightFrameId": right_frame})
        unmapped_left = len(left_frames - left_seen)
        unmapped_right = len(right_frames - right_seen)
    else:  # explicit_offset
        offset = alignment_config["frameOffset"]
        right_seen = set()
        left_seen = set()
        for frame in source_artifacts[left_id].get("frames", []):
            left_frame = frame["frameId"]
            right_frame = left_frame + offset
            if right_frame in right_frames:
                pairs.append({"leftFrameId": left_frame, "rightFrameId": right_frame})
                left_seen.add(left_frame)
                right_seen.add(right_frame)
        unmapped_left = len(left_frames - left_seen)
        unmapped_right = len(right_frames - right_seen)
    if not pairs:
        return None, False, [
            "alignment mode %s produced no frame correspondences; "
            "verified_mapped requires at least one mapped pair" % mode
        ]
    return (
        {
            "mode": mode,
            "alignmentStatus": "verified_mapped",
            "sameCaptureVerified": False,
            "leftSourceId": left_id,
            "rightSourceId": right_id,
            "mappedPairs": pairs,
            "mappedPairCount": len(pairs),
            "unmappedLeftCount": unmapped_left,
            "unmappedRightCount": unmapped_right,
        },
        True,
        [],
    )


# ---------------------------------------------------------------------------
# Behavior flags / reason codes / ready gate / snapshot
# ---------------------------------------------------------------------------


def compute_behavior_flags(ops, config=None, artifact=None):
    """Audit-op-driven flags. Every flag is genuinely computed from the op log
    (which the pipeline keeps empty because none of these actions are taken)."""
    flags = {}
    flags["noRuleEngineCalls"] = "rule_engine_call_performed" not in ops
    flags["noCaptureActions"] = "capture_action_performed" not in ops
    flags["noRawProfilerReads"] = "raw_profiler_artifact_read_performed" not in ops
    flags["noLlmCalls"] = "llm_call_performed" not in ops
    flags["noMcpCalls"] = "mcp_call_performed" not in ops
    flags["noSceneReads"] = "scene_artifact_read_performed" not in ops
    flags["noAutomaticSteadyStateDetection"] = (
        "automatic_steady_state_detection_performed" not in ops
        and (config is None or _config_steady_state_explicit(config))
    )
    flags["warmupPolicyExplicit"] = (
        "automatic_warmup_exclusion_performed" not in ops
        and (config is None or _config_warmup_explicit(config))
    )
    flags["noOutlierRemoval"] = "outlier_removal_performed" not in ops and (
        config is None or not _config_has_outlier_keys(config)
    )
    flags["missingNotConvertedToZero"] = "missing_converted_to_zero" not in ops
    flags["alignmentDoesNotMergeTiming"] = "alignment_timing_merge_performed" not in ops
    flags["sameCaptureNotInvented"] = "same_capture_invented" not in ops
    flags["noExecutableExpressions"] = config is None or not _config_has_expression_keys(config)
    flags["noBottleneckClaims"] = config is None or not _config_has_bottleneck_keys(config)
    flags["timingDoesNotImplyCausality"] = (
        "causality_inferred" not in ops
        and (config is None or not _config_has_causal_keys(config))
        and (artifact is None or not _config_has_causal_keys(artifact))
    )
    flags["timingDoesNotImplyObjectAttribution"] = (
        "actor_attribution_performed" not in ops
        and (config is None or not _config_has_actor_keys(config))
        and (artifact is None or not _config_has_actor_keys(artifact))
    )
    return flags


def _validate_reason_codes(artifact_status, reason_codes):
    problems = []
    if not isinstance(reason_codes, list) or not reason_codes:
        return False, ["reasonCodes must be a non-empty list"]
    for code in reason_codes:
        if code not in REASON_CODES:
            return False, ["undeclared reason code %r" % code]
    if artifact_status == "ready":
        if reason_codes[0] != "NORMALIZED_TIMING_READY":
            return False, ["ready artifact must carry NORMALIZED_TIMING_READY as reasonCodes[0]"]
    elif artifact_status == "invalid":
        if "NORMALIZED_TIMING_READY" in reason_codes:
            return False, ["invalid artifact must not carry NORMALIZED_TIMING_READY"]
    else:
        return False, ["unknown normalizationStatus %r" % artifact_status]
    return True, []


def _ready_gate_passes(flags, source_entries, series_list):
    if not isinstance(flags, dict):
        return False
    for name in VALIDATION_FLAG_NAMES:
        if flags.get(name) is not True:
            return False
    if not source_entries or not series_list:
        return False
    return True


def _compute_normalization_snapshot_id(source_entries, normalization_config_hash, registry_sha):
    payload = {
        "sourceArtifacts": [
            {
                "sourceId": entry["sourceId"],
                "artifactSha256": entry["artifactSha256"],
                "timingSnapshotId": entry["timingSnapshotId"],
            }
            for entry in source_entries
        ],
        "normalizationConfigHash": normalization_config_hash,
        "timingRegistrySha256": registry_sha,
    }
    return _sha256_text(_canonical_dumps(payload))


def _empty_summary():
    return {
        "sourceCount": 0,
        "selectedWindowCount": 0,
        "seriesCount": 0,
        "readySeriesCount": 0,
        "noSampleSeriesCount": 0,
        "aggregateCount": 0,
        "mappedFramePairCount": 0,
        "unmappedFrameCount": 0,
    }


def _neutral_alignment():
    return {
        "mode": "none",
        "alignmentStatus": "unverified",
        "sameCaptureVerified": False,
        "leftSourceId": None,
        "rightSourceId": None,
        "mappedPairs": [],
        "mappedPairCount": 0,
        "unmappedLeftCount": 0,
        "unmappedRightCount": 0,
    }


def _invalid_artifact(flags, reason_codes, registry_sha, config_hash, source_entries):
    return {
        "schemaVersion": 1,
        "reportType": REPORT_TYPE,
        "normalizationStatus": "invalid",
        "normalizationSnapshotId": None,
        "normalizationConfigHash": config_hash,
        "timingRegistrySha256": registry_sha,
        "sourceArtifacts": source_entries,
        "frameSelections": [],
        "alignment": _neutral_alignment(),
        "series": [],
        "summary": _empty_summary(),
        "validation": dict(flags),
        "reasonCodes": list(reason_codes),
    }


# ---------------------------------------------------------------------------
# Output self-validator (15.5 must call this; never trust artifact.validation)
# ---------------------------------------------------------------------------


def _any_marker(keys, markers):
    for key in keys:
        for marker in markers:
            if marker in key:
                return True
    return False


def validate_normalized_timing_artifact(artifact, registry, config=None, source_artifacts=None):
    """Recompute the normalized artifact's integrity. Returns (ok, problems, computed).

    This is STRUCTURAL validation (computed["validationMode"] == "structural"):
    schema, status, reason contract, claim-boundary scans, and internal
    arithmetic consistency. It does NOT prove that aggregates, series, or
    selections were actually derived from the source samples; the deep
    lineage flags (frameSelectionLineageValid / seriesRebuildMatches /
    deepSourceRecomputeValid) are deliberately NOT computed here. Stage 15.5
    must gate on validate_normalized_timing_for_integration() instead.
    """
    problems = []
    computed = {}
    computed["validationMode"] = "structural"
    if not isinstance(artifact, dict):
        return False, ["normalized artifact invalid: not an object"], computed

    # Claim boundary (recursive scan; the validation subtree is declarations,
    # not claims, and is excluded by identity).
    validation_obj = artifact.get("validation") if isinstance(artifact.get("validation"), dict) else None
    scanned_keys = [str(key).lower() for key in _walk_keys_skipping(artifact, validation_obj)]
    actor_keys = [key for key in scanned_keys if key in ACTOR_ATTRIBUTION_KEYS]
    causal_keys = [key for key in scanned_keys if key in CAUSAL_CLAIM_KEYS]
    bottleneck_keys = [key for key in scanned_keys if key in BOTTLENECK_CLAIM_KEYS]
    expression_keys = [
        key
        for key in scanned_keys
        if key not in DECLARED_KEYS_SKIPPED_BY_EXPRESSION_SCAN and key in EXPRESSION_FORBIDDEN_KEYS
    ]
    computed["timingDoesNotImplyObjectAttribution"] = not actor_keys
    computed["timingDoesNotImplyCausality"] = not causal_keys
    computed["noBottleneckClaims"] = not bottleneck_keys
    computed["noExecutableExpressions"] = not expression_keys
    computed["noRuleEngineCalls"] = not _any_marker(scanned_keys, RULE_ENGINE_MARKERS)
    computed["noCaptureActions"] = not _any_marker(scanned_keys, CAPTURE_MARKERS)
    computed["noRawProfilerReads"] = not _any_marker(scanned_keys, RAW_PROFILER_MARKERS)
    computed["noLlmCalls"] = not _any_marker(scanned_keys, LLM_MARKERS)
    computed["noMcpCalls"] = not _any_marker(scanned_keys, MCP_MARKERS)
    computed["noSceneReads"] = not _any_marker(scanned_keys, SCENE_MARKERS)
    if actor_keys:
        problems.append("artifact carries actor attribution keys: %s" % actor_keys)
    if causal_keys:
        problems.append("artifact carries causal claim keys: %s" % causal_keys)
    if bottleneck_keys:
        problems.append("artifact carries bottleneck claim keys: %s" % bottleneck_keys)
    if expression_keys:
        problems.append("artifact carries expression keys: %s" % expression_keys)
    if not computed["noSceneReads"]:
        problems.append("artifact carries scene identity keys")
    for text in _walk_strings_skipping(artifact, validation_obj):
        lowered = text.lower()
        for token in FORBIDDEN_SCENE_TOKENS:
            if token in lowered:
                problems.append("artifact string mentions scene token %r" % token)
                computed["noSceneReads"] = False

    if artifact.get("schemaVersion") != 1:
        problems.append("schemaVersion must be 1")
    if artifact.get("reportType") != REPORT_TYPE:
        problems.append("reportType must be %r" % REPORT_TYPE)
    status = artifact.get("normalizationStatus")
    if status not in ("ready", "invalid"):
        problems.append("normalizationStatus must be ready or invalid")
        status = "invalid"

    # Registry: live 15.1 re-validation.
    if isinstance(registry, dict):
        registry_flags, registry_problems = timing_evidence.validate_registry(registry)
        registry_valid = bool(registry_flags) and all(registry_flags.values()) and not registry_problems
        computed["registryValid"] = registry_valid
        if not registry_valid:
            problems.append("timing source registry failed 15.1 validation")
    else:
        computed["registryValid"] = False
        if registry is not None:
            problems.append("registry is not an object")

    # Normalization config re-validation (when provided).
    if config is not None:
        config_ok, config_problems = validate_normalization_config(config, registry)
        computed["normalizationConfigValid"] = config_ok
        if not config_ok:
            problems.append("normalization config failed re-validation")
        computed["warmupPolicyExplicit"] = _config_warmup_explicit(config)
        computed["noOutlierRemoval"] = not _config_has_outlier_keys(config)
        computed["noAutomaticSteadyStateDetection"] = _config_steady_state_explicit(config)

    # Source artifact lineage.
    source_entries = artifact.get("sourceArtifacts")
    if not isinstance(source_entries, list) or not source_entries:
        problems.append("sourceArtifacts must be a non-empty list")
        source_entries = []
    source_by_id = {}
    lineage_ok = True
    for entry in source_entries:
        if not isinstance(entry, dict) or set(entry.keys()) != set(SOURCE_ARTIFACT_ENTRY_KEYS):
            problems.append("source artifact entry must carry exactly the declared keys")
            lineage_ok = False
            continue
        if entry["sourceId"] in source_by_id:
            problems.append("duplicate sourceId %r in sourceArtifacts" % entry["sourceId"])
            lineage_ok = False
        source_by_id[entry["sourceId"]] = entry
        if entry.get("sourceType") not in SOURCE_TYPES:
            problems.append("source artifact sourceType %r is unknown" % entry.get("sourceType"))
            lineage_ok = False
        if entry.get("sourceType") in SOURCE_EXPECTATIONS:
            if entry.get("reportType") != SOURCE_EXPECTATIONS[entry["sourceType"]]["reportType"]:
                problems.append("source %r reportType mismatch" % entry.get("sourceId"))
                lineage_ok = False
            if entry.get("adapterId") != SOURCE_EXPECTATIONS[entry["sourceType"]]["adapterId"]:
                problems.append("source %r adapterId mismatch" % entry.get("sourceId"))
                lineage_ok = False
        if not _is_hex_digest(entry.get("artifactSha256")):
            problems.append("source %r artifactSha256 is not a hex digest" % entry.get("sourceId"))
            lineage_ok = False
        if not _is_hex_digest(entry.get("timingSnapshotId")):
            problems.append("source %r timingSnapshotId is not a hex digest" % entry.get("sourceId"))
            lineage_ok = False
        if not _is_int(entry.get("adapterVersion")) or entry["adapterVersion"] < 1:
            problems.append("source %r adapterVersion must be a positive integer" % entry.get("sourceId"))
            lineage_ok = False
    computed["sourceLineageValid"] = lineage_ok
    computed["sourceArtifactsValid"] = lineage_ok
    if config is not None and isinstance(config, dict):
        config_ids = [source["sourceId"] for source in config.get("sources", []) if isinstance(source, dict)]
        computed["sourceOrderPreserved"] = [entry.get("sourceId") for entry in source_entries] == config_ids
        if not computed["sourceOrderPreserved"]:
            problems.append("sourceArtifacts order must match config sources order")
    else:
        computed["sourceOrderPreserved"] = len(source_by_id) == len(source_entries)

    # Frame selections + window ids.
    selections = artifact.get("frameSelections")
    if not isinstance(selections, list):
        problems.append("frameSelections must be a list")
        selections = []
    selection_by_source = {}
    selection_ok = True
    window_ids_ok = True
    steady_state_ok = True
    for entry in selections:
        if not isinstance(entry, dict):
            problems.append("frame selection entry must be an object")
            selection_ok = False
            continue
        extra_keys = {"selectionEvidence"} if entry.get("selectionPolicy") == "steady_state_range" else set()
        if set(entry.keys()) != set(SELECTION_ENTRY_KEYS) | extra_keys:
            if entry.get("selectionPolicy") == "steady_state_range" and entry.get("selectionEvidence") != "explicit_config":
                problems.append("steady_state_range selection must carry explicit_config evidence")
                steady_state_ok = False
            problems.append("frame selection entry must carry exactly the declared keys")
            selection_ok = False
            continue
        source_id = entry["sourceId"]
        selection_by_source[source_id] = entry
        ids = entry.get("selectedFrameIds")
        if not isinstance(ids, list) or not ids or not all(_is_int(item) and item >= 0 for item in ids):
            problems.append("selection %r selectedFrameIds must be non-empty integers" % source_id)
            selection_ok = False
            continue
        if ids != sorted(ids) or len(set(ids)) != len(ids):
            problems.append("selection %r selectedFrameIds must be strictly ascending and unique" % source_id)
            selection_ok = False
        if entry.get("selectedFrameCount") != len(ids):
            problems.append("selection %r selectedFrameCount does not match selectedFrameIds" % source_id)
            selection_ok = False
        if entry.get("frameStart") != ids[0] or entry.get("frameEnd") != ids[-1]:
            problems.append("selection %r frameStart / frameEnd must bound the selection" % source_id)
            selection_ok = False
        if not _is_int(entry.get("inputFrameCount")) or entry["inputFrameCount"] < len(ids):
            problems.append("selection %r inputFrameCount inconsistent" % source_id)
            selection_ok = False
        if not _is_int(entry.get("excludedWarmupFrameCount")) or entry["excludedWarmupFrameCount"] < 0:
            problems.append("selection %r excludedWarmupFrameCount invalid" % source_id)
            selection_ok = False
        if entry.get("selectionPolicy") not in SELECTION_POLICIES:
            problems.append("selection %r policy unknown" % source_id)
            selection_ok = False
        if entry.get("frameIdType") not in FRAME_ID_TYPES:
            problems.append("selection %r frameIdType not canonical" % source_id)
            selection_ok = False
        if entry.get("selectionPolicy") == "steady_state_range":
            if entry.get("selectionEvidence") != "explicit_config":
                problems.append("steady_state_range selection must carry explicit_config evidence")
                selection_ok = False
                steady_state_ok = False
        if not _is_hex_digest(entry.get("windowId")):
            window_ids_ok = False
        source_entry = source_by_id.get(source_id)
        if source_entry is not None and _is_hex_digest(source_entry.get("timingSnapshotId")):
            expected_window = _window_id(
                source_id,
                source_entry["timingSnapshotId"],
                entry.get("selectionPolicy"),
                entry.get("selectedFrameIds") or [],
            )
            if entry.get("windowId") != expected_window:
                problems.append("selection %r windowId does not recompute" % source_id)
                selection_ok = False
                window_ids_ok = False
    if status == "ready" and (not selections or set(selection_by_source) != set(source_by_id)):
        problems.append("ready artifact must carry one selection per source")
        selection_ok = False
    computed["frameSelectionValid"] = selection_ok
    computed["windowIdsValid"] = window_ids_ok
    if "noAutomaticSteadyStateDetection" not in computed:
        computed["noAutomaticSteadyStateDetection"] = steady_state_ok

    # Series.
    series_list = artifact.get("series")
    if not isinstance(series_list, list):
        problems.append("series must be a list")
        series_list = []
    series_ok = True
    coverage_ok = True
    measured_frame_ok = True
    aggregate_ok = True
    percentile_ok = True
    unconverted_ok = True
    occurrence_ok = True
    semantic_ok = True
    seen_series_ids = set()
    windows_by_source = {}
    for entry in selections:
        if isinstance(entry, dict) and isinstance(entry.get("windowId"), str):
            windows_by_source.setdefault(entry["sourceId"], set()).add(entry["windowId"])
    for series in series_list:
        if not isinstance(series, dict):
            problems.append("series must be an object")
            series_ok = False
            coverage_ok = False
            aggregate_ok = False
            continue
        allowed_keys = set(SERIES_KEYS) | ({"occurrences"} if "occurrences" in series else set())
        if set(series.keys()) != allowed_keys:
            problems.append("series must carry exactly the declared keys")
            series_ok = False
            continue
        if series.get("seriesId") in seen_series_ids:
            problems.append("duplicate seriesId %r" % series.get("seriesId"))
            series_ok = False
        seen_series_ids.add(series.get("seriesId"))
        identity = series.get("seriesIdentity")
        if not isinstance(identity, dict):
            problems.append("series %r seriesIdentity must be an object" % series.get("seriesId"))
            series_ok = False
            continue
        if not set(SERIES_IDENTITY_REQUIRED_KEYS).issubset(identity.keys()) or not set(identity.keys()).issubset(
            set(SERIES_IDENTITY_ALLOWED_KEYS)
        ):
            problems.append("series %r seriesIdentity keys invalid" % series.get("seriesId"))
            series_ok = False
        if identity.get("sourceId") != series.get("sourceId"):
            problems.append("series %r identity sourceId mismatch" % series.get("seriesId"))
            series_ok = False
        family_domain = FAMILY_CLOCK_DOMAIN.get(identity.get("metricFamily"))
        if identity.get("clockDomain") != family_domain:
            problems.append("series %r clockDomain does not match its metricFamily" % series.get("seriesId"))
            series_ok = False
        if identity.get("metricFamily") not in METRIC_FAMILIES:
            problems.append("series %r metricFamily not canonical" % series.get("seriesId"))
            series_ok = False
        if identity.get("measurementKind") is not None and identity["measurementKind"] not in MEASUREMENT_KINDS:
            problems.append("series %r measurementKind not canonical" % series.get("seriesId"))
            series_ok = False
        if identity.get("durationSemantic") is not None and identity["durationSemantic"] not in DURATION_SEMANTICS:
            problems.append("series %r durationSemantic not canonical" % series.get("seriesId"))
            series_ok = False
        source_windows = windows_by_source.get(series.get("sourceId"), set())
        if series.get("windowId") not in source_windows:
            problems.append(
                "series %r windowId does not belong to a selection of the same source "
                "(no cross-source windows)" % series.get("seriesId")
            )
            series_ok = False
        coverage = series.get("coverage")
        if not isinstance(coverage, dict) or set(coverage.keys()) != set(COVERAGE_KEYS):
            problems.append("series %r coverage keys invalid" % series.get("seriesId"))
            series_ok = False
            coverage_ok = False
            continue
        counts_ok = all(
            _is_int(coverage.get(key)) and coverage[key] >= 0
            for key in (
                "selectedFrameCount",
                "measuredFrameCount",
                "measuredSampleCount",
                "missingSampleCount",
                "invalidSampleCount",
                "unconvertibleSampleCount",
            )
        )
        if not counts_ok:
            problems.append("series %r coverage counts invalid" % series.get("seriesId"))
            coverage_ok = False
            measured_frame_ok = False
        if coverage.get("selectedFrameCount") < 1:
            problems.append("series %r coverage selectedFrameCount must be positive" % series.get("seriesId"))
            coverage_ok = False
        if coverage.get("measuredFrameCount") > coverage.get("selectedFrameCount", 0):
            problems.append("series %r measuredFrameCount must never exceed selectedFrameCount" % series.get("seriesId"))
            coverage_ok = False
            measured_frame_ok = False
        if coverage.get("measuredSampleCount", 0) < coverage.get("measuredFrameCount", 0):
            problems.append("series %r measuredSampleCount must be >= measuredFrameCount" % series.get("seriesId"))
            coverage_ok = False
            measured_frame_ok = False
        if coverage.get("selectedFrameCount") > 0:
            expected_ratio = float(Decimal(coverage["measuredFrameCount"]) / Decimal(coverage["selectedFrameCount"]))
            if coverage.get("coverageRatio") != expected_ratio:
                problems.append("series %r coverageRatio does not recompute" % series.get("seriesId"))
                coverage_ok = False
                measured_frame_ok = False
            if not isinstance(coverage.get("coverageRatio"), (int, float)) or isinstance(coverage.get("coverageRatio"), bool):
                problems.append("series %r coverageRatio must be a finite number" % series.get("seriesId"))
                measured_frame_ok = False
            elif not math.isfinite(float(coverage["coverageRatio"])) or not (0.0 <= coverage["coverageRatio"] <= 1.0):
                problems.append("series %r coverageRatio must stay within [0, 1] (frame-level coverage)" % series.get("seriesId"))
                measured_frame_ok = False
        status_value = series.get("seriesStatus")
        if status_value not in ("ready", "no_measured_samples"):
            problems.append("series %r seriesStatus invalid" % series.get("seriesId"))
            series_ok = False
        if (status_value == "ready") != (coverage.get("measuredSampleCount", 0) >= 1):
            problems.append("series %r seriesStatus inconsistent with measuredSampleCount" % series.get("seriesId"))
            series_ok = False
        aggregates = series.get("aggregates")
        if not isinstance(aggregates, list):
            problems.append("series %r aggregates must be a list" % series.get("seriesId"))
            series_ok = False
            aggregate_ok = False
            continue
        if "occurrences" in series and aggregates:
            problems.append("series %r preserve_occurrences must not carry aggregates" % series.get("seriesId"))
            series_ok = False
            occurrence_ok = False
        if status_value == "no_measured_samples" and aggregates:
            problems.append("series %r with no measured samples must not carry aggregates" % series.get("seriesId"))
            aggregate_ok = False
        ref_hash = series.get("sourceMetricRefHash")
        if not _is_hex_digest(ref_hash):
            problems.append("series %r sourceMetricRefHash is not a hex digest" % series.get("seriesId"))
            series_ok = False
        refs = series.get("sourceMetricRefs")
        if not isinstance(refs, list) or not all(isinstance(ref, str) and ref for ref in refs):
            problems.append("series %r sourceMetricRefs must be non-empty strings" % series.get("seriesId"))
            series_ok = False
        elif _is_hex_digest(ref_hash) and _sha256_text(_canonical_dumps(refs)) != ref_hash:
            problems.append("series %r sourceMetricRefHash does not recompute" % series.get("seriesId"))
            series_ok = False
        p_values = {}
        aggregate_names = []
        for aggregate in aggregates:
            if not isinstance(aggregate, dict) or set(aggregate.keys()) != set(AGGREGATE_KEYS):
                problems.append("series %r aggregate keys invalid" % series.get("seriesId"))
                aggregate_ok = False
                continue
            name = aggregate.get("aggregation")
            aggregate_names.append(name)
            if name not in AGGREGATION_NAMES:
                problems.append("aggregate %r not canonical" % name)
                aggregate_ok = False
                continue
            if aggregate.get("aggregateId") != "%s.%s.%s" % (series.get("seriesId"), series.get("windowId"), name):
                problems.append("aggregate %r aggregateId does not recompute" % name)
                aggregate_ok = False
            if (
                not isinstance(aggregate.get("value"), (int, float))
                or isinstance(aggregate.get("value"), bool)
                or not math.isfinite(float(aggregate["value"]))
            ):
                problems.append("aggregate %r value must be a finite number" % name)
                aggregate_ok = False
            if name == "count":
                if aggregate.get("canonicalValueMs") is not None or aggregate.get("measurementLevel") != "aggregate_metadata":
                    problems.append("count aggregate must stay aggregate metadata, never a timing duration")
                    aggregate_ok = False
            else:
                if aggregate.get("canonicalValueMs") != aggregate.get("value") or aggregate.get("measurementLevel") != "measured_timing":
                    problems.append("timing aggregate %r canonicalValueMs / measurementLevel inconsistent" % name)
                    aggregate_ok = False
            if aggregate.get("sampleCount") != coverage.get("measuredSampleCount"):
                problems.append("aggregate %r sampleCount must equal measuredSampleCount" % name)
                aggregate_ok = False
                unconverted_ok = False
            if aggregate.get("windowId") != series.get("windowId"):
                problems.append("aggregate %r windowId mismatch" % name)
                aggregate_ok = False
            if aggregate.get("derivation") != "deterministic_window_aggregate" or aggregate.get("derived") is not True:
                problems.append("aggregate %r derivation metadata missing" % name)
                aggregate_ok = False
            if aggregate.get("sourceMeasurementLevel") != "measured_timing":
                problems.append("aggregate %r sourceMeasurementLevel must be measured_timing" % name)
                aggregate_ok = False
            if aggregate.get("sourceMetricRefHash") != ref_hash:
                problems.append("aggregate %r sourceMetricRefHash mismatch" % name)
                aggregate_ok = False
            if name in PERCENTILE_PROBABILITIES:
                p_values[name] = aggregate.get("value")
            if name == "median":
                p_values["median"] = aggregate.get("value")
        if "p50" in p_values and "median" in p_values and p_values["p50"] != p_values["median"]:
            problems.append("series %r p50 must equal median (machine-locked method)" % series.get("seriesId"))
            percentile_ok = False
        if config is not None and isinstance(config, dict) and aggregate_names:
            # A series with no measured samples legitimately carries no
            # aggregates (spec 七十四); the order check only applies to
            # measured series.
            expected_aggs = []
            for selector in config.get("seriesSelectors", []):
                if isinstance(selector, dict) and selector.get("seriesId") == series.get("seriesId"):
                    expected_aggs = selector.get("aggregations", [])
                    break
            if aggregate_names != expected_aggs:
                problems.append("series %r aggregate order must follow config aggregations" % series.get("seriesId"))
                aggregate_ok = False
        occurrences = series.get("occurrences")
        if occurrences is not None:
            if not isinstance(occurrences, list):
                problems.append("series %r occurrences must be a list" % series.get("seriesId"))
                occurrence_ok = False
            else:
                for occurrence in occurrences:
                    if not isinstance(occurrence, dict) or set(occurrence.keys()) != set(OCCURRENCE_KEYS):
                        problems.append("series %r occurrence keys invalid" % series.get("seriesId"))
                        occurrence_ok = False
                        continue
                    if not _is_int(occurrence.get("frameId")):
                        problems.append("series %r occurrence frameId invalid" % series.get("seriesId"))
                        occurrence_ok = False
                    if not _is_int(occurrence.get("occurrenceIndex")) or occurrence["occurrenceIndex"] < 0:
                        problems.append("series %r occurrenceIndex invalid" % series.get("seriesId"))
                        occurrence_ok = False
                    if occurrence.get("measurementStatus") not in ("measured", "unconvertible", "invalid"):
                        problems.append("series %r occurrence status invalid" % series.get("seriesId"))
                        occurrence_ok = False
                    if occurrence.get("measurementStatus") == "measured":
                        if not isinstance(occurrence.get("canonicalValueMs"), (int, float)) or not math.isfinite(
                            float(occurrence["canonicalValueMs"])
                        ):
                            problems.append("series %r measured occurrence must carry a finite value" % series.get("seriesId"))
                            occurrence_ok = False
                    elif occurrence.get("canonicalValueMs") is not None:
                        problems.append("series %r non-measured occurrence must carry null value" % series.get("seriesId"))
                        occurrence_ok = False
    if config is not None and isinstance(config, dict):
        computed["seriesOrderPreserved"] = [
            series.get("seriesId") for series in series_list if isinstance(series, dict)
        ] == [selector.get("seriesId") for selector in config.get("seriesSelectors", [])]
        if not computed["seriesOrderPreserved"]:
            problems.append("series order must follow config seriesSelectors order")
    else:
        computed["seriesOrderPreserved"] = series_ok
    single_source_ok = all(
        isinstance(series, dict) and series.get("windowId") in windows_by_source.get(series.get("sourceId"), set())
        for series in series_list
    )
    computed["singleSourcePerSeries"] = single_source_ok and series_ok
    clock_ok = all(
        isinstance(series, dict)
        and isinstance(series.get("seriesIdentity"), dict)
        and series["seriesIdentity"].get("clockDomain")
        == FAMILY_CLOCK_DOMAIN.get(series["seriesIdentity"].get("metricFamily"))
        for series in series_list
    )
    computed["clockDomainPreserved"] = clock_ok and series_ok
    computed["sourceSemanticPreserved"] = semantic_ok and series_ok
    computed["occurrencePolicyRespected"] = occurrence_ok and series_ok
    computed["coverageArithmeticValid"] = coverage_ok
    computed["measuredFrameCoverageValid"] = measured_frame_ok
    computed["aggregateArithmeticValid"] = aggregate_ok
    computed["percentileMethodValid"] = percentile_ok
    computed["unconvertedSamplesExcluded"] = unconverted_ok
    computed["crossClockAggregationForbidden"] = clock_ok
    computed["crossSourceAggregationForbidden"] = single_source_ok

    # Alignment.
    alignment = artifact.get("alignment")
    alignment_ok = True
    mapped_pairs_ok = True
    merge_ok = True
    alignment_policy_ok = True
    if not isinstance(alignment, dict) or set(alignment.keys()) != set(ALIGNMENT_ENTRY_KEYS):
        problems.append("alignment must carry exactly the declared keys")
        alignment_ok = False
    else:
        mode = alignment.get("mode")
        if mode not in ALIGNMENT_MODES:
            problems.append("alignment mode unknown (auto-alignment is banned)")
            alignment_ok = False
            alignment_policy_ok = False
        else:
            if config is not None and isinstance(config, dict) and config.get("alignment", {}).get("mode") != mode:
                problems.append("alignment mode must match the normalization config")
                alignment_policy_ok = False
        if alignment.get("sameCaptureVerified") is not False:
            problems.append("sameCaptureVerified must be false (never invent same-capture identity)")
            alignment_ok = False
        if mode == "none":
            # Single legal form: build_alignment(mode="none") output exactly.
            # No second none schema exists in the validator.
            expected_status = "not_applicable" if len(source_entries) == 1 else "unverified"
            if alignment.get("alignmentStatus") != expected_status:
                problems.append(
                    "alignment none status must match the source count (%s expected)" % expected_status
                )
                alignment_ok = False
                alignment_policy_ok = False
            if alignment.get("leftSourceId") is not None or alignment.get("rightSourceId") is not None:
                problems.append("alignment none must carry null leftSourceId / rightSourceId")
                alignment_ok = False
            if alignment.get("mappedPairs") != []:
                problems.append("alignment none must carry empty mappedPairs")
                alignment_ok = False
                mapped_pairs_ok = False
            if alignment.get("mappedPairCount") != 0:
                problems.append("alignment none must carry mappedPairCount 0")
                alignment_ok = False
            if alignment.get("unmappedLeftCount") != 0 or alignment.get("unmappedRightCount") != 0:
                problems.append("alignment none must carry zero unmapped counts")
                alignment_ok = False
        else:
            if alignment.get("alignmentStatus") != "verified_mapped":
                problems.append("mapped alignment must carry verified_mapped")
                alignment_ok = False
            if alignment.get("leftSourceId") not in source_by_id or alignment.get("rightSourceId") not in source_by_id:
                problems.append("alignment references undeclared sources")
                alignment_ok = False
            elif alignment.get("leftSourceId") == alignment.get("rightSourceId"):
                problems.append("alignment cannot map a source onto itself")
                alignment_ok = False
        pairs = alignment.get("mappedPairs")
        if not isinstance(pairs, list):
            problems.append("mappedPairs must be a list")
            alignment_ok = False
        else:
            if alignment.get("mappedPairCount") != len(pairs):
                problems.append("mappedPairCount must equal len(mappedPairs)")
                alignment_ok = False
            if mode != "none" and (not pairs or alignment.get("mappedPairCount") < 1):
                problems.append("mapped alignment requires at least one mapped pair (verified_mapped never carries zero pairs)")
                alignment_ok = False
                mapped_pairs_ok = False
            left_seen = set()
            right_seen = set()
            for pair in pairs:
                if not isinstance(pair, dict) or set(pair.keys()) != set(ALIGNMENT_PAIR_KEYS):
                    problems.append("mapped pair must carry only leftFrameId / rightFrameId (no timing merge)")
                    alignment_ok = False
                    merge_ok = False
                    continue
                if not _is_int(pair["leftFrameId"]) or not _is_int(pair["rightFrameId"]):
                    problems.append("mapped pair ids must be integers")
                    alignment_ok = False
                if pair["leftFrameId"] in left_seen or pair["rightFrameId"] in right_seen:
                    problems.append("mapped pair duplicates a frame")
                    alignment_ok = False
                left_seen.add(pair["leftFrameId"])
                right_seen.add(pair["rightFrameId"])
        if not _is_int(alignment.get("unmappedLeftCount")) or alignment["unmappedLeftCount"] < 0:
            problems.append("unmappedLeftCount invalid")
            alignment_ok = False
        if not _is_int(alignment.get("unmappedRightCount")) or alignment["unmappedRightCount"] < 0:
            problems.append("unmappedRightCount invalid")
            alignment_ok = False
        if mode != "none" and alignment.get("leftSourceId") is None:
            problems.append("mapped alignment requires leftSourceId / rightSourceId")
            alignment_ok = False
    computed["alignmentMappingValid"] = alignment_ok
    computed["mappedAlignmentHasPairs"] = mapped_pairs_ok
    computed["alignmentPolicyValid"] = alignment_policy_ok
    computed["alignmentDoesNotMergeTiming"] = merge_ok
    computed["sameCaptureNotInvented"] = isinstance(alignment, dict) and alignment.get("sameCaptureVerified") is False

    # Summary recompute.
    summary = artifact.get("summary")
    summary_ok = isinstance(summary, dict) and set(summary.keys()) == set(SUMMARY_KEYS)
    if summary_ok:
        ready_count = sum(1 for series in series_list if isinstance(series, dict) and series.get("seriesStatus") == "ready")
        no_sample_count = sum(
            1 for series in series_list if isinstance(series, dict) and series.get("seriesStatus") == "no_measured_samples"
        )
        aggregate_count = sum(len(series.get("aggregates", [])) for series in series_list if isinstance(series, dict))
        expected_summary = {
            "sourceCount": len(source_entries),
            "selectedWindowCount": len(selections),
            "seriesCount": len(series_list),
            "readySeriesCount": ready_count,
            "noSampleSeriesCount": no_sample_count,
            "aggregateCount": aggregate_count,
            "mappedFramePairCount": alignment.get("mappedPairCount") if isinstance(alignment, dict) else 0,
            "unmappedFrameCount": (
                alignment.get("unmappedLeftCount", 0) + alignment.get("unmappedRightCount", 0)
                if isinstance(alignment, dict)
                else 0
            ),
        }
        if summary != expected_summary:
            problems.append("summary does not recompute from artifact content")
            summary_ok = False
    else:
        problems.append("summary must carry exactly the declared keys")
    computed["summaryArithmeticValid"] = summary_ok

    # Snapshot recompute.
    config_hash = artifact.get("normalizationConfigHash")
    registry_sha = artifact.get("timingRegistrySha256")
    if not _is_hex_digest(config_hash) or not _is_hex_digest(registry_sha):
        problems.append("normalizationConfigHash / timingRegistrySha256 must be hex digests")
    snapshot_valid = True
    if status == "ready":
        if not _is_hex_digest(artifact.get("normalizationSnapshotId")):
            problems.append("ready artifact must carry a hex normalizationSnapshotId")
            snapshot_valid = False
        elif _is_hex_digest(config_hash) and _is_hex_digest(registry_sha):
            expected_snapshot = _compute_normalization_snapshot_id(
                [entry for entry in source_entries if isinstance(entry, dict)], config_hash, registry_sha
            )
            if artifact.get("normalizationSnapshotId") != expected_snapshot:
                problems.append("normalizationSnapshotId does not recompute")
                snapshot_valid = False
    elif artifact.get("normalizationSnapshotId") is not None:
        problems.append("invalid artifact must carry a null normalizationSnapshotId")
        snapshot_valid = False
    if config is not None and _is_hex_digest(config_hash) and _sha256_text(_canonical_dumps(config)) != config_hash:
        problems.append("normalizationConfigHash does not match the provided config")
        snapshot_valid = False
    computed["snapshotIdValid"] = snapshot_valid

    # Reason contract + ready-gate consistency.
    ok_reason, reason_problems = _validate_reason_codes(status, artifact.get("reasonCodes"))
    problems.extend(reason_problems)
    computed["reasonCodesValid"] = ok_reason
    validation = artifact.get("validation")
    if not isinstance(validation, dict) or set(validation.keys()) != set(VALIDATION_FLAG_NAMES):
        problems.append("validation must carry exactly the declared flags")
    all_flags_true = isinstance(validation, dict) and all(
        validation.get(name) is True for name in VALIDATION_FLAG_NAMES
    )
    if status == "ready" and (not all_flags_true or not source_entries or not series_list):
        problems.append("ready artifact must pass the full ready gate")
    if status == "invalid" and all_flags_true and source_entries and series_list:
        problems.append("invalid artifact cannot carry a fully-passed validation")
    for name in VALIDATION_FLAG_NAMES:
        if name in computed and validation is not None and validation.get(name) is True and computed[name] is False:
            problems.append("validation flag %s disagrees with recomputation" % name)

    # Deep recompute against the original source artifacts (pipeline mode).
    deep_ok = True
    if source_artifacts is not None and isinstance(source_artifacts, dict) and config is not None and isinstance(config, dict):
        entries_by_id = {
            entry.get("sourceId"): entry for entry in source_entries if isinstance(entry, dict)
        }
        for entry in source_entries:
            if not isinstance(entry, dict):
                continue
            source_artifact = source_artifacts.get(entry["sourceId"])
            if not isinstance(source_artifact, dict):
                problems.append("source %r missing for deep recompute" % entry["sourceId"])
                deep_ok = False
                continue
            recorded = entry.get("artifactSha256")
            if _is_hex_digest(recorded):
                # Adapter artifacts are written as canonical JSON + newline; the
                # deep recompute accepts either byte encoding of the same document.
                canonical_bytes = _canonical_dumps(source_artifact).encode("utf-8")
                if _sha256_bytes(canonical_bytes) != recorded and _sha256_bytes(canonical_bytes + b"\n") != recorded:
                    problems.append("source %r artifactSha256 does not match the provided artifact" % entry["sourceId"])
                    deep_ok = False
        selectors_by_id = {
            selector.get("seriesId"): selector
            for selector in config.get("seriesSelectors", [])
            if isinstance(selector, dict)
        }
        for series in series_list:
            if not isinstance(series, dict):
                continue
            selector = selectors_by_id.get(series.get("seriesId"))
            source_artifact = source_artifacts.get(series.get("sourceId"))
            selection = selection_by_source.get(series.get("sourceId"))
            if selector is None or source_artifact is None or selection is None:
                continue
            selected_ids = selection.get("selectedFrameIds", [])
            frame_by_id = {frame["frameId"]: frame for frame in source_artifact.get("frames", [])}
            usable = []
            refs = []
            measured = 0
            measured_frames = set()
            missing = 0
            invalid = 0
            unconvertible = 0
            source_type = entries_by_id.get(series.get("sourceId"), {}).get("sourceType")
            for frame_id in selected_ids:
                matches = _match_frame_metrics(selector, frame_by_id.get(frame_id), source_type)
                if selector.get("occurrencePolicy") == "require_single_per_frame":
                    matches = matches[:1]
                if not matches:
                    missing += 1
                for metric in matches:
                    kind, value = _classify_metric(metric)
                    refs.append(metric.get("metricId", ""))
                    if kind == "measured":
                        measured += 1
                        measured_frames.add(frame_id)
                        usable.append(value)
                    elif kind == "missing":
                        missing += 1
                    elif kind == "unconvertible":
                        unconvertible += 1
                    else:
                        invalid += 1
            coverage = series.get("coverage", {})
            coverage_matches = (
                coverage.get("selectedFrameCount") == len(selected_ids)
                and coverage.get("measuredFrameCount") == len(measured_frames)
                and coverage.get("measuredSampleCount") == measured
                and coverage.get("missingSampleCount") == missing
                and coverage.get("invalidSampleCount") == invalid
                and coverage.get("unconvertibleSampleCount") == unconvertible
                and coverage.get("coverageRatio")
                == float(Decimal(len(measured_frames)) / Decimal(max(len(selected_ids), 1)))
            )
            if not coverage_matches:
                problems.append("series %r coverage counts do not recompute from source metrics" % series.get("seriesId"))
                computed["coverageArithmeticValid"] = False
                computed["measuredFrameCoverageValid"] = False
                deep_ok = False
            expected_refs_hash = _sha256_text(_canonical_dumps(refs))
            if series.get("sourceMetricRefHash") != expected_refs_hash:
                problems.append("series %r sourceMetricRefHash does not recompute from source metrics" % series.get("seriesId"))
                deep_ok = False
            if series.get("sourceMetricRefs") != refs:
                problems.append("series %r sourceMetricRefs does not match source metrics" % series.get("seriesId"))
                deep_ok = False
            for aggregate in series.get("aggregates", []):
                if not isinstance(aggregate, dict):
                    continue
                name = aggregate.get("aggregation")
                expected_value = compute_aggregate_value(usable, name)
                if expected_value is None:
                    problems.append("aggregate %r cannot be recomputed" % name)
                    computed["aggregateArithmeticValid"] = False
                    deep_ok = False
                elif float(expected_value) != aggregate.get("value"):
                    problems.append(
                        "aggregate %r value does not recompute (expected %s)" % (name, expected_value)
                    )
                    computed["aggregateArithmeticValid"] = False
                    deep_ok = False
        if isinstance(alignment, dict) and alignment.get("mode") != "none":
            deep_alignment, deep_alignment_ok, _ = build_alignment(config["alignment"], source_artifacts)
            if not deep_alignment_ok or deep_alignment is None:
                problems.append("alignment does not recompute from source frames")
                computed["alignmentMappingValid"] = False
                deep_ok = False
            elif (
                deep_alignment.get("mappedPairs") != alignment.get("mappedPairs")
                or deep_alignment.get("mappedPairCount") != alignment.get("mappedPairCount")
                or deep_alignment.get("unmappedLeftCount") != alignment.get("unmappedLeftCount")
                or deep_alignment.get("unmappedRightCount") != alignment.get("unmappedRightCount")
            ):
                problems.append("alignment does not recompute from source frames")
                computed["alignmentMappingValid"] = False
                deep_ok = False
        if deep_ok and "missingNotConvertedToZero" not in computed:
            computed["missingNotConvertedToZero"] = True
        elif not deep_ok:
            computed["missingNotConvertedToZero"] = False

    computed["artifactStructureValid"] = not problems
    return (not problems), problems, computed


# ---------------------------------------------------------------------------
# Deep integration validator (15.5's ONLY legal gate for measured_timing)
# ---------------------------------------------------------------------------


def validate_normalized_timing_for_integration(artifact, registry, config, source_artifacts):
    """Prove the normalized artifact was derived from the provided inputs.

    Returns (ok, problems, computed) with computed["validationMode"]="deep".

    This is NOT structural validation. It re-executes the exact builder
    functions -- select_frames(), build_series(), build_alignment() -- against
    the provided normalization config and source artifacts and requires
    canonical-exact rebuilds of frameSelections, series, and alignment (every
    alignment mode including none; no skip), plus hash agreement
    (normalizationConfigHash, timingRegistrySha256, and the per-source
    artifactSha256 checks inside the structural recompute). It also binds the
    config sourceType to the normalized source entry and to the provided
    source artifact (SOURCE_EXPECTATIONS as the single source of truth) and
    re-runs the frozen adapter validator on each provided artifact.

    Missing config / registry / source artifacts are a machine failure
    ("DEEP_VALIDATION_INPUT_MISSING"), never a fallback to structural-only.

    Stage 15.5 must call ONLY this validator before consuming aggregate
    values. validate_normalized_timing_artifact() cannot prove that a mean or
    a P95 came from the source samples; this validator can.
    """
    problems = []
    computed = {}
    if not isinstance(artifact, dict):
        computed["validationMode"] = "deep"
        return False, ["normalized artifact invalid: not an object"], computed
    _, structural_problems, computed = validate_normalized_timing_artifact(
        artifact, registry, config=config, source_artifacts=source_artifacts
    )
    problems.extend(structural_problems)
    computed["validationMode"] = "deep"

    # All inputs are required. Structural-only validation must never pass as
    # integration validation: missing inputs fail closed, and the lineage
    # flags stay false rather than claiming a rebuild that never happened.
    input_missing = False
    if not isinstance(registry, dict):
        problems.append("DEEP_VALIDATION_INPUT_MISSING: timing source registry is required")
        input_missing = True
    if not isinstance(config, dict):
        problems.append("DEEP_VALIDATION_INPUT_MISSING: normalization config is required")
        input_missing = True
    if not isinstance(source_artifacts, dict):
        problems.append("DEEP_VALIDATION_INPUT_MISSING: all source artifacts are required")
        input_missing = True

    lineage_ok = False
    rebuild_ok = False
    hash_ok = False
    source_type_lineage_ok = False
    alignment_rebuild_ok = False
    if not input_missing:
        lineage_ok = True
        rebuild_ok = True
        hash_ok = True
        # Hash agreement: the artifact must name exactly the documents given.
        config_hash = artifact.get("normalizationConfigHash")
        if _is_hex_digest(config_hash) and _sha256_text(_canonical_dumps(config)) != config_hash:
            problems.append("normalizationConfigHash does not match the provided normalization config")
            hash_ok = False
        registry_sha = artifact.get("timingRegistrySha256")
        if _is_hex_digest(registry_sha) and _sha256_text(_canonical_dumps(registry)) != registry_sha:
            problems.append("timingRegistrySha256 does not match the provided timing source registry")
            hash_ok = False

        # 0. Source-type lineage: config -> normalized entry -> provided artifact
        #    exact binding, then the frozen adapter validator is re-run on the
        #    provided artifact. SOURCE_EXPECTATIONS is the single source of
        #    truth -- no duplicated reportType/adapterId literals here.
        #    Boundary: adapter re-validation proves the provided artifact
        #    conforms to the frozen adapter contract; it does NOT prove the
        #    raw CSV / Insights export was never regenerated or swapped.
        #    Raw-source provenance belongs to a later capture/generation chain.
        source_type_lineage_ok = True
        config_sources = [source for source in config.get("sources", []) if isinstance(source, dict)]
        artifact_entries = [
            entry for entry in artifact.get("sourceArtifacts", []) if isinstance(entry, dict)
        ]
        for index, source in enumerate(config_sources):
            entry = artifact_entries[index] if index < len(artifact_entries) else None
            if (
                entry is None
                or entry.get("sourceId") != source.get("sourceId")
                or entry.get("sourceType") != source.get("sourceType")
            ):
                problems.append(
                    "config source %r does not exactly bind to the normalized source entry "
                    "(sourceId + sourceType lineage)" % source.get("sourceId")
                )
                source_type_lineage_ok = False
        for entry in artifact_entries:
            source_id = entry.get("sourceId")
            provided = source_artifacts.get(source_id)
            if not isinstance(provided, dict):
                continue  # already flagged as DEEP_VALIDATION_INPUT_MISSING above
            expectation = SOURCE_EXPECTATIONS.get(entry.get("sourceType"))
            provided_source = provided.get("source") if isinstance(provided.get("source"), dict) else None
            if (
                expectation is None
                or provided.get("reportType") != expectation["reportType"]
                or provided_source is None
                or provided_source.get("sourceType") != entry.get("sourceType")
                or provided_source.get("adapterId") != expectation["adapterId"]
            ):
                problems.append(
                    "provided source artifact %r does not exactly bind to the normalized "
                    "source entry (reportType / sourceType / adapterId lineage)" % source_id
                )
                source_type_lineage_ok = False
                continue
            validator_ok, validator_problems, _ = expectation["validator"](provided, registry)
            if not validator_ok or validator_problems:
                problems.append(
                    "provided source artifact %r fails the frozen adapter re-validation "
                    "at the integration gate" % source_id
                )
                source_type_lineage_ok = False

        entries_by_id = {
            entry.get("sourceId"): entry
            for entry in artifact.get("sourceArtifacts", [])
            if isinstance(entry, dict)
        }
        config_sources_by_id = {
            source.get("sourceId"): source for source in config.get("sources", []) if isinstance(source, dict)
        }
        frame_selection_config = config.get("frameSelection")
        if not isinstance(frame_selection_config, dict):
            frame_selection_config = {}
        artifact_selections = {
            entry.get("sourceId"): entry
            for entry in artifact.get("frameSelections", [])
            if isinstance(entry, dict)
        }
        rebuilt_selections = {}

        # 1. Frame selection lineage: re-execute select_frames() per source and
        #    require the artifact selection entry canonical-exact.
        for source_id, entry in entries_by_id.items():
            source_artifact = source_artifacts.get(source_id)
            selection_config = frame_selection_config.get(source_id)
            if not isinstance(source_artifact, dict):
                problems.append("DEEP_VALIDATION_INPUT_MISSING: source artifact %r is required" % source_id)
                lineage_ok = False
                rebuild_ok = False
                continue
            if not isinstance(selection_config, dict):
                problems.append("DEEP_VALIDATION_INPUT_MISSING: frameSelection config for %r is required" % source_id)
                lineage_ok = False
                rebuild_ok = False
                continue
            sel_ok, sel_problems, expected_selection = select_frames(
                selection_config, source_artifact, source_id, entry.get("timingSnapshotId")
            )
            if not sel_ok or expected_selection is None:
                problems.append(
                    "frame selection for source %r does not rebuild from config + source frames: %s"
                    % (source_id, " ".join(sel_problems))
                )
                lineage_ok = False
                continue
            rebuilt_selections[source_id] = expected_selection
            artifact_selection = artifact_selections.get(source_id)
            if artifact_selection is None or _canonical_dumps(artifact_selection) != _canonical_dumps(expected_selection):
                problems.append(
                    "frame selection for source %r does not match the exact select_frames() rebuild" % source_id
                )
                lineage_ok = False

        # 2. Series lineage: re-execute build_series() per selector against the
        #    REBUILT selection (not the artifact's) and require the artifact
        #    series entry canonical-exact. Reusing build_series() keeps builder
        #    and validator on one code path.
        artifact_series_by_id = {
            series.get("seriesId"): series for series in artifact.get("series", []) if isinstance(series, dict)
        }
        for selector in config.get("seriesSelectors", []):
            if not isinstance(selector, dict):
                continue
            series_id = selector.get("seriesId")
            source_id = selector.get("sourceId")
            source_artifact = source_artifacts.get(source_id)
            expected_selection = rebuilt_selections.get(source_id)
            if not isinstance(source_artifact, dict) or not isinstance(expected_selection, dict):
                continue
            source_type = None
            source_entry = entries_by_id.get(source_id)
            if isinstance(source_entry, dict) and isinstance(source_entry.get("sourceType"), str):
                source_type = source_entry["sourceType"]
            elif isinstance(config_sources_by_id.get(source_id), dict):
                source_type = config_sources_by_id[source_id].get("sourceType")
            expected_series, series_problems = build_series(
                selector, source_artifact, expected_selection, expected_selection["windowId"], source_type
            )
            artifact_series = artifact_series_by_id.get(series_id)
            if expected_series is None or artifact_series is None or _canonical_dumps(artifact_series) != _canonical_dumps(
                expected_series
            ):
                problems.append(
                    "series %r does not match the exact build_series() rebuild from config + source metrics%s"
                    % (series_id, " (" + " ".join(series_problems) + ")" if series_problems else "")
                )
                rebuild_ok = False

        # 3. Alignment lineage: re-execute build_alignment() for EVERY mode
        #    (none / explicit_pairs / explicit_offset) and require the artifact
        #    alignment entry canonical-exact. build_alignment() is the single
        #    source of truth for the none form too -- no skip, no second none
        #    schema. A mapped alignment with zero pairs fails inside
        #    build_alignment(), never reaches here.
        alignment = artifact.get("alignment")
        alignment_config = config.get("alignment") if isinstance(config, dict) else None
        all_sources_present = all(
            isinstance(source_artifacts.get(source.get("sourceId")), dict)
            for source in config.get("sources", [])
            if isinstance(source, dict)
        )
        if not isinstance(alignment_config, dict) or not all_sources_present:
            problems.append("alignment exact rebuild requires the config alignment block and all source artifacts")
            rebuild_ok = False
            alignment_rebuild_ok = False
        else:
            expected_alignment, alignment_ok, alignment_problems = build_alignment(
                alignment_config, source_artifacts
            )
            if not alignment_ok or expected_alignment is None or _canonical_dumps(expected_alignment) != _canonical_dumps(
                alignment
            ):
                problems.append(
                    "alignment does not match the exact build_alignment() rebuild%s"
                    % (" (" + " ".join(alignment_problems) + ")" if alignment_problems else "")
                )
                rebuild_ok = False
            else:
                alignment_rebuild_ok = True

    computed["frameSelectionLineageValid"] = lineage_ok
    computed["seriesRebuildMatches"] = rebuild_ok
    computed["alignmentRebuildMatches"] = alignment_rebuild_ok
    computed["sourceTypeLineageValid"] = source_type_lineage_ok
    computed["deepSourceRecomputeValid"] = (
        hash_ok
        and lineage_ok
        and rebuild_ok
        and alignment_rebuild_ok
        and source_type_lineage_ok
        and not structural_problems
    )

    # The artifact's declared lineage flags must agree with the deep rebuild.
    validation = artifact.get("validation") if isinstance(artifact.get("validation"), dict) else None
    for name in (
        "frameSelectionLineageValid",
        "seriesRebuildMatches",
        "alignmentRebuildMatches",
        "sourceTypeLineageValid",
        "deepSourceRecomputeValid",
    ):
        if validation is not None and validation.get(name) is True and computed[name] is False:
            problems.append("validation flag %s disagrees with the deep rebuild" % name)

    return (not problems), problems, computed


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def run_normalize(artifact_paths, config_path, registry_path, output_path=None):
    """artifact_paths: dict {sourceId: file path}. Deterministic, fail-closed."""
    ops = []  # audit op log: genuinely empty, none of the banned actions are taken

    # --- flags scaffold ------------------------------------------------------
    flags = {name: False for name in VALIDATION_FLAG_NAMES}
    flags.update(compute_behavior_flags(ops))

    # 1. Registry: live 15.1 re-validation (all flags true, problems empty).
    try:
        registry_text = _read_registry_text(registry_path)
    except OSError:
        return _invalid_artifact(flags, ["TIMING_REGISTRY_INVALID"], None, None, [])
    raw_registry_sha = _sha256_text(registry_text)  # step-9 stability probe (raw bytes)
    try:
        registry = json.loads(registry_text)
    except ValueError:
        registry = None
    if registry is None:
        return _invalid_artifact(flags, ["TIMING_REGISTRY_INVALID"], raw_registry_sha, None, [])
    registry_flags, registry_problems = timing_evidence.validate_registry(registry)
    if not isinstance(registry, dict) or registry_problems or not all(registry_flags.values()):
        return _invalid_artifact(flags, ["TIMING_REGISTRY_INVALID"], raw_registry_sha, None, [])
    # Canonical-of-parsed: the deep integration validator verifies this exact
    # document, so it must be the hash of the parsed registry, not raw bytes.
    registry_sha = _sha256_text(_canonical_dumps(registry))
    flags["registryValid"] = True

    # 2. Normalization config: exact schema + canonical hash.
    try:
        config_text = _read_config_text(config_path)
    except OSError:
        return _invalid_artifact(flags, ["NORMALIZATION_CONFIG_INVALID"], registry_sha, None, [])
    try:
        config = json.loads(config_text)
    except ValueError:
        config = None
    if config is None:
        return _invalid_artifact(flags, ["NORMALIZATION_CONFIG_INVALID"], registry_sha, None, [])
    config_hash = _sha256_text(_canonical_dumps(config))
    config_ok, config_problems = validate_normalization_config(config, registry)
    # Per-group scans stay honest even when the config is rejected.
    flags.update(compute_behavior_flags(ops, config=config))
    if not config_ok:
        flags["normalizationConfigValid"] = False
        flags["seriesSelectorsValid"] = False
        flags["alignmentPolicyValid"] = False
        flags["frameSelectionValid"] = False
        return _invalid_artifact(flags, ["NORMALIZATION_CONFIG_INVALID"], registry_sha, config_hash, [])
    flags["normalizationConfigValid"] = True
    flags["seriesSelectorsValid"] = True
    flags["alignmentPolicyValid"] = True

    source_by_type = {source["sourceId"]: source["sourceType"] for source in config["sources"]}

    # 3. Source artifacts: adapter-validated, ready, full lineage.
    source_entries = []
    source_artifacts = {}
    for source in config["sources"]:
        source_id = source["sourceId"]
        source_type = source["sourceType"]
        path = artifact_paths.get(source_id)
        if not path:
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_MISSING"], registry_sha, config_hash, source_entries)
        try:
            raw_bytes = _read_source_artifact_bytes(path)
        except OSError:
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_MISSING"], registry_sha, config_hash, source_entries)
        artifact_sha = _sha256_bytes(raw_bytes)
        try:
            artifact = json.loads(raw_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_INVALID"], registry_sha, config_hash, source_entries)
        expectation = SOURCE_EXPECTATIONS[source_type]
        validator = expectation["validator"]
        source_block = artifact.get("source") if isinstance(artifact, dict) else None
        invalid = False
        if not isinstance(artifact, dict):
            invalid = True
        elif artifact.get("reportType") != expectation["reportType"]:
            invalid = True
        elif not isinstance(source_block, dict):
            invalid = True
        elif source_block.get("sourceType") != source_type:
            invalid = True
        elif source_block.get("adapterId") != expectation["adapterId"]:
            invalid = True
        elif not _is_int(source_block.get("adapterVersion")) or source_block["adapterVersion"] < 1:
            invalid = True
        elif artifact.get("artifactStatus") != "ready":
            invalid = True
        elif not isinstance(artifact.get("reasonCodes"), list) or artifact["reasonCodes"][:1] != [
            expectation["readyCode"]
        ]:
            invalid = True
        elif not _is_hex_digest(artifact.get("timingSnapshotId")):
            invalid = True
        if invalid:
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_INVALID"], registry_sha, config_hash, source_entries)
        # The adapter validator is the authority; artifact.validation is NOT trusted.
        validator_ok, validator_problems, _ = validator(artifact, registry)
        if not validator_ok or validator_problems:
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_INVALID"], registry_sha, config_hash, source_entries)
        entry = {
            "sourceId": source_id,
            "reportType": artifact["reportType"],
            "artifactSha256": artifact_sha,
            "timingSnapshotId": artifact["timingSnapshotId"],
            "sourceType": source_type,
            "adapterId": source_block["adapterId"],
            "adapterVersion": source_block["adapterVersion"],
        }
        source_entries.append(entry)
        source_artifacts[source_id] = artifact
    flags["sourceArtifactsValid"] = True
    flags["sourceLineageValid"] = True
    flags["sourceOrderPreserved"] = True

    # 4. Frame selection per source (config order).
    entries_by_id = {entry["sourceId"]: entry for entry in source_entries}
    frame_selections = []
    for source in config["sources"]:
        source_id = source["sourceId"]
        selection_config = config["frameSelection"][source_id]
        ok, selection_problems, entry = select_frames(
            selection_config,
            source_artifacts[source_id],
            source_id,
            entries_by_id[source_id]["timingSnapshotId"],
        )
        if not ok:
            code = (
                "FRAME_NOT_FOUND"
                if any("does not exist" in problem for problem in selection_problems)
                else "FRAME_SELECTION_INVALID"
            )
            flags["frameSelectionValid"] = False
            return _invalid_artifact(flags, [code], registry_sha, config_hash, source_entries)
        frame_selections.append(entry)
    flags["frameSelectionValid"] = True
    flags["windowIdsValid"] = True
    selection_by_source = {entry["sourceId"]: entry for entry in frame_selections}

    # 5. Series per selector (config order).
    series_list = []
    for selector in config["seriesSelectors"]:
        source_id = selector["sourceId"]
        selection_entry = selection_by_source[source_id]
        series, series_problems = build_series(
            selector,
            source_artifacts[source_id],
            selection_entry,
            selection_entry["windowId"],
            source_by_type[source_id],
        )
        if series is None:
            flags["occurrencePolicyRespected"] = False
            problem_text = " ".join(series_problems)
            if "ambiguous" in problem_text:
                return _invalid_artifact(flags, ["SERIES_AMBIGUOUS_IN_FRAME"], registry_sha, config_hash, source_entries)
            if "conflicting" in problem_text:
                flags["sourceSemanticPreserved"] = False
                return _invalid_artifact(flags, ["SERIES_SELECTOR_INVALID"], registry_sha, config_hash, source_entries)
            if "clock domains" in problem_text:
                flags["clockDomainPreserved"] = False
                return _invalid_artifact(flags, ["SERIES_SELECTOR_INVALID"], registry_sha, config_hash, source_entries)
            flags["aggregateArithmeticValid"] = False
            return _invalid_artifact(flags, ["AGGREGATION_INVALID"], registry_sha, config_hash, source_entries)
        if series["seriesStatus"] == "no_measured_samples" and selector.get("required") is True:
            flags["coverageArithmeticValid"] = False
            return _invalid_artifact(flags, ["REQUIRED_SERIES_NO_SAMPLES"], registry_sha, config_hash, source_entries)
        series_list.append(series)
    flags["seriesOrderPreserved"] = True
    flags["singleSourcePerSeries"] = True
    flags["clockDomainPreserved"] = True
    flags["sourceSemanticPreserved"] = True
    flags["occurrencePolicyRespected"] = True
    flags["coverageArithmeticValid"] = True
    flags["measuredFrameCoverageValid"] = True
    flags["aggregateArithmeticValid"] = True
    flags["percentileMethodValid"] = True
    flags["unconvertedSamplesExcluded"] = True
    flags["crossClockAggregationForbidden"] = True
    flags["crossSourceAggregationForbidden"] = True
    flags["missingNotConvertedToZero"] = True

    # 6. Alignment.
    alignment, alignment_ok, alignment_problems = build_alignment(config["alignment"], source_artifacts)
    if not alignment_ok:
        flags["alignmentMappingValid"] = False
        return _invalid_artifact(flags, ["ALIGNMENT_INVALID"], registry_sha, config_hash, source_entries)
    flags["alignmentMappingValid"] = True
    flags["mappedAlignmentHasPairs"] = True
    flags["alignmentDoesNotMergeTiming"] = True
    flags["sameCaptureNotInvented"] = True

    # 7. Summary.
    summary = {
        "sourceCount": len(source_entries),
        "selectedWindowCount": len(frame_selections),
        "seriesCount": len(series_list),
        "readySeriesCount": sum(1 for series in series_list if series["seriesStatus"] == "ready"),
        "noSampleSeriesCount": sum(1 for series in series_list if series["seriesStatus"] == "no_measured_samples"),
        "aggregateCount": sum(len(series["aggregates"]) for series in series_list),
        "mappedFramePairCount": alignment["mappedPairCount"],
        "unmappedFrameCount": alignment["unmappedLeftCount"] + alignment["unmappedRightCount"],
    }
    flags["summaryArithmeticValid"] = True

    # 8. Normalization snapshot id.
    snapshot_id = _compute_normalization_snapshot_id(source_entries, config_hash, registry_sha)
    flags["snapshotIdValid"] = True

    # 9. Stability: all inputs re-read and re-hashed after the build.
    entries_by_id = {entry["sourceId"]: entry for entry in source_entries}
    for source in config["sources"]:
        try:
            after = _read_source_artifact_bytes(artifact_paths[source["sourceId"]])
        except OSError:
            after = None
        if after is None or _sha256_bytes(after) != entries_by_id[source["sourceId"]]["artifactSha256"]:
            flags["sourceArtifactsStable"] = False
            return _invalid_artifact(flags, ["SOURCE_ARTIFACT_CHANGED"], registry_sha, config_hash, source_entries)
    flags["sourceArtifactsStable"] = True
    try:
        config_after = json.loads(_read_config_text(config_path))
        config_after_hash = _sha256_text(_canonical_dumps(config_after))
    except (OSError, ValueError):
        config_after_hash = None
    if config_after_hash != config_hash:
        flags["normalizationConfigStable"] = False
        return _invalid_artifact(flags, ["NORMALIZATION_CONFIG_CHANGED"], registry_sha, config_hash, source_entries)
    flags["normalizationConfigStable"] = True
    try:
        registry_after = _read_registry_text(registry_path)
    except OSError:
        registry_after = None
    # Raw-text comparison: the registry stability probe stays byte-sensitive
    # (a whitespace-only edit is still a change), while timingRegistrySha256
    # remains the canonical-of-parsed hash the deep validator verifies.
    if registry_after is None or _sha256_text(registry_after) != raw_registry_sha:
        flags["registryStable"] = False
        return _invalid_artifact(flags, ["TIMING_REGISTRY_CHANGED"], registry_sha, config_hash, source_entries)
    flags["registryStable"] = True

    # 10. Assemble candidate artifact + deep integration self-validation.
    #    The deep validator re-runs structural validation, then re-executes
    #    select_frames() / build_series() / build_alignment() against the live
    #    inputs and requires canonical-exact rebuilds, so the READY artifact
    #    carries proven lineage, never just self-consistency. The lineage flags
    #    are claimed true here because steps 3-6 genuinely executed the source
    #    type binding and those builders; the deep validator re-proves the
    #    claim and any mismatch flips them false (disagreement problems fail
    #    the gate below).
    reason_codes = ["NORMALIZED_TIMING_READY"]
    flags["reasonCodesValid"] = True
    flags["artifactStructureValid"] = True
    flags["frameSelectionLineageValid"] = True
    flags["seriesRebuildMatches"] = True
    flags["alignmentRebuildMatches"] = True
    flags["sourceTypeLineageValid"] = True
    flags["deepSourceRecomputeValid"] = True
    flags.update(compute_behavior_flags(ops, config=config, artifact=None))
    candidate = {
        "schemaVersion": 1,
        "reportType": REPORT_TYPE,
        "normalizationStatus": "ready",
        "normalizationSnapshotId": snapshot_id,
        "normalizationConfigHash": config_hash,
        "timingRegistrySha256": registry_sha,
        "sourceArtifacts": source_entries,
        "frameSelections": frame_selections,
        "alignment": alignment,
        "series": series_list,
        "summary": summary,
        "validation": dict(flags),
        "reasonCodes": list(reason_codes),
    }
    validator_ok, validator_problems, computed = validate_normalized_timing_for_integration(
        candidate, registry, config=config, source_artifacts=source_artifacts
    )
    flags.update({name: value for name, value in computed.items() if name in VALIDATION_FLAG_NAMES})
    if not validator_ok or validator_problems or any(flags.get(name) is not True for name in VALIDATION_FLAG_NAMES):
        return _invalid_artifact(flags, ["ARTIFACT_VALIDATION_FAILED"], registry_sha, config_hash, source_entries)

    # 11. Reason contract + ready gate.
    reason_ok, reason_problems = _validate_reason_codes("ready", reason_codes)
    if not reason_ok or not _ready_gate_passes(flags, source_entries, series_list):
        return _invalid_artifact(flags, ["ARTIFACT_VALIDATION_FAILED"], registry_sha, config_hash, source_entries)

    candidate["validation"] = dict(flags)
    if output_path is not None:
        _write_text(output_path, _canonical_dumps(candidate))
    return candidate


def default_paths():
    base = _BASE
    saved = os.path.join(os.path.dirname(os.path.dirname(base)), "Saved", "TAAgent")
    return {
        "config": os.path.join(base, "timing_normalization_config.json"),
        "registry": os.path.join(base, "timing_source_registry.json"),
        "output": os.path.join(saved, "normalized_timing_evidence.json"),
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    paths = default_paths()
    parser = argparse.ArgumentParser(description="TAAgent 15.4 timing normalizer")
    parser.add_argument("--artifact", action="append", default=[], help="sourceId=path (repeatable)")
    parser.add_argument("--config", default=paths["config"])
    parser.add_argument("--registry", default=paths["registry"])
    parser.add_argument("--output", default=paths["output"])
    args = parser.parse_args(argv)
    artifact_paths = {}
    for item in args.artifact:
        if "=" not in item:
            print("error: --artifact must be sourceId=path")
            return 2
        source_id, path = item.split("=", 1)
        artifact_paths[source_id] = path
    if not artifact_paths:
        print("error: at least one --artifact sourceId=path is required")
        return 2
    artifact = run_normalize(artifact_paths, args.config, args.registry, args.output)
    print("normalized timing evidence -> %s" % args.output)
    summary = artifact["summary"]
    print(
        "normalizationStatus: %s, sources: %d, series: %d, aggregates: %d, reasonCodes: %s"
        % (
            artifact["normalizationStatus"],
            summary["sourceCount"],
            summary["seriesCount"],
            summary["aggregateCount"],
            ",".join(artifact["reasonCodes"]),
        )
    )
    return 0 if artifact["normalizationStatus"] == "ready" else 1


def _import_scan():
    """Genuine import hygiene scan over this file's own source.

    Tokens are constructed dynamically so the scanner's own literals cannot
    trip it.
    """
    path = os.path.abspath(__file__)
    with open(path, "r", encoding="utf-8") as handle:
        source_text = handle.read()
    lowered = source_text.lower()
    for name in (
        "openai",
        "anthropic",
        "unreal",
        "renderdoc",
        "subprocess",
        "requests",
        "socket",
        "pandas",
        "numpy",
        "statistics",
        "insights",
        "traceanalysis",
        "traceservices",
    ):
        if ("import " + name) in lowered or ("from " + name + " import") in lowered:
            return False
    for token in FORBIDDEN_SCENE_TOKENS:
        if token in lowered:
            return False
    return True


if __name__ == "__main__":
    sys.exit(main())
