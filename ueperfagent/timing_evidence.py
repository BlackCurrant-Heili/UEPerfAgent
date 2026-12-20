"""Stage 15.1 - Timing Evidence Contract / Source Registry.

15.1 defines ONLY the timing contract. It does not:
  - parse CSV / Unreal Insights exports / .utrace
  - start Unreal Insights or the CSV profiler
  - execute console commands or run a UE capture
  - read the current scene, RenderDoc captures, or any MCP tool
  - evaluate timing rules or generate bottleneck claims

What 15.1 defines:
  - which timing sources exist (capability declarations, not availability)
  - what a timing metric looks like (canonical metric schema)
  - clock domains and why they must never be arithmetically merged
  - inclusive / exclusive duration semantics
  - frame identity / frame window contracts
  - which timing claims are legal (measured timing only; no causality,
    no object attribution, no bottleneck claims, no performance budgets)

Machine guardrails (exact validation, fail closed):
  - cross-clock-domain summation is forbidden
  - thread timings never sum into a frame duration
  - nested inclusive scopes never sum
  - missing timing is not 0 ms
  - GPU timing requires a real GPU measurement, never an estimate from
    structural work (draw / dispatch / triangle counts)
  - timing never implies causality or object attribution
  - same level package never implies same capture / frame / scene state

Registry:      Tools/TAAgent/timing_source_registry.json
Validation:    Saved/TAAgent/timing_source_registry_validation.json

15.1.1 hardening: metrics bind to exact source capabilities (family / unit /
GPU / CPU-scope / disabled-source), time conversions are recomputed by the
validator (never self-reported by adapters), cycles stay unconvertible
without explicit conversionMetadata, arithmetic helpers reject
multi-metric input until scope-tree additivity evidence exists, and the
registry top-level schema is exact (undeclared fields are rejected).

Artifact provenance (15.2/15.3 will fill these per timing artifact):
  sourceSha256, byteSize, sourceType, adapterId, adapterVersion,
  parseConfigHash. 15.1 already reserves the timing snapshot id contract
  so a parsed artifact can be bound to its parser + config deterministically.
"""

import argparse
import hashlib
import json
import math
import os
import sys
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# Canonical enums (single source of truth; the registry must match exactly)
# ---------------------------------------------------------------------------

SOURCE_TYPES = ("csv_profiler", "unreal_insights_export")

METRIC_FAMILIES = (
    "frame",
    "game_thread",
    "render_thread",
    "rhi_thread",
    "gpu",
    "cpu_scope",
    "gpu_scope",
    "counter",
)

CLOCK_DOMAINS = ("cpu_wall", "gpu_duration", "frame_duration", "counter_sample")

DURATION_SEMANTICS = (
    "inclusive",
    "exclusive",
    "sample",
    "aggregate",
    "frame_total",
    "counter",
    "unknown",
)

AGGREGATION_TYPES = (
    "sample",
    "mean",
    "median",
    "p50",
    "p90",
    "p95",
    "p99",
    "min",
    "max",
    "sum",
    "count",
)

UNITS = ("seconds", "milliseconds", "microseconds", "cycles", "count", "percentage")

TIME_UNITS = ("seconds", "milliseconds", "microseconds", "cycles")

FRAME_ID_TYPES = (
    "csv_frame_index",
    "insights_frame_index",
    "engine_frame_number",
    "capture_relative_index",
)

ALIGNMENT_STATUSES = (
    "verified_same_capture",
    "verified_mapped",
    "unverified",
    "not_applicable",
)

MEASUREMENT_KINDS = ("duration", "counter", "percentage")
MEASUREMENT_LEVELS = ("measured_timing", "measured_context")
MEASUREMENT_STATUSES = ("measured", "missing", "unsupported", "invalid", "not_applicable")
CONVERSION_STATUSES = ("exact", "not_required", "unsupported", "missing_conversion_metadata")

FAMILY_CLOCK_DOMAIN = {
    "frame": "frame_duration",
    "game_thread": "cpu_wall",
    "render_thread": "cpu_wall",
    "rhi_thread": "cpu_wall",
    "gpu": "gpu_duration",
    "cpu_scope": "cpu_wall",
    "gpu_scope": "gpu_duration",
    "counter": "counter_sample",
}

GUARDRAIL_KEYS = (
    "crossClockDomainSummationAllowed",
    "nestedInclusiveSummationAllowed",
    "missingTimingMayBeZero",
    "gpuTimingMayBeEstimatedFromStructuralWork",
    "timingMayImplyCausality",
    "timingMayImplyObjectAttribution",
    "sameLevelImpliesSameCapture",
)

CLAIM_BOUNDARY = {
    "measuredTimingOnly": True,
    "causalAttributionAllowed": False,
    "objectAttributionAllowed": False,
    "bottleneckClaimAllowed": False,
    "performanceBudgetAllowed": False,
}

FRAME_SELECTION_POLICY = {
    "allowedPolicies": [
        "all_valid_frames",
        "explicit_range",
        "explicit_indices",
        "steady_state_range",
    ],
    "steadyStateRequiresExplicitConfig": True,
    "warmupExclusionRequiresExplicitConfig": True,
    "automaticOutlierRemovalAllowed": False,
}

# Machine conversion contract. The validator recomputes every conversion
# with these constants; adapters never self-report "exact". Fixed tolerance
# is a machine constant - no adapter may choose its own tolerance.
CONVERSION_TOLERANCE_REL = 1e-12
CONVERSION_TOLERANCE_ABS = 1e-12

CONVERSION_CONTRACT = {
    "canonicalUnit": "milliseconds",
    "conversionFactors": {
        "seconds": 1000.0,
        "milliseconds": 1.0,
        "microseconds": 0.001,
    },
    "floatingTolerance": {
        "relTol": CONVERSION_TOLERANCE_REL,
        "absTol": CONVERSION_TOLERANCE_ABS,
    },
    "cyclesPolicy": "exact_conversion_forbidden_without_metadata",
    "cyclesWithoutMetadataStatus": "missing_conversion_metadata",
}

# Machine metric-source binding contract. Every metric must satisfy its
# source's capability declaration.
METRIC_SOURCE_BINDING = {
    "familyMustBeSupportedBySource": True,
    "unitMustBeSupportedBySource": True,
    "gpuMetricsRequireGpuCapability": True,
    "gpuScopeRequiresGpuScopeCapability": True,
    "cpuScopeRequiresCpuScopeCapability": True,
    "disabledSourceMayNotPublishMeasured": True,
}

# Exact top-level registry schema. Any undeclared top-level field
# (budget, bottleneck, actor, arbitrary metadata) is invalid.
REGISTRY_REQUIRED_KEYS = (
    "schemaVersion",
    "registryType",
    "registryNote",
    "sourceTypes",
    "metricFamilies",
    "clockDomains",
    "durationSemantics",
    "aggregationTypes",
    "units",
    "frameIdTypes",
    "alignmentStatuses",
    "metricSchema",
    "frameSelectionPolicy",
    "conversionContract",
    "metricSourceBinding",
    "sources",
    "guardrails",
)

METRIC_REQUIRED_FIELDS = (
    "metricId",
    "metricFamily",
    "name",
    "clockDomain",
    "rawValue",
    "rawUnit",
    "canonicalValueMs",
    "conversionStatus",
    "durationSemantic",
    "aggregation",
    "sampleCount",
    "frameRange",
    "sourceRef",
    "measurementKind",
    "measurementLevel",
    "measurementStatus",
)

METRIC_OPTIONAL_FIELDS = ("metricKey", "sourceMetricKey", "denominatorSemantic", "conversionMetadata")

METRIC_SCHEMA_DECLARATION = {
    "requiredFields": list(METRIC_REQUIRED_FIELDS),
    "optionalFields": list(METRIC_OPTIONAL_FIELDS),
    "measurementKinds": list(MEASUREMENT_KINDS),
    "measurementLevels": list(MEASUREMENT_LEVELS),
    "measurementStatuses": list(MEASUREMENT_STATUSES),
    "conversionStatuses": list(CONVERSION_STATUSES),
}

SOURCE_REQUIRED_KEYS = (
    "sourceType",
    "adapterId",
    "adapterVersion",
    "enabled",
    "supportedMetricFamilies",
    "supportedUnits",
    "supportsFrameIdentity",
    "supportsGpuTiming",
    "supportsCpuScopes",
    "supportsGpuScopes",
    "claimBoundary",
)

SOURCE_OPTIONAL_KEYS = ("description",)

# Split-literal concatenation: the joined scene tokens never appear in this
# module's source text (self-scan hygiene, same discipline as 14.4).
FORBIDDEN_SCENE_TOKENS = tuple(
    left + right
    for left, right in (
        ("ocean", "plane"),
        ("08", "28"),
        ("current ", "capture"),
        ("current ", "actor"),
        ("current ", "ms"),
    )
)

FORBIDDEN_EXPRESSION_KEYS = (
    "expression",
    "expressions",
    "exec",
    "execute",
    "command",
    "commands",
    "script",
    "code",
    "eval",
)

FORBIDDEN_METRIC_KEYS = (
    "causalClaim",
    "causalAttribution",
    "causalStatement",
    "attributedActor",
    "actorName",
    "objectAttribution",
    "bottleneck",
    "bottleneckClaim",
    "budget",
    "severity",
    "slow",
    "fast",
    "critical",
    "highCost",
)

VALIDATION_FLAG_NAMES = (
    "schemaVersionValid",
    "registryTypeValid",
    "sourceTypesValid",
    "sourceIdsUnique",
    "adapterVersionsValid",
    "metricFamiliesValid",
    "clockDomainsValid",
    "durationSemanticsValid",
    "aggregationTypesValid",
    "unitsValid",
    "frameIdTypesValid",
    "alignmentStatusesValid",
    "sourceCapabilitiesValid",
    "claimBoundariesValid",
    "metricSchemaValid",
    "guardrailsValid",
    "noCrossClockSummation",
    "nestedInclusiveSummationForbidden",
    "missingNotZero",
    "gpuTimingRequiresMeasurement",
    "timingDoesNotImplyCausality",
    "timingDoesNotImplyObjectAttribution",
    "deterministicOrdering",
    "noSceneSpecificFacts",
    "noExecutableExpressions",
    "frameSelectionPolicyValid",
    "registrySchemaValid",
    "conversionContractValid",
    "sourceMetricCapabilityContractValid",
)

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value):
    return _is_number(value) and math.isfinite(value)


def _walk_values(value, visit):
    """Depth-first walk over dicts/lists; visit is called for every scalar."""
    if isinstance(value, dict):
        for item in value.values():
            _walk_values(item, visit)
    elif isinstance(value, list):
        for item in value:
            _walk_values(item, visit)
    else:
        visit(value)


def _walk_strings(value):
    strings = []

    def collect(item):
        if isinstance(item, str):
            strings.append(item)

    _walk_values(value, collect)
    return strings


def _walk_keys(value):
    keys = []

    def collect_keys(item):
        if isinstance(item, dict):
            for key in item.keys():
                if isinstance(key, str):
                    keys.append(key)
            for child in item.values():
                collect_keys(child)
        elif isinstance(item, list):
            for child in item:
                collect_keys(child)

    collect_keys(value)
    return keys


def _registry_has_scene_tokens(registry):
    lowered = [text.lower() for text in _walk_strings(registry) + _walk_keys(registry)]
    return any(token in text for token in FORBIDDEN_SCENE_TOKENS for text in lowered)


def _registry_has_expression_keys(registry):
    lowered = [key.lower() for key in _walk_keys(registry)]
    return any(key in FORBIDDEN_EXPRESSION_KEYS for key in lowered)


def _dumps(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _expected_ms(raw_value, raw_unit, cycles_per_second):
    """Deterministic decimal recomputation of the canonical millisecond value."""
    try:
        value = Decimal(str(raw_value))
    except (InvalidOperation, ValueError):
        return None
    if raw_unit == "milliseconds":
        return value
    if raw_unit == "seconds":
        return value * Decimal("1000")
    if raw_unit == "microseconds":
        return value * Decimal("0.001")
    if raw_unit == "cycles" and cycles_per_second is not None:
        try:
            cycles = Decimal(str(cycles_per_second))
        except (InvalidOperation, ValueError):
            return None
        return value / cycles * Decimal("1000")
    return None


def _conversion_matches(canonical_ms, expected_decimal):
    """Fixed-tolerance comparison with the machine conversion constants."""
    if not _is_finite_number(canonical_ms) or expected_decimal is None:
        return False
    try:
        if Decimal(str(canonical_ms)) == expected_decimal:
            return True
        return math.isclose(
            float(canonical_ms),
            float(expected_decimal),
            rel_tol=CONVERSION_TOLERANCE_REL,
            abs_tol=CONVERSION_TOLERANCE_ABS,
        )
    except (InvalidOperation, ValueError, OverflowError):
        return False


# ---------------------------------------------------------------------------
# Timing snapshot id (contract only; artifacts arrive in 15.2/15.3)
# ---------------------------------------------------------------------------


def timing_snapshot_id(source_sha256, source_type, adapter_id, adapter_version, parse_config_hash):
    """Deterministic SHA-256 over the canonical provenance bundle.

    No timestamp, no UUID, no randomness. Identifies which artifact went
    through which parser and which parse configuration - nothing about
    scene identity, capture equivalence, or performance judgment.
    """
    if not all((source_sha256, source_type, adapter_id, adapter_version, parse_config_hash)):
        return None
    if not _is_int(adapter_version):
        return None
    canonical = _dumps(
        {
            "sourceSha256": source_sha256,
            "sourceType": source_type,
            "adapterId": adapter_id,
            "adapterVersion": adapter_version,
            "parseConfigHash": parse_config_hash,
        }
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Metric schema validation (synthetic metric objects; no parser involved)
# ---------------------------------------------------------------------------


def resolve_source_definition(registry, source_ref):
    """Resolve sourceRef to its exact source definition in the registry.

    Returns the source definition dict, or None when it cannot be resolved.
    """
    if not isinstance(registry, dict) or not isinstance(source_ref, str) or not source_ref:
        return None
    sources = registry.get("sources")
    if not isinstance(sources, list):
        return None
    for source in sources:
        if isinstance(source, dict) and source.get("adapterId") == source_ref:
            return source
    return None


def validate_metric(metric, registry):
    """Validate one timing metric object against the canonical metric schema.

    Returns (ok, problems). Fail closed: every rule below is mandatory.
    """
    problems = []
    if not isinstance(metric, dict):
        return False, ["timing metric invalid: not an object"]
    if not isinstance(registry, dict):
        return False, ["timing metric invalid: registry missing"]

    required = set(METRIC_REQUIRED_FIELDS)
    allowed = required | set(METRIC_OPTIONAL_FIELDS)
    actual_keys = set(metric.keys())
    if not actual_keys.issuperset(required) or not actual_keys.issubset(allowed):
        missing = sorted(required - actual_keys)
        extra = sorted(actual_keys - allowed)
        if missing:
            problems.append("timing metric missing required fields: %s" % ", ".join(missing))
        if extra:
            problems.append(
                "timing metric carries forbidden fields: %s - timing metrics "
                "declare no causal / object-attribution / bottleneck semantics" % ", ".join(extra)
            )
    for name in FORBIDDEN_METRIC_KEYS:
        if name in metric:
            problems.append(
                "timing metric field %r is forbidden: timing carries no causal, "
                "object-attribution, bottleneck, budget, or slowness semantics" % name
            )

    for name in ("metricId", "name", "sourceRef"):
        value = metric.get(name)
        if not isinstance(value, str) or not value:
            problems.append("timing metric %s must be a non-empty string" % name)
    for name in ("metricKey", "sourceMetricKey"):
        if name in metric and (not isinstance(metric.get(name), str) or not metric.get(name)):
            problems.append("timing metric %s must be a non-empty string when present" % name)

    family = metric.get("metricFamily")
    if family not in METRIC_FAMILIES:
        problems.append("timing metric metricFamily %r is not a canonical family" % (family,))
    else:
        expected_domain = FAMILY_CLOCK_DOMAIN[family]
        if metric.get("clockDomain") != expected_domain:
            problems.append(
                "timing metric clockDomain %r does not match metricFamily %r "
                "(canonical: %r)" % (metric.get("clockDomain"), family, expected_domain)
            )

    source = resolve_source_definition(registry, metric.get("sourceRef"))
    if source is None:
        problems.append(
            "SOURCE_REF_NOT_REGISTERED: timing metric sourceRef %r does not resolve "
            "to any registered source definition" % (metric.get("sourceRef"),)
        )
    if family in METRIC_FAMILIES and source is not None:
        supported_families = source.get("supportedMetricFamilies") or []
        if family not in supported_families:
            problems.append(
                "METRIC_FAMILY_NOT_SUPPORTED_BY_SOURCE: source %r does not support "
                "metricFamily %r" % (source.get("adapterId"), family)
            )
        if family in ("gpu", "gpu_scope") and source.get("supportsGpuTiming") not in (True, "conditional"):
            problems.append(
                "GPU_METRIC_WITHOUT_GPU_CAPABILITY: source %r cannot produce "
                "metricFamily %r without an actual GPU timing measurement capability"
                % (source.get("adapterId"), family)
            )
        if family == "gpu_scope" and source.get("supportsGpuScopes") is not True:
            problems.append(
                "GPU_SCOPE_WITHOUT_GPU_SCOPE_CAPABILITY: source %r cannot produce "
                "gpu_scope metrics (supportsGpuScopes must be true)" % (source.get("adapterId"),)
            )
        if family == "cpu_scope" and source.get("supportsCpuScopes") is not True:
            problems.append(
                "CPU_SCOPE_WITHOUT_CPU_SCOPE_CAPABILITY: source %r cannot produce "
                "cpu_scope metrics (supportsCpuScopes must be true)" % (source.get("adapterId"),)
            )
        if source.get("enabled") is False and metric.get("measurementStatus") == "measured":
            problems.append(
                "MEASURED_METRIC_FROM_DISABLED_SOURCE: source %r is disabled and may "
                "not publish measured metrics" % (source.get("adapterId"),)
            )

    kind = metric.get("measurementKind")
    if kind not in MEASUREMENT_KINDS:
        problems.append("timing metric measurementKind %r is not canonical" % (kind,))
    level = metric.get("measurementLevel")
    if level not in MEASUREMENT_LEVELS:
        problems.append("timing metric measurementLevel %r is not canonical" % (level,))
    if kind in MEASUREMENT_KINDS and level in MEASUREMENT_LEVELS:
        if kind == "duration" and level != "measured_timing":
            problems.append(
                "timing metric measurementKind duration requires measurementLevel "
                "measured_timing (only measured timing licenses timing facts)"
            )
        if kind in ("counter", "percentage") and level != "measured_context":
            problems.append(
                "timing metric measurementKind %s must use measurementLevel "
                "measured_context (a %s is not measured timing)" % (kind, kind)
            )

    status = metric.get("measurementStatus")
    if status not in MEASUREMENT_STATUSES:
        problems.append("timing metric measurementStatus %r is not canonical" % (status,))

    semantic = metric.get("durationSemantic")
    if semantic not in DURATION_SEMANTICS:
        problems.append("timing metric durationSemantic %r is not canonical" % (semantic,))
    if kind in MEASUREMENT_KINDS and semantic in DURATION_SEMANTICS:
        if kind == "duration" and semantic not in ("inclusive", "exclusive", "sample", "aggregate", "frame_total", "unknown"):
            problems.append("timing metric duration kind cannot use durationSemantic %r" % (semantic,))
        if kind == "counter" and semantic != "counter":
            problems.append("timing metric counter kind requires durationSemantic counter")
        if kind == "percentage" and semantic not in ("sample", "aggregate", "unknown"):
            problems.append("timing metric percentage kind cannot use durationSemantic %r" % (semantic,))
        if status == "measured" and family == "frame" and semantic not in ("frame_total", "sample"):
            problems.append(
                "timing metric family frame requires durationSemantic frame_total or sample "
                "(frame duration is an independent metric, not a sum of threads)"
            )

    aggregation = metric.get("aggregation")
    if aggregation not in AGGREGATION_TYPES:
        problems.append("timing metric aggregation %r is not canonical" % (aggregation,))
    if semantic in DURATION_SEMANTICS and aggregation in AGGREGATION_TYPES:
        if semantic in ("sample", "frame_total") and aggregation != "sample":
            problems.append(
                "timing metric durationSemantic %s requires aggregation sample" % (semantic,)
            )

    sample_count = metric.get("sampleCount")
    if not _is_int(sample_count) or sample_count < 1:
        problems.append("timing metric sampleCount must be an integer >= 1")
    elif aggregation == "sample" and sample_count != 1:
        problems.append(
            "timing metric aggregation sample requires sampleCount 1 (a single frame)"
        )

    frame_range = metric.get("frameRange")
    if not isinstance(frame_range, dict) or set(frame_range.keys()) != {"frameIdType", "frameStart", "frameEnd"}:
        problems.append(
            "timing metric frameRange must be an object with exactly "
            "frameIdType / frameStart / frameEnd (window identity)"
        )
    else:
        if frame_range.get("frameIdType") not in FRAME_ID_TYPES:
            problems.append("timing metric frameRange.frameIdType %r is not canonical" % (frame_range.get("frameIdType"),))
        start, end = frame_range.get("frameStart"), frame_range.get("frameEnd")
        if not _is_int(start) or start < 0:
            problems.append("timing metric frameRange.frameStart must be an integer >= 0")
        if not _is_int(end) or end < 0:
            problems.append("timing metric frameRange.frameEnd must be an integer >= 0")
        if _is_int(start) and _is_int(end) and start > end:
            problems.append("timing metric frameRange.frameStart must not exceed frameEnd")
        if aggregation == "sample" and _is_int(start) and _is_int(end) and start != end:
            problems.append("timing metric aggregation sample requires a single-frame window (frameStart == frameEnd)")
        if aggregation in AGGREGATION_TYPES and aggregation != "sample" and sample_count == 1 and _is_int(start) and _is_int(end) and start == end:
            problems.append(
                "timing metric window aggregation with sampleCount 1 over a single frame "
                "must use aggregation sample"
            )

    raw_value = metric.get("rawValue")
    raw_unit = metric.get("rawUnit")
    conversion = metric.get("conversionStatus")
    canonical_ms = metric.get("canonicalValueMs")

    if not isinstance(raw_unit, str) or raw_unit not in UNITS:
        problems.append(
            "timing metric rawUnit %r is not a canonical unit - non-measured "
            "metrics must still declare a canonical unit" % (raw_unit,)
        )
    elif source is not None and raw_unit not in (source.get("supportedUnits") or []):
        problems.append(
            "METRIC_UNIT_NOT_SUPPORTED_BY_SOURCE: source %r does not support unit %r"
            % (source.get("adapterId"), raw_unit)
        )

    if conversion not in CONVERSION_STATUSES:
        problems.append("timing metric conversionStatus %r is not canonical" % (conversion,))

    if "conversionMetadata" in metric and raw_unit != "cycles":
        problems.append("timing metric conversionMetadata is only legal for rawUnit cycles")

    if kind == "duration":
        if raw_unit not in TIME_UNITS:
            problems.append(
                "timing metric duration rawUnit must be a time or cycle unit, not %r" % (raw_unit,)
            )
        if status == "measured":
            if not _is_finite_number(raw_value) or raw_value < 0:
                problems.append(
                    "timing metric duration rawValue must be a finite number >= 0 "
                    "(no NaN, no infinity, no negative durations)"
                )
            if raw_unit == "milliseconds":
                if conversion not in ("exact", "not_required"):
                    problems.append(
                        "timing metric duration in milliseconds requires "
                        "conversionStatus exact or not_required"
                    )
                if not _is_finite_number(canonical_ms) or canonical_ms < 0:
                    problems.append("timing metric duration requires a finite canonicalValueMs >= 0")
                elif _is_finite_number(raw_value) and canonical_ms != raw_value:
                    problems.append(
                        "timing metric millisecond conversion must be identity: "
                        "canonicalValueMs must exactly equal rawValue"
                    )
            elif raw_unit in ("seconds", "microseconds"):
                if conversion != "exact":
                    problems.append(
                        "timing metric duration in %s requires conversionStatus exact "
                        "(the validator recomputes the conversion)" % (raw_unit,)
                    )
                expected_ms = _expected_ms(raw_value, raw_unit, None)
                if expected_ms is None:
                    problems.append(
                        "timing metric duration conversion could not be recomputed "
                        "for rawValue %r" % (raw_value,)
                    )
                elif not _is_finite_number(canonical_ms) or canonical_ms < 0:
                    problems.append("timing metric duration requires a finite canonicalValueMs >= 0")
                elif not _conversion_matches(canonical_ms, expected_ms):
                    problems.append(
                        "timing metric %s conversion mismatch: rawValue %r must convert "
                        "to %r ms, got %r" % (raw_unit, raw_value, float(expected_ms), canonical_ms)
                    )
            elif raw_unit == "cycles":
                metadata = metric.get("conversionMetadata")
                has_metadata = (
                    isinstance(metadata, dict)
                    and set(metadata.keys()) == {"cyclesPerSecond"}
                    and _is_finite_number(metadata.get("cyclesPerSecond"))
                    and metadata.get("cyclesPerSecond") > 0
                )
                if has_metadata:
                    if conversion != "exact":
                        problems.append(
                            "timing metric cycles with conversionMetadata requires "
                            "conversionStatus exact"
                        )
                    expected_ms = _expected_ms(raw_value, raw_unit, metadata.get("cyclesPerSecond"))
                    if expected_ms is None:
                        problems.append(
                            "timing metric cycles conversion could not be recomputed "
                            "for rawValue %r" % (raw_value,)
                        )
                    elif not _is_finite_number(canonical_ms) or canonical_ms < 0:
                        problems.append("timing metric duration requires a finite canonicalValueMs >= 0")
                    elif not _conversion_matches(canonical_ms, expected_ms):
                        problems.append(
                            "timing metric cycles conversion mismatch: rawValue %r at "
                            "%r cycles/second must convert to %r ms, got %r"
                            % (raw_value, metadata.get("cyclesPerSecond"), float(expected_ms), canonical_ms)
                        )
                else:
                    if conversion == "exact":
                        problems.append(
                            "timing metric cycles cannot use conversionStatus exact without "
                            "explicit conversionMetadata.cyclesPerSecond"
                        )
                    if conversion not in ("missing_conversion_metadata", "unsupported"):
                        problems.append(
                            "timing metric cycles without conversionMetadata requires "
                            "conversionStatus missing_conversion_metadata or unsupported"
                        )
                    if canonical_ms is not None:
                        problems.append(
                            "timing metric cycles without conversionMetadata must keep "
                            "canonicalValueMs null"
                        )
        else:
            if raw_value is not None:
                problems.append("timing metric measurementStatus %s must keep rawValue null" % (status,))
            if canonical_ms is not None:
                problems.append("timing metric measurementStatus %s must keep canonicalValueMs null" % (status,))
            if conversion not in ("unsupported", "missing_conversion_metadata"):
                problems.append(
                    "timing metric measurementStatus %s must not claim a completed "
                    "conversion (exact / not_required are forbidden without a measurement)" % (status,)
                )
    elif kind == "counter":
        if raw_unit != "count":
            problems.append("timing metric counter rawUnit must be count, not %r" % (raw_unit,))
        if conversion != "not_required":
            problems.append("timing metric counter conversionStatus must be not_required (counts are not time)")
        if canonical_ms is not None:
            problems.append("timing metric counter canonicalValueMs must be null (a count is not milliseconds)")
        if status == "measured":
            if not _is_finite_number(raw_value):
                problems.append(
                    "timing metric counter rawValue must be a finite number "
                    "(counters may be negative only when their semantics allow it)"
                )
        else:
            if raw_value is not None:
                problems.append("timing metric measurementStatus %s must keep rawValue null" % (status,))
    elif kind == "percentage":
        if raw_unit != "percentage":
            problems.append("timing metric percentage rawUnit must be percentage, not %r" % (raw_unit,))
        if conversion != "not_required":
            problems.append(
                "timing metric percentage conversionStatus must be not_required "
                "(a percentage is not a millisecond duration)"
            )
        if canonical_ms is not None:
            problems.append("timing metric percentage canonicalValueMs must be null")
        denominator = metric.get("denominatorSemantic")
        if not isinstance(denominator, str) or not denominator:
            problems.append(
                "timing metric percentage requires denominatorSemantic "
                "(the percentage denominator must be declared)"
            )
        if status == "measured":
            if not _is_finite_number(raw_value) or raw_value < 0:
                problems.append("timing metric percentage rawValue must be a finite number >= 0")
        else:
            if raw_value is not None:
                problems.append("timing metric measurementStatus %s must keep rawValue null" % (status,))

    if "denominatorSemantic" in metric and kind != "percentage":
        problems.append("timing metric denominatorSemantic is only legal for measurementKind percentage")

    return (not problems), problems


# ---------------------------------------------------------------------------
# Machine guardrail helpers (what timing arithmetic is legal)
# ---------------------------------------------------------------------------


def _metric_arithmetic_invariants(metric):
    """Key timing invariants every arithmetic helper enforces on its inputs.

    Hand-built dicts may not bypass validate_metric: the helpers check the
    same core invariants before doing any arithmetic.
    """
    problems = []
    if metric.get("measurementKind") != "duration":
        problems.append("measurementKind must be duration for timing arithmetic")
    if metric.get("measurementLevel") != "measured_timing":
        problems.append("measurementLevel must be measured_timing for timing arithmetic")
    if metric.get("measurementStatus") != "measured":
        problems.append("measurementStatus must be measured (missing is not zero)")
    if not _is_finite_number(metric.get("canonicalValueMs")) or metric.get("canonicalValueMs") < 0:
        problems.append("canonicalValueMs must be finite and >= 0")
    return problems


def sum_as_frame_duration(metrics, guardrails=None):
    """Frame-duration guardrail (single-metric).

    A frame duration comes from one independent frame-duration metric.
    Multiple frame samples must never be summed into one frame duration -
    a frame-window aggregate (mean / p95 / ...) is a separate metric the
    adapter or normalizer produces. Thread timings and GPU timings run in
    parallel and are never summed into a frame time. Missing is not zero.
    """
    problems = []
    guardrails = guardrails if isinstance(guardrails, dict) else {}
    if not isinstance(metrics, list) or not metrics:
        return None, ["sum_as_frame_duration: empty or missing metric list"]
    if len(metrics) != 1:
        problems.append(
            "sum_as_frame_duration: exactly one independent frame-duration metric "
            "is required - multiple frame samples must never be summed into one "
            "frame duration (use a frame aggregation metric instead)"
        )
    for metric in metrics:
        if not isinstance(metric, dict):
            return None, ["sum_as_frame_duration: non-object metric"]
        metric_id = metric.get("metricId")
        for message in _metric_arithmetic_invariants(metric):
            problems.append("metric %r: %s" % (metric_id, message))
        if metric.get("metricFamily") != "frame":
            problems.append(
                "metric %r is not metricFamily=frame; thread and GPU timings must "
                "never be summed into a frame duration" % (metric_id,)
            )
        if metric.get("clockDomain") != "frame_duration":
            problems.append(
                "metric %r is not clockDomain=frame_duration; cross-clock-domain "
                "summation is forbidden" % (metric_id,)
            )
    if guardrails.get("crossClockDomainSummationAllowed") is True:
        problems.append("registry crossClockDomainSummationAllowed is True; refusing summation")
    if problems:
        return None, problems
    return metrics[0].get("canonicalValueMs"), []


def combine_scope_durations(metrics, guardrails=None):
    """Scope-duration combination guardrail (15.1.1 conservative policy).

    Only cpu_scope / gpu_scope metrics may enter - thread totals
    (game_thread / render_thread / rhi_thread), frame, and gpu are not
    scope-addition primitives. 15.1 has no evidence that two arbitrary
    scopes are mutually non-overlapping, so multi-metric combination is
    rejected outright until 15.3/15.4 provide scope trees, thread identity,
    and verified_non_overlapping evidence. A single metric passes through
    as identity.
    """
    problems = []
    guardrails = guardrails if isinstance(guardrails, dict) else {}
    if not isinstance(metrics, list) or not metrics:
        return None, ["combine_scope_durations: empty or missing metric list"]
    if len(metrics) > 1:
        problems.append(
            "combine_scope_durations: multi-scope arithmetic is not allowed in "
            "15.1 - no additivity evidence exists yet (verified_non_overlapping "
            "scope trees arrive with 15.3/15.4); only single-metric identity passes"
        )
    families = set()
    for metric in metrics:
        if not isinstance(metric, dict):
            return None, ["combine_scope_durations: non-object metric"]
        metric_id = metric.get("metricId")
        for message in _metric_arithmetic_invariants(metric):
            problems.append("metric %r: %s" % (metric_id, message))
        family = metric.get("metricFamily")
        if family not in ("cpu_scope", "gpu_scope"):
            problems.append(
                "metric %r metricFamily=%r is not a scope family - thread totals "
                "(game_thread / render_thread / rhi_thread), frame, and gpu are not "
                "scope-addition primitives" % (metric_id, family)
            )
        families.add(family)
        if not isinstance(metric.get("frameRange"), dict):
            problems.append("metric %r lacks frameRange window identity" % (metric_id,))
    if len(metrics) > 1:
        if len(families) > 1:
            problems.append(
                "metrics span %d metric families; scope arithmetic requires one "
                "metricFamily" % len(families)
            )
        for metric in metrics:
            if metric.get("durationSemantic") == "inclusive":
                problems.append(
                    "metric %r is an inclusive duration; nested inclusive scopes "
                    "must never be summed" % (metric.get("metricId"),)
                )
        if guardrails.get("nestedInclusiveSummationAllowed") is True:
            problems.append("registry nestedInclusiveSummationAllowed is True; refusing scope summation")
        source_refs = {metric.get("sourceRef") for metric in metrics}
        if len(source_refs) > 1:
            problems.append(
                "metrics come from %d different sources; cross-source scope "
                "arithmetic is forbidden" % len(source_refs)
            )
        frame_ranges = {_dumps(metric.get("frameRange")) for metric in metrics}
        if len(frame_ranges) > 1:
            problems.append(
                "metrics span different frame windows; cross-frame scope "
                "arithmetic is forbidden"
            )
    if problems:
        return None, problems
    return metrics[0].get("canonicalValueMs"), []


# ---------------------------------------------------------------------------
# Registry validation
# ---------------------------------------------------------------------------


def validate_registry(registry):
    """Validate the timing source registry. Returns (flags, problems).

    All 26 flags are computed (never hardcoded) and fail closed.
    """
    flags = {name: True for name in VALIDATION_FLAG_NAMES}
    problems = []
    if not isinstance(registry, dict):
        for name in VALIDATION_FLAG_NAMES:
            flags[name] = False
        return flags, ["timing source registry invalid: not an object"]

    def flag_off(name, message):
        flags[name] = False
        problems.append(message)

    if registry.get("schemaVersion") != 1:
        flag_off("schemaVersionValid", "schemaVersion must be exactly 1")
    if registry.get("registryType") != "taagent_timing_sources":
        flag_off("registryTypeValid", "registryType must be exactly 'taagent_timing_sources'")

    for field, flag_name, canonical in (
        ("sourceTypes", "sourceTypesValid", SOURCE_TYPES),
        ("metricFamilies", "metricFamiliesValid", METRIC_FAMILIES),
        ("clockDomains", "clockDomainsValid", CLOCK_DOMAINS),
        ("durationSemantics", "durationSemanticsValid", DURATION_SEMANTICS),
        ("aggregationTypes", "aggregationTypesValid", AGGREGATION_TYPES),
        ("units", "unitsValid", UNITS),
        ("frameIdTypes", "frameIdTypesValid", FRAME_ID_TYPES),
        ("alignmentStatuses", "alignmentStatusesValid", ALIGNMENT_STATUSES),
    ):
        if list(registry.get(field) or []) != list(canonical):
            flag_off(flag_name, "%s must exactly match the canonical list (same order)" % field)

    sources = registry.get("sources")
    if not isinstance(sources, list) or not sources:
        flag_off("sourceIdsUnique", "sources must be a non-empty list")
        flag_off("adapterVersionsValid", "sources missing")
        flag_off("sourceCapabilitiesValid", "sources missing")
        flag_off("claimBoundariesValid", "sources missing")
    else:
        seen_types, seen_adapters = set(), set()
        for index, source in enumerate(sources):
            ctx = "sources[%d]" % index
            if not isinstance(source, dict):
                flag_off("sourceIdsUnique", "%s is not an object" % ctx)
                continue
            actual_keys = set(source.keys())
            required = set(SOURCE_REQUIRED_KEYS)
            allowed = required | set(SOURCE_OPTIONAL_KEYS)
            if not actual_keys.issuperset(required) or not actual_keys.issubset(allowed):
                flag_off(
                    "sourceCapabilitiesValid",
                    "%s key set must be exactly the canonical source keys (missing: %s, extra: %s)"
                    % (ctx, sorted(required - actual_keys), sorted(actual_keys - allowed)),
                )
            source_type = source.get("sourceType")
            adapter_id = source.get("adapterId")
            if not isinstance(source_type, str) or not source_type or not isinstance(adapter_id, str) or not adapter_id:
                flag_off("sourceIdsUnique", "%s sourceType/adapterId must be non-empty strings" % ctx)
            else:
                if source_type in seen_types:
                    flag_off("sourceIdsUnique", "duplicate sourceType %r" % source_type)
                if adapter_id in seen_adapters:
                    flag_off("sourceIdsUnique", "duplicate adapterId %r" % adapter_id)
                seen_types.add(source_type)
                seen_adapters.add(adapter_id)
            if source_type not in SOURCE_TYPES:
                flag_off("sourceTypesValid", "%s sourceType %r is not a supported source type" % (ctx, source_type))
            version = source.get("adapterVersion")
            if not _is_int(version) or version < 1:
                flag_off("adapterVersionsValid", "%s adapterVersion must be an integer >= 1" % ctx)
            if source.get("enabled") not in (True, False):
                flag_off("sourceCapabilitiesValid", "%s enabled must be a boolean" % ctx)
            families = source.get("supportedMetricFamilies")
            if (
                not isinstance(families, list)
                or not families
                or any(family not in METRIC_FAMILIES for family in families)
                or len(set(families)) != len(families)
            ):
                flag_off(
                    "sourceCapabilitiesValid",
                    "%s supportedMetricFamilies must be a non-empty unique subset of the canonical families" % ctx,
                )
            units = source.get("supportedUnits")
            if (
                not isinstance(units, list)
                or not units
                or any(unit not in UNITS for unit in units)
                or len(set(units)) != len(units)
            ):
                flag_off(
                    "sourceCapabilitiesValid",
                    "%s supportedUnits must be a non-empty unique subset of the canonical units" % ctx,
                )
            gpu_support = source.get("supportsGpuTiming")
            if gpu_support not in (True, False, "conditional"):
                flag_off("sourceCapabilitiesValid", "%s supportsGpuTiming must be true, false, or 'conditional'" % ctx)
            else:
                has_gpu_families = bool(families and ("gpu" in families or "gpu_scope" in families))
                if gpu_support is False and has_gpu_families:
                    flag_off(
                        "sourceCapabilitiesValid",
                        "%s declares gpu metric families while supportsGpuTiming is false "
                        "(GPU timing requires an actual GPU measurement capability)" % ctx,
                    )
            if source.get("supportsFrameIdentity") not in (True, False):
                flag_off("sourceCapabilitiesValid", "%s supportsFrameIdentity must be a boolean" % ctx)
            if source.get("supportsCpuScopes") not in (True, False):
                flag_off("sourceCapabilitiesValid", "%s supportsCpuScopes must be a boolean" % ctx)
            if source.get("supportsGpuScopes") not in (True, False):
                flag_off("sourceCapabilitiesValid", "%s supportsGpuScopes must be a boolean" % ctx)
            if families and "cpu_scope" in families and source.get("supportsCpuScopes") is not True:
                flag_off("sourceCapabilitiesValid", "%s declares cpu_scope but supportsCpuScopes is not true" % ctx)
            if families and "gpu_scope" in families and source.get("supportsGpuScopes") is not True:
                flag_off("sourceCapabilitiesValid", "%s declares gpu_scope but supportsGpuScopes is not true" % ctx)
            if source.get("claimBoundary") != CLAIM_BOUNDARY:
                flag_off(
                    "claimBoundariesValid",
                    "%s claimBoundary must exactly equal the canonical timing claim boundary" % ctx,
                )

    if registry.get("metricSchema") != METRIC_SCHEMA_DECLARATION:
        flag_off("metricSchemaValid", "metricSchema must exactly equal the canonical metric schema declaration")

    if set(registry.keys()) != set(REGISTRY_REQUIRED_KEYS):
        flag_off(
            "registrySchemaValid",
            "registry top-level keys must exactly match the canonical schema "
            "(missing: %s, extra: %s)"
            % (
                sorted(set(REGISTRY_REQUIRED_KEYS) - set(registry.keys())),
                sorted(set(registry.keys()) - set(REGISTRY_REQUIRED_KEYS)),
            ),
        )
    if registry.get("conversionContract") != CONVERSION_CONTRACT:
        flag_off(
            "conversionContractValid",
            "conversionContract must exactly equal the canonical conversion contract",
        )
    if registry.get("metricSourceBinding") != METRIC_SOURCE_BINDING:
        flag_off(
            "sourceMetricCapabilityContractValid",
            "metricSourceBinding must exactly equal the canonical metric-source binding contract",
        )

    guardrails = registry.get("guardrails")
    if not isinstance(guardrails, dict) or set(guardrails.keys()) != set(GUARDRAIL_KEYS):
        flag_off("guardrailsValid", "guardrails must carry exactly the 7 canonical keys")
    else:
        for key in GUARDRAIL_KEYS:
            if guardrails.get(key) is not False:
                flag_off("guardrailsValid", "guardrails.%s must be exactly the boolean False" % key)

    if registry.get("frameSelectionPolicy") != FRAME_SELECTION_POLICY:
        flag_off(
            "frameSelectionPolicyValid",
            "frameSelectionPolicy must exactly equal the canonical frame selection contract",
        )

    effective_guardrails = guardrails if isinstance(guardrails, dict) else {}
    if effective_guardrails.get("crossClockDomainSummationAllowed") is not False:
        flag_off("noCrossClockSummation", "crossClockDomainSummationAllowed must be False")
    if effective_guardrails.get("nestedInclusiveSummationAllowed") is not False:
        flag_off("nestedInclusiveSummationForbidden", "nestedInclusiveSummationAllowed must be False")
    if effective_guardrails.get("missingTimingMayBeZero") is not False:
        flag_off("missingNotZero", "missingTimingMayBeZero must be False")
    if effective_guardrails.get("gpuTimingMayBeEstimatedFromStructuralWork") is not False:
        flag_off("gpuTimingRequiresMeasurement", "gpuTimingMayBeEstimatedFromStructuralWork must be False")
    if effective_guardrails.get("timingMayImplyCausality") is not False:
        flag_off("timingDoesNotImplyCausality", "timingMayImplyCausality must be False")
    if effective_guardrails.get("timingMayImplyObjectAttribution") is not False:
        flag_off("timingDoesNotImplyObjectAttribution", "timingMayImplyObjectAttribution must be False")
    if isinstance(sources, list):
        for index, source in enumerate(sources):
            boundary = source.get("claimBoundary") if isinstance(source, dict) else None
            if isinstance(boundary, dict):
                if boundary.get("causalAttributionAllowed") is not False:
                    flag_off(
                        "timingDoesNotImplyCausality",
                        "sources[%d] claimBoundary.causalAttributionAllowed must be False" % index,
                    )
                if boundary.get("objectAttributionAllowed") is not False:
                    flag_off(
                        "timingDoesNotImplyObjectAttribution",
                        "sources[%d] claimBoundary.objectAttributionAllowed must be False" % index,
                    )

    ordered_ok = False
    if isinstance(sources, list):
        ids = [source.get("adapterId") for source in sources if isinstance(source, dict)]
        ordered_ok = ids == sorted(ids) and len(set(ids)) == len(ids)
    flags["deterministicOrdering"] = ordered_ok and all(
        flags[name] is True
        for name in (
            "sourceTypesValid",
            "metricFamiliesValid",
            "clockDomainsValid",
            "durationSemanticsValid",
            "aggregationTypesValid",
            "unitsValid",
            "frameIdTypesValid",
            "alignmentStatusesValid",
        )
    )

    if _registry_has_scene_tokens(registry):
        flag_off(
            "noSceneSpecificFacts",
            "registry must not mention scene identity, actors, or the current capture",
        )
    if _registry_has_expression_keys(registry):
        flag_off(
            "noExecutableExpressions",
            "registry must not carry executable expression / command fields",
        )

    return flags, problems


def registry_status(flags, problems):
    """A registry is valid only when every flag is True and no problems exist."""
    if not isinstance(flags, dict):
        return "invalid"
    if all(flags.values()) and not problems:
        return "valid"
    return "invalid"


# ---------------------------------------------------------------------------
# Self-scan hygiene
# ---------------------------------------------------------------------------


def _import_scan():
    """This module must stay a pure contract module."""
    if not __file__:
        return True
    forbidden = (
        "openai",
        "anthropic",
        "unreal",
        "renderdoc",
        "subprocess",
        "requests",
        "urllib",
        "socket",
        "mcp",
        "editor",
    )
    try:
        with open(__file__, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return True
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("from "):
            if any(token in stripped.lower() for token in forbidden):
                return False
    return True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def default_paths():
    base = os.path.dirname(os.path.abspath(__file__))
    saved = os.path.abspath(os.path.join(base, "..", "..", "Saved", "TAAgent"))
    return {
        "registry": os.path.join(base, "timing_source_registry.json"),
        "output": os.path.join(saved, "timing_source_registry_validation.json"),
    }


def _read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    paths = default_paths()
    parser = argparse.ArgumentParser(description="TAAgent 15.1 timing source registry validator")
    parser.add_argument("--registry", default=paths["registry"])
    parser.add_argument("--output", default=paths["output"])
    args = parser.parse_args(argv)

    registry = None
    parse_problem = None
    try:
        registry = json.loads(_read_text(args.registry))
    except (OSError, ValueError) as exc:
        parse_problem = "timing source registry unreadable or not valid JSON: %s" % exc

    if registry is None:
        flags = {name: False for name in VALIDATION_FLAG_NAMES}
        problems = [parse_problem or "timing source registry missing"]
    else:
        flags, problems = validate_registry(registry)

    source_count = 0
    if isinstance(registry, dict) and isinstance(registry.get("sources"), list):
        source_count = len(registry.get("sources"))

    artifact = {
        "schemaVersion": 1,
        "reportType": "timing_source_registry_validation",
        "registryStatus": registry_status(flags, problems),
        "sourceCount": source_count,
        "validation": {name: flags.get(name, False) for name in VALIDATION_FLAG_NAMES},
        "problems": problems,
    }
    text = _dumps(artifact) + "\n"
    _write_text(args.output, text)
    print("timing source registry validation -> %s" % args.output)
    print("registryStatus: %s, sources: %d, problems: %d" % (artifact["registryStatus"], source_count, len(problems)))
    if problems:
        for problem in problems:
            print("  - %s" % problem)
    return 0 if artifact["registryStatus"] == "valid" else 1


if __name__ == "__main__":
    sys.exit(main())
