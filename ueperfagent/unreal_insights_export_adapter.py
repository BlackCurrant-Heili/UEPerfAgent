"""Stage 15.3 - Unreal Insights Export Adapter (deterministic, fail-closed).

Existing Unreal Insights Export Artifact + explicit Adapter Config
-> deterministic export parsing -> per-frame / per-scope timing evidence.

15.3 answers only: "what does this Unreal Insights export record, frame by
frame, scope by scope, as explicit rows?" It never picks representative
frames, never finds slow scopes, never produces bottleneck claims, never
attributes timing to actors, and never infers event semantics from event
names ("BasePass" is a name, not a gpu_scope).

Scope boundary (hard):
  - This adapter parses an EXISTING Unreal Insights export artifact that a
    human exported from the Insights tooling. It never reads a .utrace
    session file, never opens TraceServices, never drives the Insights GUI,
    and never starts or stops a capture. A *.utrace source path is refused
    up front with RAW_UTRACE_NOT_SUPPORTED.
  - v1 implements exactly one explicit export format:
    format: "delimited_table" with a config-declared delimiter. There is no
    CSV / TSV / JSON / HTML format detection and no claim that other export
    shapes are supported.
  - Frame / event identity is explicit only: frame identity comes from the
    configured frame column (insights_frame_index) or from an explicitly
    declared capture_relative_row_order mode (capture_relative_index).
    Row order alone never becomes a frame index unless the config says so.
  - Event identity (eventNameColumn plus optional eventId / track / thread /
    depth / parentId columns) is provenance context only. Depth / parentId
    never become additivity evidence; exclusive durations are only ever
    whatever the export itself recorded per event (durationSemantic
    "exclusive" mapping), never inclusive-minus-children arithmetic.

The 15.1 timing contract (timing_evidence.py) is the ONLY timing metric
schema. This adapter imports and reuses:
  - validate_registry() / validate_metric() / timing_snapshot_id()
  - the canonical metric family / clock domain / measurement kind / level /
    status / unit enums (never a second hand-written schema)

Fail-closed discipline:
  - the registry is re-validated live before any parsing (the saved
    validation artifact is not trusted)
  - the adapter config has an exact schema (no undeclared keys, no
    expression / script / command / eval fields, no budgets, no rules)
  - source bytes, adapter config, and registry are hashed before and after
    parsing; any change makes the whole artifact invalid
  - malformed numeric cells fail the whole artifact (no silent skips)
  - empty cells are missing (never 0 ms), real "0"/"0.0" is measured zero
  - every produced metric passes validate_metric() or the artifact is
    invalid with no partial metric output (frames = [])
  - only aggregation=sample / sampleCount=1 metrics are produced; the
    export is declared per_frame_event_sample, and any export that is
    actually an aggregate table is out of contract for v1 (no aggregate
    declaration exists in the config schema, so none can be claimed)
  - no aggregation, no warm-up removal, no outlier removal, no frame
    selection, no GPU estimation, alignmentStatus stays "unverified"
  - frames group consecutive source records with the same frame id
    (repeated frame ids are legal and group into one frame; the sequence
    must be non-decreasing), and every source record becomes exactly one
    event - nothing is dropped, merged, or reordered
  - metrics stay inside events: metricId is
    insights.<metricKey>.frame.<frameId>.event.<eventOrdinal>, where
    eventOrdinal is the source-record-order ordinal WITHIN the frame (not a
    cross-capture identity, never a UUID)
  - no actor attribution, no causal claims, no bottleneck claims, no
    severity / priority / recommendation / optimization keys anywhere in
    the artifact (recursively enforced)

Reused contract (timing_evidence.py) keeps this module a thin adapter:
no metric schema, no clock-domain table, no conversion factors, and no
timing-snapshot algorithm are redefined here.
"""

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import sys
from decimal import Decimal, InvalidOperation

# ---------------------------------------------------------------------------
# Load the 15.1 timing contract module (single source of truth)
# ---------------------------------------------------------------------------

_DIR = os.path.dirname(os.path.abspath(__file__))

_TE_SPEC = importlib.util.spec_from_file_location(
    "timing_evidence", os.path.join(_DIR, "timing_evidence.py")
)
timing_evidence = importlib.util.module_from_spec(_TE_SPEC)
_TE_SPEC.loader.exec_module(timing_evidence)

# Aliases: canonical enums stay owned by timing_evidence (no redefinition).
METRIC_FAMILIES = timing_evidence.METRIC_FAMILIES
DURATION_SEMANTICS = timing_evidence.DURATION_SEMANTICS
FRAME_ID_TYPES = timing_evidence.FRAME_ID_TYPES
MEASUREMENT_KINDS = timing_evidence.MEASUREMENT_KINDS
UNITS = timing_evidence.UNITS
TIME_UNITS = timing_evidence.TIME_UNITS
FAMILY_CLOCK_DOMAIN = timing_evidence.FAMILY_CLOCK_DOMAIN

# ---------------------------------------------------------------------------
# Adapter constants
# ---------------------------------------------------------------------------

REPORT_TYPE = "unreal_insights_timing_evidence"
CONFIG_TYPE = "ue_insights_export_adapter_config"
SOURCE_TYPE = "unreal_insights_export"
ADAPTER_ID = "ue_insights_export_v1"
ALIGNMENT_STATUS = "unverified"

# The only export format v1 implements. No format sniffing, no claims about
# other export shapes; anything else is refused by the config contract.
EXPORT_FORMAT = "delimited_table"
EXPORT_FORMATS = (EXPORT_FORMAT,)

# The export is declared per-frame / per-event sample granularity. v1 has no
# aggregate-table declaration in its config schema, so an aggregate export
# cannot be declared and is out of contract (it would otherwise be
# mislabeled as per-event samples).
EXPORT_GRANULARITY = "per_frame_event_sample"
EXPORT_GRANULARITIES = (EXPORT_GRANULARITY,)

VALID_ENCODINGS = ("utf-8", "utf-8-sig")

# Delimiters the Python csv parser refuses or treats as record structure
# (never as a field separator): rejected explicitly by the config contract,
# so the parser boundary never sees them.
INVALID_DELIMITERS = ("\r", "\n", '"')

# Exact adapter-config top-level schema. Any undeclared key is invalid.
CONFIG_REQUIRED_KEYS = (
    "schemaVersion",
    "configType",
    "sourceType",
    "adapterId",
    "adapterVersion",
    "format",
    "encoding",
    "delimiter",
    "exportGranularity",
    "frameIdentity",
    "eventIdentity",
    "columns",
    "metricMappings",
)

FRAME_IDENTITY_COLUMN_KEYS = ("mode", "columnName", "frameIdType")
FRAME_IDENTITY_RELATIVE_KEYS = ("mode", "frameIdType")

# Event identity is provenance only: eventNameColumn is required, the
# optional columns enrich provenance and are never used to fabricate
# hierarchy or additivity.
EVENT_CONTEXT_OPTIONAL_COLUMNS = (
    "eventIdColumn",
    "trackColumn",
    "threadColumn",
    "depthColumn",
    "parentIdColumn",
)
EVENT_IDENTITY_ALLOWED_KEYS = ("eventNameColumn",) + EVENT_CONTEXT_OPTIONAL_COLUMNS
CONTEXT_KEY_NAMES = {
    "eventIdColumn": "eventId",
    "trackColumn": "track",
    "threadColumn": "thread",
    "depthColumn": "depth",
    "parentIdColumn": "parentId",
}

# The export's structural-column contract. v1 implements exactly one
# deterministic header policy: the header is the first non-empty record.
# A real export with a metadata preamble would need an explicit
# headerRowIndex / preamble schema here (15.3 does not heuristically skip
# preamble rows); that extension is deferred until a real export proves one.
HEADER_POLICIES = ("first_non_empty_record",)
COLUMNS_KEYS = ("headerPolicy",)

MAPPING_REQUIRED_KEYS = (
    "columnName",
    "metricKey",
    "metricFamily",
    "measurementKind",
    "rawUnit",
    "durationSemantic",
    "required",
)
MAPPING_OPTIONAL_KEYS = ("sourceMetricKey", "denominatorSemantic")

DURATION_KIND_SEMANTICS = (
    "inclusive",
    "exclusive",
    "sample",
    "aggregate",
    "frame_total",
    "unknown",
)
PERCENTAGE_KIND_SEMANTICS = ("sample", "aggregate", "unknown")

# Machine reason codes only - never free text in the artifact.
REASON_CODES = (
    "INSIGHTS_TIMING_EVIDENCE_READY",
    "REGISTRY_INVALID",
    "ADAPTER_CONFIG_INVALID",
    "SOURCE_MISSING",
    "SOURCE_CHANGED_DURING_PARSE",
    "CONFIG_CHANGED_DURING_PARSE",
    "REGISTRY_CHANGED_DURING_PARSE",
    "SOURCE_ENCODING_INVALID",
    "EXPORT_PARSE_INVALID",
    "HEADER_INVALID",
    "REQUIRED_COLUMN_MISSING",
    "DUPLICATE_COLUMN",
    "FRAME_ID_INVALID",
    "FRAME_ORDER_INVALID",
    "NUMERIC_VALUE_INVALID",
    "TIMING_METRIC_INVALID",
    "NO_TIMING_SAMPLES",
    "ARTIFACT_VALIDATION_FAILED",
    "GPU_TIMING_UNAVAILABLE",
    "RAW_UTRACE_NOT_SUPPORTED",
)

# Every artifact validation flag is computed; none are decorative.
VALIDATION_FLAG_NAMES = (
    "registryValid",
    "adapterConfigValid",
    "adapterIdentityMatchesRegistry",
    "sourceReadable",
    "sourceHashStable",
    "configHashStable",
    "registryHashStable",
    "exportStructureValid",
    "headerValid",
    "configuredMappingsValid",
    "frameIdentityValid",
    "frameOrderValid",
    "eventOrderPreserved",
    "numericValuesValid",
    "sourceCapabilitiesRespected",
    "metricContractsValid",
    "gpuTimingNotEstimated",
    "missingNotConvertedToZero",
    "noAggregationPerformed",
    "noWarmupFiltering",
    "noOutlierFiltering",
    "noFrameSelection",
    "alignmentRemainsUnverified",
    "sourceProvenanceComplete",
    "snapshotIdValid",
    "summaryArithmeticValid",
    "availabilityArithmeticValid",
    "artifactStructureValid",
    "metricOrderDeterministic",
    "noActorAttribution",
    "noCausalClaims",
    "noBottleneckClaims",
    "noExecutableExpressions",
    "noCaptureActions",
    "noRawUtraceReads",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
)

# Audit operation names. The adapter records what it actually did; the
# behavioral validation flags are computed from this log (plus structural
# output checks), so they flip under corruption instead of being constants.
AUDIT_OP_NAMES = (
    "registry_validated",
    "config_validated",
    "source_read",
    "export_parsed",
    "missing_recorded",
    "zero_measured",
    "metric_validated",
    "gpu_timing_estimated",
    "missing_converted_to_zero",
    "aggregation_performed",
    "warmup_filtering_performed",
    "outlier_filtering_performed",
    "frame_selection_performed",
    "alignment_upgraded",
    "executable_expression_evaluated",
    "capture_action_performed",
    "raw_utrace_read_performed",
    "llm_call_performed",
    "mcp_call_performed",
    "scene_read_performed",
    "actor_attribution_recorded",
    "causal_claim_recorded",
    "bottleneck_claim_recorded",
)

# Config key groups that must never exist (exact, case-insensitive). All
# groups fail config validation; each group also feeds its own validation
# flag so a synthetic injection flips exactly the right flag.
EXPRESSION_FORBIDDEN_KEYS = timing_evidence.FORBIDDEN_EXPRESSION_KEYS + (
    "budget",
    "budgetms",
    "slowthreshold",
    "targetfps",
    "criticalframems",
    "threshold",
)
ACTOR_ATTRIBUTION_KEYS = ("actorattribution", "actorname", "componentname", "materialname")
CAUSAL_CLAIM_KEYS = ("causalclaim", "causalobject")
BOTTLENECK_CLAIM_KEYS = (
    "bottleneck",
    "severity",
    "priority",
    "recommendation",
    "optimization",
    "slowest",
    "worst",
)
CONFIG_FORBIDDEN_KEYS = (
    EXPRESSION_FORBIDDEN_KEYS + ACTOR_ATTRIBUTION_KEYS + CAUSAL_CLAIM_KEYS + BOTTLENECK_CLAIM_KEYS
)

# Artifact-level recursive key ban: severity / bottleneck / priority /
# recommendation / optimization / causalClaim / actorAttribution (and the
# narrow actor / causal key spellings) never appear anywhere in the output.
ARTIFACT_FORBIDDEN_KEYS = ACTOR_ATTRIBUTION_KEYS + CAUSAL_CLAIM_KEYS + BOTTLENECK_CLAIM_KEYS

# Scene-token hygiene reuses the 15.1 contract token list (the joined
# tokens never appear in this module's source either).
_SCENE_TOKENS = timing_evidence.FORBIDDEN_SCENE_TOKENS

# ---------------------------------------------------------------------------
# Deterministic IO helpers (monkeypatchable in tests for stability checks)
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


def _read_source_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _walk_keys(value):
    keys = []

    def collect(item):
        if isinstance(item, dict):
            for key in item.keys():
                if isinstance(key, str):
                    keys.append(key)
            for child in item.values():
                collect(child)
        elif isinstance(item, list):
            for child in item:
                collect(child)

    collect(value)
    return keys


def _walk_strings(value):
    strings = []
    if isinstance(value, dict):
        for child in value.values():
            strings.extend(_walk_strings(child))
    elif isinstance(value, list):
        for child in value:
            strings.extend(_walk_strings(child))
    elif isinstance(value, str):
        strings.append(value)
    return strings


def _has_keys(config, key_group):
    if not isinstance(config, dict):
        return False
    lowered = [key.lower() for key in _walk_keys(config)]
    return any(key in key_group for key in lowered)


def _config_has_expression_keys(config):
    return _has_keys(config, EXPRESSION_FORBIDDEN_KEYS)


def _config_has_actor_keys(config):
    return _has_keys(config, ACTOR_ATTRIBUTION_KEYS)


def _config_has_causal_keys(config):
    return _has_keys(config, CAUSAL_CLAIM_KEYS)


def _config_has_bottleneck_keys(config):
    return _has_keys(config, BOTTLENECK_CLAIM_KEYS)


def _config_has_forbidden_keys(config):
    return _has_keys(config, CONFIG_FORBIDDEN_KEYS)


def _config_has_scene_tokens(config):
    lowered = [text.lower() for text in _walk_strings(config) + _walk_keys(config)]
    return any(token in text for token in _SCENE_TOKENS for text in lowered)


def _is_utrace_path(path):
    """Raw .utrace session files are out of contract, refused before any read."""
    return isinstance(path, str) and path.lower().endswith(".utrace")


# ---------------------------------------------------------------------------
# Snapshot id (calls the 15.1 frozen contract; never reimplemented here)
# ---------------------------------------------------------------------------


def _compute_snapshot_id(source_sha256, adapter_version, parse_config_hash):
    return timing_evidence.timing_snapshot_id(
        source_sha256, SOURCE_TYPE, ADAPTER_ID, adapter_version, parse_config_hash
    )


# ---------------------------------------------------------------------------
# Registry / source resolution (live re-validation, never a cached artifact)
# ---------------------------------------------------------------------------


def resolve_insights_source(registry):
    """Resolve the unreal_insights_export source definition in the registry."""
    sources = registry.get("sources") if isinstance(registry, dict) else None
    if not isinstance(sources, list):
        return None
    for source in sources:
        if isinstance(source, dict) and source.get("sourceType") == SOURCE_TYPE:
            return source
    return None


# ---------------------------------------------------------------------------
# Adapter config validation (exact schema, fail closed)
# ---------------------------------------------------------------------------


def _adapter_identity_matches(config, insights_source):
    if not isinstance(config, dict) or not isinstance(insights_source, dict):
        return False
    return (
        config.get("sourceType") == SOURCE_TYPE
        and config.get("adapterId") == ADAPTER_ID
        and config.get("adapterId") == insights_source.get("adapterId")
        and config.get("adapterVersion") == insights_source.get("adapterVersion")
    )


def _config_capabilities_ok(config, insights_source):
    """Every configured mapping must bind to the source's declared capabilities."""
    if not isinstance(config, dict) or not isinstance(insights_source, dict):
        return False
    supported_families = insights_source.get("supportedMetricFamilies")
    supported_units = insights_source.get("supportedUnits")
    if not isinstance(supported_families, list) or not isinstance(supported_units, list):
        return False
    for mapping in config.get("metricMappings", []):
        if not isinstance(mapping, dict):
            return False
        if mapping.get("metricFamily") not in supported_families:
            return False
        if mapping.get("rawUnit") not in supported_units:
            return False
        if mapping.get("metricFamily") in ("gpu", "gpu_scope") and insights_source.get(
            "supportsGpuTiming"
        ) not in (True, "conditional"):
            return False
        if mapping.get("metricFamily") == "gpu_scope" and insights_source.get("supportsGpuScopes") is not True:
            return False
        if mapping.get("metricFamily") == "cpu_scope" and insights_source.get("supportsCpuScopes") is not True:
            return False
    return True


def validate_adapter_config(config, registry, insights_source):
    """Validate the adapter config. Returns (ok, problems).

    problems are human-readable diagnostics for the caller; the artifact
    only ever carries the machine reason code ADAPTER_CONFIG_INVALID.
    """
    problems = []
    if not isinstance(config, dict):
        return False, ["adapter config invalid: not an object"]

    if set(config.keys()) != set(CONFIG_REQUIRED_KEYS):
        problems.append(
            "adapter config top-level keys must exactly match the declared schema "
            "(missing: %s, extra: %s)"
            % (
                sorted(set(CONFIG_REQUIRED_KEYS) - set(config.keys())),
                sorted(set(config.keys()) - set(CONFIG_REQUIRED_KEYS)),
            )
        )
    if config.get("schemaVersion") != 1:
        problems.append("adapter config schemaVersion must be exactly 1")
    if config.get("configType") != CONFIG_TYPE:
        problems.append("adapter config configType must be exactly %r" % CONFIG_TYPE)
    if config.get("sourceType") != SOURCE_TYPE:
        problems.append("adapter config sourceType must be exactly %r" % SOURCE_TYPE)
    if config.get("adapterId") != ADAPTER_ID:
        problems.append("adapter config adapterId must be exactly %r" % ADAPTER_ID)
    adapter_version = config.get("adapterVersion")
    if not isinstance(adapter_version, int) or isinstance(adapter_version, bool) or adapter_version < 1:
        problems.append("adapter config adapterVersion must be an integer >= 1")
    elif isinstance(insights_source, dict) and adapter_version != insights_source.get("adapterVersion"):
        problems.append(
            "adapter config adapterVersion %r must exactly match the registry "
            "source definition (%r)" % (adapter_version, insights_source.get("adapterVersion"))
        )
    if isinstance(insights_source, dict) and insights_source.get("enabled") is not True:
        problems.append("registry unreal_insights_export source must be enabled=true to parse")
    if config.get("format") != EXPORT_FORMAT:
        problems.append(
            "adapter config format must be exactly %r (the only export format "
            "v1 implements; no other export shape is claimed)" % EXPORT_FORMAT
        )
    if config.get("encoding") not in VALID_ENCODINGS:
        problems.append("adapter config encoding must be one of %s" % (VALID_ENCODINGS,))
    delimiter = config.get("delimiter")
    if not isinstance(delimiter, str) or len(delimiter) != 1:
        problems.append("adapter config delimiter must be exactly one character")
    elif delimiter in INVALID_DELIMITERS:
        problems.append(
            "adapter config delimiter %r is not a valid Python csv field "
            "separator (newline and quote characters are record structure, "
            "not delimiters)" % (delimiter,)
        )
    if config.get("exportGranularity") != EXPORT_GRANULARITY:
        problems.append(
            "adapter config exportGranularity must be exactly %r (aggregate "
            "tables have no declaration in v1 and are out of contract)"
            % EXPORT_GRANULARITY
        )

    frame_identity = config.get("frameIdentity")
    if not isinstance(frame_identity, dict):
        problems.append("adapter config frameIdentity must be an object")
    else:
        mode = frame_identity.get("mode")
        if mode == "column":
            if set(frame_identity.keys()) != set(FRAME_IDENTITY_COLUMN_KEYS):
                problems.append(
                    "frameIdentity mode column requires exactly mode / columnName / "
                    "frameIdType (missing or extra keys present)"
                )
            if not isinstance(frame_identity.get("columnName"), str) or not frame_identity.get("columnName"):
                problems.append("frameIdentity columnName must be a non-empty string")
            if frame_identity.get("frameIdType") != "insights_frame_index":
                problems.append(
                    "frameIdentity mode column requires frameIdType "
                    "insights_frame_index (only an explicit export frame "
                    "identity; row order never becomes a frame index)"
                )
        elif mode == "capture_relative_row_order":
            if set(frame_identity.keys()) != set(FRAME_IDENTITY_RELATIVE_KEYS):
                problems.append(
                    "frameIdentity mode capture_relative_row_order requires exactly "
                    "mode / frameIdType (missing or extra keys present)"
                )
            if frame_identity.get("frameIdType") != "capture_relative_index":
                problems.append(
                    "frameIdentity mode capture_relative_row_order requires "
                    "frameIdType capture_relative_index"
                )
        else:
            problems.append(
                "frameIdentity mode must be column or capture_relative_row_order"
            )

    event_identity = config.get("eventIdentity")
    if not isinstance(event_identity, dict):
        problems.append("adapter config eventIdentity must be an object")
    else:
        if set(event_identity.keys()) - set(EVENT_IDENTITY_ALLOWED_KEYS):
            problems.append(
                "eventIdentity may only carry eventNameColumn / eventIdColumn / "
                "trackColumn / threadColumn / depthColumn / parentIdColumn"
            )
        if "eventNameColumn" not in event_identity:
            problems.append("eventIdentity requires eventNameColumn")
        for key in event_identity:
            if not isinstance(event_identity.get(key), str) or not event_identity.get(key):
                problems.append("eventIdentity %s must be a non-empty string" % key)

    columns = config.get("columns")
    if not isinstance(columns, dict):
        problems.append("adapter config columns must be an object")
    else:
        if set(columns.keys()) != set(COLUMNS_KEYS):
            problems.append("adapter config columns must carry exactly headerPolicy")
        if columns.get("headerPolicy") not in HEADER_POLICIES:
            problems.append(
                "adapter config columns.headerPolicy must be exactly "
                "first_non_empty_record (no heuristic preamble skipping in v1)"
            )

    mappings = config.get("metricMappings")
    if not isinstance(mappings, list) or not mappings:
        problems.append("adapter config metricMappings must be a non-empty list")
    else:
        seen_names, seen_keys = set(), set()
        for index, mapping in enumerate(mappings):
            ctx = "metricMappings[%d]" % index
            if not isinstance(mapping, dict):
                problems.append("%s is not an object" % ctx)
                continue
            allowed = set(MAPPING_REQUIRED_KEYS) | set(MAPPING_OPTIONAL_KEYS)
            if not set(mapping.keys()).issubset(allowed) or not set(MAPPING_REQUIRED_KEYS).issubset(set(mapping.keys())):
                problems.append(
                    "%s keys must be exactly the declared mapping schema "
                    "(missing: %s, extra: %s)"
                    % (ctx, sorted(set(MAPPING_REQUIRED_KEYS) - set(mapping.keys())), sorted(set(mapping.keys()) - allowed))
                )
            column_name = mapping.get("columnName")
            if not isinstance(column_name, str) or not column_name:
                problems.append("%s columnName must be a non-empty string" % ctx)
            else:
                if column_name in seen_names:
                    problems.append("%s duplicates columnName %r (one export column may not map to two metricKeys)" % (ctx, column_name))
                seen_names.add(column_name)
            metric_key = mapping.get("metricKey")
            if not isinstance(metric_key, str) or not metric_key:
                problems.append("%s metricKey must be a non-empty string" % ctx)
            else:
                if metric_key in seen_keys:
                    problems.append("%s duplicates metricKey %r" % (ctx, metric_key))
                seen_keys.add(metric_key)
            if mapping.get("metricFamily") not in METRIC_FAMILIES:
                problems.append("%s metricFamily must be a canonical 15.1 family" % ctx)
            if mapping.get("measurementKind") not in MEASUREMENT_KINDS:
                problems.append("%s measurementKind must be a canonical 15.1 kind" % ctx)
            if mapping.get("rawUnit") not in UNITS:
                problems.append("%s rawUnit must be a canonical 15.1 unit" % ctx)
            if mapping.get("durationSemantic") not in DURATION_SEMANTICS:
                problems.append("%s durationSemantic must be a canonical 15.1 semantic" % ctx)
            if not isinstance(mapping.get("required"), bool):
                problems.append("%s required must be exactly a boolean" % ctx)
            if "sourceMetricKey" in mapping and (
                not isinstance(mapping.get("sourceMetricKey"), str) or not mapping.get("sourceMetricKey")
            ):
                problems.append("%s sourceMetricKey must be a non-empty string when present" % ctx)
            kind = mapping.get("measurementKind")
            unit = mapping.get("rawUnit")
            semantic = mapping.get("durationSemantic")
            family = mapping.get("metricFamily")
            if kind == "duration" and unit not in TIME_UNITS:
                problems.append("%s duration kind requires a time/cycle unit" % ctx)
            if kind == "duration" and semantic not in DURATION_KIND_SEMANTICS:
                problems.append("%s duration kind cannot use durationSemantic %r" % (ctx, semantic))
            if kind == "counter" and unit != "count":
                problems.append("%s counter kind requires rawUnit count" % ctx)
            if kind == "counter" and semantic != "counter":
                problems.append("%s counter kind requires durationSemantic counter" % ctx)
            if kind == "percentage" and unit != "percentage":
                problems.append("%s percentage kind requires rawUnit percentage" % ctx)
            if kind == "percentage" and semantic not in PERCENTAGE_KIND_SEMANTICS:
                problems.append("%s percentage kind cannot use durationSemantic %r" % (ctx, semantic))
            if kind == "percentage":
                denominator = mapping.get("denominatorSemantic")
                if not isinstance(denominator, str) or not denominator:
                    problems.append("%s percentage kind requires denominatorSemantic" % ctx)
            elif "denominatorSemantic" in mapping:
                problems.append("%s denominatorSemantic is only legal for percentage kind" % ctx)
            if family == "counter" and kind not in ("counter", "percentage"):
                problems.append("%s counter family requires counter or percentage kind" % ctx)
            if kind in ("counter", "percentage") and family != "counter":
                problems.append("%s %s kind requires metricFamily counter" % (ctx, kind))

    # One physical export column plays exactly one role: frame identity,
    # event context, or metric mapping - never two.
    role_columns = []
    if isinstance(frame_identity, dict) and frame_identity.get("mode") == "column":
        role_columns.append(("frameIdentity", frame_identity.get("columnName")))
    if isinstance(event_identity, dict):
        for key, column_name in event_identity.items():
            if isinstance(column_name, str) and column_name:
                role_columns.append(("eventIdentity.%s" % key, column_name))
    if isinstance(mappings, list):
        for index, mapping in enumerate(mappings):
            if isinstance(mapping, dict) and isinstance(mapping.get("columnName"), str):
                role_columns.append(("metricMappings[%d]" % index, mapping.get("columnName")))
    seen_columns = {}
    for role, column_name in role_columns:
        if column_name in seen_columns:
            problems.append(
                "export column %r is declared by both %s and %s (one physical "
                "column has exactly one role)" % (column_name, seen_columns[column_name], role)
            )
        seen_columns[column_name] = role

    if not _config_capabilities_ok(config, insights_source):
        problems.append(
            "every configured mapping metricFamily / rawUnit must be supported by "
            "the registry unreal_insights_export source definition (capability binding)"
        )
    if _config_has_forbidden_keys(config):
        problems.append(
            "adapter config must not carry executable expression / command fields, "
            "budget / slowness definitions, actor attribution, causal claims, or "
            "bottleneck terms"
        )
    if _config_has_scene_tokens(config):
        problems.append("adapter config must not mention scene identity or actor names")

    return (not problems), problems


# ---------------------------------------------------------------------------
# Behavioral validation flags (computed from the audit log + structure)
# ---------------------------------------------------------------------------


def compute_behavior_flags(ops, metrics, record_count, event_count, alignment_status):
    """Compute the behavioral flags from the adapter's operation audit log.

    metrics may be None (no structural metric checks). These flags are real
    computations: feeding a synthetic audit log flips them.
    """
    ops = ops if isinstance(ops, list) else []
    metric_list = metrics if isinstance(metrics, list) else []
    return {
        "gpuTimingNotEstimated": "gpu_timing_estimated" not in ops,
        "missingNotConvertedToZero": "missing_converted_to_zero" not in ops
        and not any(
            metric.get("measurementStatus") == "missing" and metric.get("rawValue") == 0.0
            for metric in metric_list
        ),
        "noAggregationPerformed": "aggregation_performed" not in ops
        and all(
            metric.get("aggregation") == "sample" and metric.get("sampleCount") == 1
            for metric in metric_list
        ),
        # Every parsed source record becomes exactly one event: grouping
        # consecutive records into frames is not selection, so the invariant
        # is event_count == record_count (not frame_count == record_count -
        # repeated frame ids legitimately reduce the frame count).
        "noWarmupFiltering": "warmup_filtering_performed" not in ops and event_count == record_count,
        "noOutlierFiltering": "outlier_filtering_performed" not in ops and event_count == record_count,
        "noFrameSelection": "frame_selection_performed" not in ops and event_count == record_count,
        "alignmentRemainsUnverified": "alignment_upgraded" not in ops and alignment_status == "unverified",
    }


def check_metric_order(event_metrics, config_mappings):
    """Metrics inside one event must follow the adapter config mapping order."""
    if not isinstance(event_metrics, list) or not isinstance(config_mappings, list):
        return False
    expected = [
        "insights.%s.frame." % mapping.get("metricKey")
        for mapping in config_mappings
        if isinstance(mapping, dict) and mapping.get("metricKey")
    ]
    actual = [metric.get("metricId", "") for metric in event_metrics if isinstance(metric, dict)]
    if len(actual) != len(expected):
        return False
    return all(metric_id.startswith(prefix) for metric_id, prefix in zip(actual, expected))


def check_event_order(frames):
    """Events must appear in source record order (no sorting, no selection)."""
    if not isinstance(frames, list):
        return False
    previous = None
    for frame in frames:
        events = frame.get("events") if isinstance(frame, dict) else None
        if not isinstance(events, list):
            return False
        for event in events:
            index = event.get("sourceRecordIndex") if isinstance(event, dict) else None
            if not isinstance(index, int) or isinstance(index, bool):
                return False
            if previous is not None and index <= previous:
                return False
            previous = index
    return True


# ---------------------------------------------------------------------------
# Final ready gate (15.2.1 discipline reused): an artifact is only "ready"
# when every validation flag is True AND it carries at least one frame and
# one metric.
# ---------------------------------------------------------------------------


def _validate_reason_codes(artifact_status, reason_codes):
    """Hard bidirectional invariant between artifactStatus and reasonCodes.

    - every code must be a declared machine code
    - ready artifacts must carry INSIGHTS_TIMING_EVIDENCE_READY first
    - invalid artifacts must never carry INSIGHTS_TIMING_EVIDENCE_READY
    """
    problems = []
    if not isinstance(reason_codes, list) or not reason_codes:
        return False, ["reasonCodes must be a non-empty list"]
    for code in reason_codes:
        if code not in REASON_CODES:
            problems.append("reasonCodes carries undeclared machine code %r" % (code,))
    if artifact_status == "ready":
        if reason_codes[0] != "INSIGHTS_TIMING_EVIDENCE_READY":
            problems.append(
                "ready artifact must carry INSIGHTS_TIMING_EVIDENCE_READY as reasonCodes[0]"
            )
    elif artifact_status == "invalid":
        if "INSIGHTS_TIMING_EVIDENCE_READY" in reason_codes:
            problems.append("invalid artifact must not carry INSIGHTS_TIMING_EVIDENCE_READY")
    else:
        problems.append("artifactStatus %r is not ready / invalid" % (artifact_status,))
    return (not problems), problems


def _ready_gate_passes(flags, frame_list, metric_list):
    """Final publishability gate: every validation flag must be True and the
    artifact must contain at least one frame and at least one metric."""
    if not isinstance(frame_list, list) or not frame_list:
        return False
    if not isinstance(metric_list, list) or not metric_list:
        return False
    return all(flags.get(name) is True for name in VALIDATION_FLAG_NAMES)


def validate_insights_timing_artifact(artifact, registry, config=None):
    """Recompute publishability facts from a (possibly on-disk) artifact.

    Structure + the frozen 15.1 registry contract only: the raw export is
    never re-read here (raw lineage belongs to sourceSha256 and the source
    stability check). Returns (ok, problems, computed_flags) where
    computed_flags holds the key validation flags recomputed independently
    of artifact.validation, so a tampered on-disk artifact is caught.
    """
    problems = []
    computed = {}
    if not isinstance(artifact, dict):
        return False, ["insights timing artifact invalid: not an object"], {}
    if not isinstance(registry, dict):
        return False, ["insights timing artifact invalid: registry missing"], {}

    status = artifact.get("artifactStatus")
    frames = artifact.get("frames") if isinstance(artifact.get("frames"), list) else None
    summary = artifact.get("summary") if isinstance(artifact.get("summary"), dict) else {}
    availability = artifact.get("availability") if isinstance(artifact.get("availability"), dict) else {}

    if artifact.get("schemaVersion") != 1:
        problems.append("artifact schemaVersion must be exactly 1")
    if artifact.get("reportType") != REPORT_TYPE:
        problems.append("artifact reportType must be exactly %r" % REPORT_TYPE)
    computed["alignmentRemainsUnverified"] = artifact.get("alignmentStatus") == ALIGNMENT_STATUS
    if artifact.get("alignmentStatus") != ALIGNMENT_STATUS:
        problems.append("artifact alignmentStatus must stay %r" % ALIGNMENT_STATUS)

    # Recursive artifact key ban: severity / bottleneck / priority /
    # recommendation / optimization / causalClaim / actorAttribution never
    # appear anywhere (each group feeds exactly its own validation flag).
    artifact_keys = [key.lower() for key in _walk_keys(artifact)]
    actor_hits = sorted(set(key for key in artifact_keys if key in ACTOR_ATTRIBUTION_KEYS))
    causal_hits = sorted(set(key for key in artifact_keys if key in CAUSAL_CLAIM_KEYS))
    bottleneck_hits = sorted(set(key for key in artifact_keys if key in BOTTLENECK_CLAIM_KEYS))
    computed["noActorAttribution"] = not actor_hits
    computed["noCausalClaims"] = not causal_hits
    computed["noBottleneckClaims"] = not bottleneck_hits
    if actor_hits:
        problems.append("artifact must not carry actor attribution keys: %s" % ", ".join(actor_hits))
    if causal_hits:
        problems.append("artifact must not carry causal claim keys: %s" % ", ".join(causal_hits))
    if bottleneck_hits:
        problems.append(
            "artifact must not carry severity / bottleneck / priority / "
            "recommendation / optimization keys: %s" % ", ".join(bottleneck_hits)
        )

    # Source provenance: ready artifacts must carry the complete set.
    source = artifact.get("source") if isinstance(artifact.get("source"), dict) else {}
    provenance_ok = (
        source.get("sourceType") == SOURCE_TYPE
        and source.get("adapterId") == ADAPTER_ID
        and isinstance(source.get("adapterVersion"), int)
        and not isinstance(source.get("adapterVersion"), bool)
        and source.get("adapterVersion") >= 1
        and isinstance(source.get("sourceSha256"), str)
        and len(source.get("sourceSha256") or "") == 64
        and isinstance(source.get("byteSize"), int)
        and source.get("byteSize", 0) > 0
        and isinstance(source.get("parseConfigHash"), str)
        and len(source.get("parseConfigHash") or "") == 64
        and isinstance(source.get("sourcePath"), str)
        and bool(source.get("sourcePath"))
    )
    registry_sha_ok = (
        isinstance(artifact.get("timingRegistrySha256"), str)
        and len(artifact.get("timingRegistrySha256") or "") == 64
    )
    snapshot_id = artifact.get("timingSnapshotId")
    snapshot_ok = (
        isinstance(snapshot_id, str)
        and len(snapshot_id) == 64
        and all(char in "0123456789abcdef" for char in snapshot_id)
    )
    if status == "ready":
        if not provenance_ok:
            problems.append("ready artifact requires complete source provenance")
        if not registry_sha_ok:
            problems.append("ready artifact requires a 64-hex timingRegistrySha256")
        if not snapshot_ok:
            problems.append("ready artifact requires a valid 64-hex timingSnapshotId")
    if status == "invalid":
        if snapshot_id is not None:
            problems.append("invalid artifact must keep timingSnapshotId null")
        if frames is not None and frames:
            problems.append("invalid artifact must not carry frames")

    # Frame grouping + event structure + per-metric contract re-validation
    # (ready only). Frames are grouped: frameIds strictly increase across
    # frames; within a frame events carry their source-record ordinal.
    structure_ok = status == "ready"
    frame_ids = []
    if status == "ready":
        if not isinstance(frames, list) or not frames:
            problems.append("ready artifact requires at least one frame")
            structure_ok = False
        else:
            previous_record = None
            previous_frame_id = None
            for frame in frames:
                if not isinstance(frame, dict) or set(frame.keys()) != {
                    "frameId",
                    "frameIdType",
                    "events",
                }:
                    problems.append(
                        "each frame must carry exactly frameId / frameIdType / events"
                    )
                    structure_ok = False
                    break
                frame_id = frame.get("frameId")
                if not isinstance(frame_id, int) or isinstance(frame_id, bool) or frame_id < 0:
                    problems.append("frame frameId must be a non-negative integer")
                    structure_ok = False
                if frame.get("frameIdType") not in FRAME_ID_TYPES:
                    problems.append(
                        "frame frameIdType %r is not canonical" % (frame.get("frameIdType"),)
                    )
                    structure_ok = False
                if previous_frame_id is not None and frame_id <= previous_frame_id:
                    problems.append(
                        "frame frameIds must strictly increase across grouped frames"
                    )
                    structure_ok = False
                previous_frame_id = frame_id
                frame_ids.append(frame_id)
                events = frame.get("events")
                if not isinstance(events, list) or not events:
                    problems.append("frame %r must carry at least one event" % (frame_id,))
                    structure_ok = False
                    continue
                for event_ordinal, event in enumerate(events):
                    if not isinstance(event, dict) or set(event.keys()) != {
                        "sourceRecordIndex",
                        "eventOrdinal",
                        "eventContext",
                        "metrics",
                    }:
                        problems.append(
                            "each event must carry exactly sourceRecordIndex / "
                            "eventOrdinal / eventContext / metrics"
                        )
                        structure_ok = False
                        continue
                    if event.get("eventOrdinal") != event_ordinal:
                        problems.append(
                            "event eventOrdinal must equal its position within the frame"
                        )
                        structure_ok = False
                    record_index = event.get("sourceRecordIndex")
                    if not isinstance(record_index, int) or isinstance(record_index, bool):
                        problems.append("event sourceRecordIndex must be an integer")
                        structure_ok = False
                    elif previous_record is not None and record_index <= previous_record:
                        problems.append(
                            "event sourceRecordIndex must strictly increase in source order"
                        )
                        structure_ok = False
                    if isinstance(record_index, int):
                        previous_record = record_index
                    context = event.get("eventContext")
                    if not isinstance(context, dict):
                        problems.append("eventContext must be an object")
                        structure_ok = False
                    else:
                        unknown_context_keys = set(context.keys()) - {
                            "eventName",
                            "eventId",
                            "track",
                            "thread",
                            "depth",
                            "parentId",
                        }
                        if unknown_context_keys:
                            problems.append(
                                "eventContext may only carry eventName / eventId / "
                                "track / thread / depth / parentId (found %s)"
                                % ", ".join(sorted(unknown_context_keys))
                            )
                            structure_ok = False
                        if not isinstance(context.get("eventName"), str) or not context.get("eventName"):
                            problems.append("eventContext.eventName must be a non-empty string")
                            structure_ok = False
                        for key in ("eventId", "track", "thread", "parentId"):
                            if key in context and (
                                not isinstance(context[key], str) or not context[key]
                            ):
                                problems.append(
                                    "eventContext.%s must be a non-empty string when present" % key
                                )
                                structure_ok = False
                        if "depth" in context and (
                            not isinstance(context["depth"], int)
                            or isinstance(context["depth"], bool)
                            or context["depth"] < 0
                        ):
                            problems.append(
                                "eventContext.depth must be a non-negative integer when present"
                            )
                            structure_ok = False
                    metrics = event.get("metrics")
                    if not isinstance(metrics, list) or not metrics:
                        problems.append("event must carry at least one metric")
                        structure_ok = False
                        continue
                    for metric in metrics:
                        metric_ok, metric_problems = timing_evidence.validate_metric(metric, registry)
                        if not metric_ok:
                            problems.append(
                                "event metric re-validation failed: %s"
                                % "; ".join(metric_problems[:2])
                            )
                            structure_ok = False
    computed["artifactStructureValid"] = structure_ok

    # Summary / availability arithmetic + behavior flags, recomputed from the
    # artifact's own frames, events, and metrics (never from
    # artifact.validation).
    if status == "ready" and isinstance(frames, list) and structure_ok:
        all_metrics = [
            metric
            for frame in frames
            for event in frame.get("events", [])
            for metric in event.get("metrics", [])
        ]
        event_count = sum(len(frame.get("events", [])) for frame in frames)

        def family_count(name):
            return sum(1 for metric in all_metrics if metric.get("metricFamily") == name)

        cpu_wall_measured = sum(
            1
            for metric in all_metrics
            if metric.get("clockDomain") == "cpu_wall"
            and metric.get("measurementStatus") == "measured"
        )
        gpu_measured = sum(
            1
            for metric in all_metrics
            if metric.get("clockDomain") == "gpu_duration"
            and metric.get("measurementStatus") == "measured"
        )
        cpu_scope_measured = sum(
            1
            for metric in all_metrics
            if metric.get("metricFamily") == "cpu_scope"
            and metric.get("measurementStatus") == "measured"
        )
        cpu_scope_missing = sum(
            1
            for metric in all_metrics
            if metric.get("metricFamily") == "cpu_scope"
            and metric.get("measurementStatus") == "missing"
        )
        gpu_scope_measured = sum(
            1
            for metric in all_metrics
            if metric.get("metricFamily") == "gpu_scope"
            and metric.get("measurementStatus") == "measured"
        )
        gpu_scope_missing = sum(
            1
            for metric in all_metrics
            if metric.get("metricFamily") == "gpu_scope"
            and metric.get("measurementStatus") == "missing"
        )
        expected_summary = {
            "parsedRecordCount": event_count,
            "frameCount": len(frames),
            "eventCount": event_count,
            "metricCount": len(all_metrics),
            "measuredDurationCount": sum(
                1
                for metric in all_metrics
                if metric.get("measurementKind") == "duration"
                and metric.get("measurementStatus") == "measured"
            ),
            "missingDurationCount": sum(
                1
                for metric in all_metrics
                if metric.get("measurementKind") == "duration"
                and metric.get("measurementStatus") == "missing"
            ),
            "cpuScopeMetricCount": family_count("cpu_scope"),
            "gpuScopeMetricCount": family_count("gpu_scope"),
            "frameMetricCount": family_count("frame"),
            "gameThreadMetricCount": family_count("game_thread"),
            "renderThreadMetricCount": family_count("render_thread"),
            "rhiThreadMetricCount": family_count("rhi_thread"),
            "gpuMetricCount": family_count("gpu"),
            "gpuTimingAvailable": gpu_measured > 0,
        }
        computed["summaryArithmeticValid"] = summary == expected_summary
        if summary != expected_summary:
            problems.append(
                "summary arithmetic mismatch: recomputed %s, artifact carries %s"
                % (_canonical_dumps(expected_summary), _canonical_dumps(summary))
            )
        expected_cpu_coverage = {
            "measuredSamples": cpu_scope_measured,
            "missingSamples": cpu_scope_missing,
        }
        expected_gpu_coverage = {
            "measuredSamples": gpu_scope_measured,
            "missingSamples": gpu_scope_missing,
        }
        export_schema = artifact.get("exportSchema") if isinstance(artifact.get("exportSchema"), dict) else {}
        configured = export_schema.get("configuredMappings") if isinstance(export_schema.get("configuredMappings"), list) else []
        availability_ok = (
            availability.get("cpuTimingAvailable") is (cpu_wall_measured > 0)
            and availability.get("gpuTimingAvailable") is (gpu_measured > 0)
            and availability.get("cpuScopeCoverage") == expected_cpu_coverage
            and availability.get("gpuScopeCoverage") == expected_gpu_coverage
            and availability.get("configuredMappings") == configured
            and summary.get("gpuTimingAvailable") is (gpu_measured > 0)
        )
        computed["availabilityArithmeticValid"] = availability_ok
        if not availability_ok:
            problems.append(
                "availability arithmetic mismatch: cpuTimingAvailable / "
                "gpuTimingAvailable must equal the recomputed measured counts, "
                "cpuScopeCoverage / gpuScopeCoverage must equal the recomputed "
                "per-metric scope counts, and configuredMappings must match "
                "exportSchema.configuredMappings"
            )
        computed["noAggregationPerformed"] = all(
            metric.get("aggregation") == "sample" and metric.get("sampleCount") == 1
            for metric in all_metrics
        )
        computed["missingNotConvertedToZero"] = all(
            not (metric.get("measurementStatus") == "missing" and metric.get("rawValue") == 0.0)
            for metric in all_metrics
        )
        counts_match = summary.get("eventCount") == summary.get("parsedRecordCount")
        computed["noWarmupFiltering"] = counts_match
        computed["noOutlierFiltering"] = counts_match
        computed["noFrameSelection"] = counts_match
        present_mappings = [mapping for mapping in configured if mapping.get("present") is True]
        computed["metricOrderDeterministic"] = all(
            check_metric_order(event.get("metrics", []), present_mappings)
            for frame in frames
            for event in frame.get("events", [])
        )
        computed["eventOrderPreserved"] = check_event_order(frames)
        computed["frameOrderValid"] = (
            len(frame_ids) > 0
            and all(
                isinstance(frame_id, int) and not isinstance(frame_id, bool) and frame_id >= 0
                for frame_id in frame_ids
            )
            and all(frame_ids[index] < frame_ids[index + 1] for index in range(len(frame_ids) - 1))
        )
        if isinstance(config, dict) and isinstance(config.get("metricMappings"), list):
            config_keys = [
                mapping.get("metricKey")
                for mapping in config["metricMappings"]
                if isinstance(mapping, dict) and mapping.get("metricKey")
            ]
            artifact_keys = [mapping.get("metricKey") for mapping in configured]
            if config_keys != artifact_keys:
                problems.append(
                    "exportSchema.configuredMappings metricKey order must match the "
                    "adapter config metricMappings order"
                )

    # Ready / invalid consistency against the merged validation flags.
    validation = artifact.get("validation") if isinstance(artifact.get("validation"), dict) else {}
    merged = dict(validation)
    merged.update(computed)
    reason_ok, reason_problems = _validate_reason_codes(status, artifact.get("reasonCodes"))
    problems.extend(reason_problems)
    if status == "ready":
        false_flags = [name for name in VALIDATION_FLAG_NAMES if merged.get(name) is not True]
        if false_flags:
            problems.append(
                "ready artifact carries false validation flags: %s"
                % ", ".join(sorted(false_flags)[:5])
            )
        if not frames:
            problems.append("ready artifact requires non-empty frames")
        if not summary.get("metricCount"):
            problems.append("ready artifact requires metricCount > 0")
    return (not problems), problems, computed


# ---------------------------------------------------------------------------
# Metric construction (only aggregation=sample / sampleCount=1; one metric
# per event per present mapping column)
# ---------------------------------------------------------------------------


def _build_metric(mapping, frame_id, frame_id_type, event_ordinal, decimal_value):
    """Build one 15.1 metric for a cell. decimal_value None means missing."""
    common = {
        "metricId": "insights.%s.frame.%d.event.%d"
        % (mapping["metricKey"], frame_id, event_ordinal),
        "metricFamily": mapping["metricFamily"],
        "name": mapping["columnName"],
        "clockDomain": FAMILY_CLOCK_DOMAIN[mapping["metricFamily"]],
        "aggregation": "sample",
        "sampleCount": 1,
        "frameRange": {
            "frameIdType": frame_id_type,
            "frameStart": frame_id,
            "frameEnd": frame_id,
        },
        "sourceRef": ADAPTER_ID,
        "measurementKind": mapping["measurementKind"],
        "measurementLevel": (
            "measured_timing" if mapping["measurementKind"] == "duration" else "measured_context"
        ),
        "sourceMetricKey": mapping.get("sourceMetricKey") or mapping["columnName"],
        "durationSemantic": mapping["durationSemantic"],
    }
    kind = mapping["measurementKind"]
    unit = mapping["rawUnit"]
    if decimal_value is None:
        common.update(
            {
                "rawValue": None,
                "rawUnit": unit,
                "canonicalValueMs": None,
                "measurementStatus": "missing",
                "conversionStatus": "unsupported" if kind == "duration" else "not_required",
            }
        )
        if kind == "percentage":
            common["denominatorSemantic"] = mapping["denominatorSemantic"]
        return common

    common.update({"rawValue": float(decimal_value), "measurementStatus": "measured"})
    if kind == "duration":
        if unit == "milliseconds":
            canonical_ms = float(decimal_value)
            conversion = "exact"
        elif unit == "seconds":
            canonical_ms = float(decimal_value * Decimal("1000"))
            conversion = "exact"
        elif unit == "microseconds":
            canonical_ms = float(decimal_value * Decimal("0.001"))
            conversion = "exact"
        else:  # cycles: no conversion metadata in the export -> conservative null
            canonical_ms = None
            conversion = "missing_conversion_metadata"
        common["rawUnit"] = unit
        common["canonicalValueMs"] = canonical_ms
        common["conversionStatus"] = conversion
    else:
        common["rawUnit"] = unit
        common["canonicalValueMs"] = None
        common["conversionStatus"] = "not_required"
        if kind == "percentage":
            common["denominatorSemantic"] = mapping["denominatorSemantic"]
    return common


def _parse_finite_decimal(cell):
    """Strict numeric cell parsing: surrounding whitespace is stripped,
    then Decimal(str(cell)) must yield a finite value."""
    try:
        value = Decimal(cell.strip())
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite():
        return None
    return value


def _parse_frame_id(cell):
    """Frame identity cells must be non-negative integers."""
    value = _parse_finite_decimal(cell)
    if value is None or value != value.to_integral_value() or value < 0:
        return None
    return int(value)


# ---------------------------------------------------------------------------
# Artifact assembly
# ---------------------------------------------------------------------------


def _empty_summary():
    return {
        "parsedRecordCount": 0,
        "frameCount": 0,
        "eventCount": 0,
        "metricCount": 0,
        "measuredDurationCount": 0,
        "missingDurationCount": 0,
        "cpuScopeMetricCount": 0,
        "gpuScopeMetricCount": 0,
        "frameMetricCount": 0,
        "gameThreadMetricCount": 0,
        "renderThreadMetricCount": 0,
        "rhiThreadMetricCount": 0,
        "gpuMetricCount": 0,
        "gpuTimingAvailable": False,
    }


def _invalid_artifact(flags, reason_codes, source_path, config, registry_sha, parse_config_hash):
    """Fail closed: invalid artifacts carry no frames and no partial metrics."""
    adapter_version = None
    if isinstance(config, dict) and isinstance(config.get("adapterVersion"), int):
        adapter_version = config.get("adapterVersion")
    frame_identity = None
    if isinstance(config, dict) and isinstance(config.get("frameIdentity"), dict):
        frame_identity = config.get("frameIdentity")
    configured_mappings = []
    if isinstance(config, dict) and isinstance(config.get("metricMappings"), list):
        configured_mappings = [
            {
                "columnName": mapping.get("columnName"),
                "metricKey": mapping.get("metricKey"),
                "present": False,
                "required": mapping.get("required") is True,
            }
            for mapping in config.get("metricMappings")
            if isinstance(mapping, dict)
        ]
    return {
        "schemaVersion": 1,
        "reportType": REPORT_TYPE,
        "artifactStatus": "invalid",
        "timingSnapshotId": None,
        "timingRegistrySha256": registry_sha,
        "alignmentStatus": ALIGNMENT_STATUS,
        "source": {
            "sourceType": SOURCE_TYPE,
            "adapterId": ADAPTER_ID,
            "adapterVersion": adapter_version,
            "sourceSha256": None,
            "byteSize": 0,
            "parseConfigHash": parse_config_hash,
            "sourcePath": source_path,
        },
        "exportSchema": {
            "headerColumns": [],
            "configuredMappings": configured_mappings,
            "unusedColumns": [],
        },
        "frameIdentity": frame_identity,
        "availability": {
            "cpuTimingAvailable": False,
            "gpuTimingAvailable": False,
            "cpuScopeCoverage": {"measuredSamples": 0, "missingSamples": 0},
            "gpuScopeCoverage": {"measuredSamples": 0, "missingSamples": 0},
            "configuredMappings": [],
        },
        "frames": [],
        "summary": _empty_summary(),
        "validation": {name: flags.get(name, False) for name in VALIDATION_FLAG_NAMES},
        "reasonCodes": list(reason_codes),
    }


def run_adapter(source_path, config_path, registry_path, output_path=None):
    """Parse one Unreal Insights export artifact into per-frame / per-scope
    timing evidence.

    Returns the evidence artifact dict. When output_path is given the
    canonical JSON text is written there. Fail closed at every stage.
    """
    flags = {name: False for name in VALIDATION_FLAG_NAMES}
    ops = []
    reason_codes = []
    registry = None
    insights_source = None
    config = None
    parse_config_hash = None
    registry_sha = None

    def fail(code):
        return _invalid_artifact(flags, [code], source_path, config, registry_sha, parse_config_hash)

    # 1. Live registry re-validation (never trust the saved artifact).
    try:
        registry_text = _read_registry_text(registry_path)
    except OSError:
        return fail("REGISTRY_INVALID")
    registry_sha = _sha256_text(registry_text)
    try:
        registry = json.loads(registry_text)
    except ValueError:
        return fail("REGISTRY_INVALID")
    registry_flags, registry_problems = timing_evidence.validate_registry(registry)
    if not (all(registry_flags.values()) and not registry_problems):
        return fail("REGISTRY_INVALID")
    flags["registryValid"] = True
    ops.append("registry_validated")

    insights_source = resolve_insights_source(registry)
    if not isinstance(insights_source, dict) or insights_source.get("adapterId") != ADAPTER_ID:
        return fail("REGISTRY_INVALID")

    # 2. Adapter config: canonical hash + exact-schema validation. The
    #    key-group scans are computed here too so an invalid artifact still
    #    carries the honest per-flag results.
    try:
        config_text = _read_config_text(config_path)
    except OSError:
        return fail("ADAPTER_CONFIG_INVALID")
    try:
        config = json.loads(config_text)
    except ValueError:
        return fail("ADAPTER_CONFIG_INVALID")
    parse_config_hash = _sha256_text(_canonical_dumps(config))
    config_ok, config_problems = validate_adapter_config(config, registry, insights_source)
    flags["adapterConfigValid"] = config_ok
    flags["sourceCapabilitiesRespected"] = _config_capabilities_ok(config, insights_source)
    flags["adapterIdentityMatchesRegistry"] = _adapter_identity_matches(config, insights_source)
    if not config_ok:
        flags["noExecutableExpressions"] = not _config_has_expression_keys(config)
        flags["noActorAttribution"] = not _config_has_actor_keys(config)
        flags["noCausalClaims"] = not _config_has_causal_keys(config)
        flags["noBottleneckClaims"] = not _config_has_bottleneck_keys(config)
        return fail("ADAPTER_CONFIG_INVALID")
    ops.append("config_validated")

    adapter_version = config["adapterVersion"]

    # 3. Raw .utrace refusal: only an existing export artifact may be parsed;
    #    the .utrace session file itself is out of contract and is refused
    #    before any read (path-extension contract, no magic-byte sniffing).
    if _is_utrace_path(source_path):
        flags["noRawUtraceReads"] = True
        return fail("RAW_UTRACE_NOT_SUPPORTED")

    # 4. Source bytes: raw hash, declared-encoding decode (fail closed).
    try:
        source_bytes = _read_source_bytes(source_path)
    except OSError:
        return fail("SOURCE_MISSING")
    source_sha256 = _sha256_bytes(source_bytes)
    byte_size = len(source_bytes)
    try:
        source_text = source_bytes.decode(config["encoding"])
    except UnicodeDecodeError:
        return fail("SOURCE_ENCODING_INVALID")
    flags["sourceReadable"] = True
    ops.append("source_read")

    # 5. Export structure: header is the first non-empty record; row widths
    #    must match exactly; truly empty records are skipped deterministically.
    # Parser boundary: protects only stdlib csv construction / iteration.
    # Any parser-specific failure fails closed; unrelated exceptions are real
    # bugs and must propagate.
    try:
        rows = list(csv.reader(io.StringIO(source_text), delimiter=config["delimiter"]))
    except (csv.Error, ValueError, TypeError):
        return fail("EXPORT_PARSE_INVALID")
    header_index = None
    header = None
    for index, row in enumerate(rows):
        if any(cell.strip() for cell in row):
            header_index = index
            header = [cell.strip() for cell in row]
            break
    if header is None:
        return fail("HEADER_INVALID")
    if any(not cell for cell in header):
        return fail("HEADER_INVALID")
    if len(set(header)) != len(header):
        return fail("DUPLICATE_COLUMN")

    data_records = []
    for index in range(header_index + 1, len(rows)):
        row = rows[index]
        if not any(cell.strip() for cell in row):
            continue  # truly empty record: deterministic skip
        if [cell.strip() for cell in row] == header:
            return fail("HEADER_INVALID")  # repeated header mid-file
        if len(row) != len(header):
            return fail("EXPORT_PARSE_INVALID")
        data_records.append((index, row))
    flags["exportStructureValid"] = True
    flags["headerValid"] = True
    ops.append("export_parsed")

    header_map = {name: position for position, name in enumerate(header)}

    # 6. Configured columns vs header (required missing fails; optional
    #    missing is recorded as unavailable and never fabricates metrics).
    for mapping in config["metricMappings"]:
        if mapping["columnName"] not in header_map and mapping["required"] is True:
            return fail("REQUIRED_COLUMN_MISSING")
    frame_identity = config["frameIdentity"]
    if frame_identity["mode"] == "column" and frame_identity["columnName"] not in header_map:
        return fail("REQUIRED_COLUMN_MISSING")
    event_name_column = config["eventIdentity"]["eventNameColumn"]
    if event_name_column not in header_map:
        return fail("REQUIRED_COLUMN_MISSING")
    flags["configuredMappingsValid"] = True

    # 7. Frame identity: column mode parses explicit frame ids (insights
    #    frame index); relative mode is an explicit capture-relative row
    #    order declaration. Repeated frame ids are legal and group into one
    #    frame; the sequence must be non-decreasing.
    frame_id_type = frame_identity["frameIdType"]
    record_frame_ids = []
    if frame_identity["mode"] == "column":
        frame_column = header_map[frame_identity["columnName"]]
        for _, row in data_records:
            frame_id = _parse_frame_id(row[frame_column])
            if frame_id is None:
                return fail("FRAME_ID_INVALID")
            record_frame_ids.append(frame_id)
    else:
        record_frame_ids = list(range(len(data_records)))
    flags["frameIdentityValid"] = True
    if any(
        record_frame_ids[index] > record_frame_ids[index + 1]
        for index in range(len(record_frame_ids) - 1)
    ):
        return fail("FRAME_ORDER_INVALID")
    flags["frameOrderValid"] = True

    # 8. Events: frames group consecutive records with the same frame id;
    #    every record becomes exactly one event with a source-record-order
    #    ordinal within its frame. Event context is provenance only; metrics
    #    are per-event samples. Empty -> missing (never zero); malformed /
    #    non-finite / negative duration -> whole artifact invalid.
    frames = []
    all_metrics = []
    current_frame = None
    for record_position, (source_record_index, row) in enumerate(data_records):
        frame_id = record_frame_ids[record_position]
        if current_frame is None or current_frame["frameId"] != frame_id:
            current_frame = {"frameId": frame_id, "frameIdType": frame_id_type, "events": []}
            frames.append(current_frame)
        event_ordinal = len(current_frame["events"])

        event_context = {"eventName": row[header_map[event_name_column]].strip()}
        if not event_context["eventName"]:
            return fail("EXPORT_PARSE_INVALID")
        for key in EVENT_CONTEXT_OPTIONAL_COLUMNS:
            column_name = config["eventIdentity"].get(key)
            if not column_name or column_name not in header_map:
                continue
            cell = row[header_map[column_name]].strip()
            if not cell:
                continue
            if key == "depthColumn":
                depth = _parse_frame_id(cell)
                if depth is None:
                    return fail("NUMERIC_VALUE_INVALID")
                event_context[CONTEXT_KEY_NAMES[key]] = depth
            else:
                event_context[CONTEXT_KEY_NAMES[key]] = cell

        event_metrics = []
        for mapping in config["metricMappings"]:
            if mapping["columnName"] not in header_map:
                continue
            cell = row[header_map[mapping["columnName"]]]
            stripped = cell.strip()
            if not stripped:
                metric = _build_metric(mapping, frame_id, frame_id_type, event_ordinal, None)
                ops.append("missing_recorded")
            else:
                decimal_value = _parse_finite_decimal(stripped)
                if decimal_value is None:
                    return fail("NUMERIC_VALUE_INVALID")
                kind = mapping["measurementKind"]
                if kind == "duration" and decimal_value < 0:
                    return fail("NUMERIC_VALUE_INVALID")
                if kind == "percentage" and decimal_value < 0:
                    return fail("NUMERIC_VALUE_INVALID")
                metric = _build_metric(mapping, frame_id, frame_id_type, event_ordinal, decimal_value)
                if decimal_value == 0:
                    ops.append("zero_measured")
            ok, metric_problems = timing_evidence.validate_metric(metric, registry)
            if not ok:
                return fail("TIMING_METRIC_INVALID")
            ops.append("metric_validated")
            event_metrics.append(metric)
            all_metrics.append(metric)
        current_frame["events"].append(
            {
                "sourceRecordIndex": source_record_index,
                "eventOrdinal": event_ordinal,
                "eventContext": event_context,
                "metrics": event_metrics,
            }
        )
    flags["numericValuesValid"] = True
    flags["metricContractsValid"] = True

    # 8.5 Zero-sample guard: a header-only export, or a parse that yields no
    #     metric at all (e.g. only optional mappings, none present), is not
    #     usable timing evidence.
    if not frames or not all_metrics:
        return fail("NO_TIMING_SAMPLES")

    # 9. Stability: source / config / registry re-read and re-hash after the
    #    parse; any change invalidates the whole artifact.
    try:
        source_after = _read_source_bytes(source_path)
        flags["sourceHashStable"] = _sha256_bytes(source_after) == source_sha256
    except OSError:
        flags["sourceHashStable"] = False
    try:
        config_after = json.loads(_read_config_text(config_path))
        flags["configHashStable"] = _sha256_text(_canonical_dumps(config_after)) == parse_config_hash
    except (OSError, ValueError):
        flags["configHashStable"] = False
    try:
        registry_after = _read_registry_text(registry_path)
        flags["registryHashStable"] = _sha256_text(registry_after) == registry_sha
    except OSError:
        flags["registryHashStable"] = False
    if not flags["sourceHashStable"]:
        return fail("SOURCE_CHANGED_DURING_PARSE")
    if not flags["configHashStable"]:
        return fail("CONFIG_CHANGED_DURING_PARSE")
    if not flags["registryHashStable"]:
        return fail("REGISTRY_CHANGED_DURING_PARSE")

    # 10. Availability: capability stays "conditional"; availability is what
    #     this particular export actually delivered. GPU timing is never
    #     estimated from CPU data or event names.
    gpu_mappings = [
        mapping for mapping in config["metricMappings"] if mapping["metricFamily"] in ("gpu", "gpu_scope")
    ]
    gpu_present = [mapping for mapping in gpu_mappings if mapping["columnName"] in header_map]
    cpu_scope_measured = sum(
        1
        for metric in all_metrics
        if metric["metricFamily"] == "cpu_scope" and metric["measurementStatus"] == "measured"
    )
    cpu_scope_missing = sum(
        1
        for metric in all_metrics
        if metric["metricFamily"] == "cpu_scope" and metric["measurementStatus"] == "missing"
    )
    gpu_scope_measured = sum(
        1
        for metric in all_metrics
        if metric["metricFamily"] == "gpu_scope" and metric["measurementStatus"] == "measured"
    )
    gpu_scope_missing = sum(
        1
        for metric in all_metrics
        if metric["metricFamily"] == "gpu_scope" and metric["measurementStatus"] == "missing"
    )
    cpu_wall_measured = sum(
        1
        for metric in all_metrics
        if metric["clockDomain"] == "cpu_wall" and metric["measurementStatus"] == "measured"
    )
    gpu_measured = sum(
        1
        for metric in all_metrics
        if metric["clockDomain"] == "gpu_duration" and metric["measurementStatus"] == "measured"
    )
    cpu_timing_available = cpu_wall_measured > 0
    gpu_timing_available = gpu_measured > 0
    if gpu_mappings and not gpu_present:
        reason_codes.append("GPU_TIMING_UNAVAILABLE")

    # 11. Summary: structural counts only - no averages, no percentiles, no
    #     slow-scope counts, no bottleneck terms. Family counts are
    #     all-status structural counts (measured + missing).
    configured_mappings = [
        {
            "columnName": mapping["columnName"],
            "metricKey": mapping["metricKey"],
            "present": mapping["columnName"] in header_map,
            "required": mapping["required"] is True,
        }
        for mapping in config["metricMappings"]
    ]
    mapped_names = {mapping["columnName"] for mapping in config["metricMappings"]}
    frame_identity_name = (
        {frame_identity["columnName"]} if frame_identity["mode"] == "column" else set()
    )
    event_context_names = {
        column_name
        for column_name in config["eventIdentity"].values()
        if isinstance(column_name, str) and column_name
    }
    unused_columns = [
        name
        for name in header
        if name not in mapped_names and name not in frame_identity_name and name not in event_context_names
    ]

    def family_count(name):
        return sum(1 for metric in all_metrics if metric["metricFamily"] == name)

    summary = {
        "parsedRecordCount": len(data_records),
        "frameCount": len(frames),
        "eventCount": sum(len(frame["events"]) for frame in frames),
        "metricCount": len(all_metrics),
        "measuredDurationCount": sum(
            1
            for metric in all_metrics
            if metric["measurementKind"] == "duration" and metric["measurementStatus"] == "measured"
        ),
        "missingDurationCount": sum(
            1
            for metric in all_metrics
            if metric["measurementKind"] == "duration" and metric["measurementStatus"] == "missing"
        ),
        "cpuScopeMetricCount": family_count("cpu_scope"),
        "gpuScopeMetricCount": family_count("gpu_scope"),
        "frameMetricCount": family_count("frame"),
        "gameThreadMetricCount": family_count("game_thread"),
        "renderThreadMetricCount": family_count("render_thread"),
        "rhiThreadMetricCount": family_count("rhi_thread"),
        "gpuMetricCount": family_count("gpu"),
        "gpuTimingAvailable": gpu_timing_available,
    }

    # 12. Snapshot + provenance + computed validation flags.
    snapshot_id = _compute_snapshot_id(source_sha256, adapter_version, parse_config_hash)
    recomputed = timing_evidence.timing_snapshot_id(
        source_sha256, SOURCE_TYPE, ADAPTER_ID, adapter_version, parse_config_hash
    )
    flags["snapshotIdValid"] = (
        isinstance(snapshot_id, str)
        and len(snapshot_id) == 64
        and all(char in "0123456789abcdef" for char in snapshot_id)
        and snapshot_id == recomputed
    )
    flags["sourceProvenanceComplete"] = (
        isinstance(source_sha256, str)
        and len(source_sha256) == 64
        and isinstance(byte_size, int)
        and byte_size > 0
        and isinstance(parse_config_hash, str)
        and len(parse_config_hash) == 64
        and isinstance(registry_sha, str)
        and len(registry_sha) == 64
    )
    behavior = compute_behavior_flags(ops, all_metrics, len(data_records), summary["eventCount"], ALIGNMENT_STATUS)
    for name, value in behavior.items():
        flags[name] = value
    flags["noExecutableExpressions"] = (
        "executable_expression_evaluated" not in ops and not _config_has_expression_keys(config)
    )
    flags["noActorAttribution"] = "actor_attribution_recorded" not in ops and not _config_has_actor_keys(config)
    flags["noCausalClaims"] = "causal_claim_recorded" not in ops and not _config_has_causal_keys(config)
    flags["noBottleneckClaims"] = "bottleneck_claim_recorded" not in ops and not _config_has_bottleneck_keys(config)
    flags["noRawUtraceReads"] = (
        "raw_utrace_read_performed" not in ops and not _is_utrace_path(source_path)
    )
    for name, op in (
        ("noCaptureActions", "capture_action_performed"),
        ("noLlmCalls", "llm_call_performed"),
        ("noMcpCalls", "mcp_call_performed"),
        ("noSceneReads", "scene_read_performed"),
    ):
        flags[name] = op not in ops
    present_mappings = [
        mapping for mapping in config["metricMappings"] if mapping["columnName"] in header_map
    ]
    flags["metricOrderDeterministic"] = all(
        check_metric_order(event["metrics"], present_mappings)
        for frame in frames
        for event in frame["events"]
    )
    flags["eventOrderPreserved"] = check_event_order(frames)

    reason_codes.insert(0, "INSIGHTS_TIMING_EVIDENCE_READY")

    artifact = {
        "schemaVersion": 1,
        "reportType": REPORT_TYPE,
        "artifactStatus": "ready",
        "timingSnapshotId": snapshot_id,
        "timingRegistrySha256": registry_sha,
        "alignmentStatus": ALIGNMENT_STATUS,
        "source": {
            "sourceType": SOURCE_TYPE,
            "adapterId": ADAPTER_ID,
            "adapterVersion": adapter_version,
            "sourceSha256": source_sha256,
            "byteSize": byte_size,
            "parseConfigHash": parse_config_hash,
            "sourcePath": source_path,
        },
        "exportSchema": {
            "headerColumns": header,
            "configuredMappings": configured_mappings,
            "unusedColumns": unused_columns,
        },
        "frameIdentity": frame_identity,
        "availability": {
            "cpuTimingAvailable": cpu_timing_available,
            "gpuTimingAvailable": gpu_timing_available,
            "cpuScopeCoverage": {
                "measuredSamples": cpu_scope_measured,
                "missingSamples": cpu_scope_missing,
            },
            "gpuScopeCoverage": {
                "measuredSamples": gpu_scope_measured,
                "missingSamples": gpu_scope_missing,
            },
            "configuredMappings": configured_mappings,
        },
        "frames": frames,
        "summary": summary,
        "validation": {name: flags[name] for name in VALIDATION_FLAG_NAMES},
        "reasonCodes": reason_codes,
    }
    # 13. Final self-validation before publishing: recompute key flags from
    #     the artifact itself. A "ready" artifact with any false validation
    #     flag is never published (fail closed, frames dropped, snapshot null).
    structure_ok, _structure_problems, recomputed_flags = validate_insights_timing_artifact(
        artifact, registry, config
    )
    for name, value in recomputed_flags.items():
        flags[name] = value
    artifact["validation"] = {name: flags[name] for name in VALIDATION_FLAG_NAMES}

    # 14. Reason-code contract + final ready gate.
    reason_ok, _reason_problems = _validate_reason_codes("ready", reason_codes)
    if not structure_ok or not reason_ok or not _ready_gate_passes(flags, frames, all_metrics):
        return _invalid_artifact(
            flags, ["ARTIFACT_VALIDATION_FAILED"], source_path, config, registry_sha, parse_config_hash
        )

    if output_path:
        _write_text(output_path, _canonical_dumps(artifact) + "\n")
    return artifact


# ---------------------------------------------------------------------------
# Self-scan hygiene: this module stays a deterministic parser adapter
# ---------------------------------------------------------------------------


def _import_scan():
    """The adapter must never reach for analysis / capture / network tools
    or any Unreal Insights internals (.utrace, TraceServices)."""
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
        "pandas",
        "numpy",
        "statistics",
        "insights",
        "utrace",
        "traceservices",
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
    base = _DIR
    saved = os.path.abspath(os.path.join(base, "..", "..", "Saved", "TAAgent"))
    return {
        "config": os.path.join(base, "unreal_insights_export_adapter_config.json"),
        "registry": os.path.join(base, "timing_source_registry.json"),
        "output": os.path.join(saved, "unreal_insights_timing_evidence.json"),
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    paths = default_paths()
    parser = argparse.ArgumentParser(description="TAAgent 15.3 Unreal Insights export adapter")
    parser.add_argument("--source", default=None)
    parser.add_argument("--config", default=paths["config"])
    parser.add_argument("--registry", default=paths["registry"])
    parser.add_argument("--output", default=paths["output"])
    args = parser.parse_args(argv)
    if not args.source:
        print("error: --source is required (path to the Unreal Insights export artifact)")
        return 2
    artifact = run_adapter(args.source, args.config, args.registry, args.output)
    print("unreal insights export timing evidence -> %s" % args.output)
    summary = artifact["summary"]
    print(
        "artifactStatus: %s, frames: %d, events: %d, metrics: %d, reasonCodes: %s"
        % (
            artifact["artifactStatus"],
            summary["frameCount"],
            summary["eventCount"],
            summary["metricCount"],
            ",".join(artifact["reasonCodes"]),
        )
    )
    return 0 if artifact["artifactStatus"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
