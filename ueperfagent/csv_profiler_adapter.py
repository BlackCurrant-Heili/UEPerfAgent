"""Stage 15.2 - CSV Profiler Adapter (deterministic, fail-closed).

Existing UE CSV Profiler Artifact + explicit Adapter Config
-> deterministic CSV parsing -> per-frame timing evidence artifact.

15.2 answers only: "what does this CSV file explicitly record?"
It does not pick representative frames, does not find slow passes, does not
produce bottleneck claims, and does not attribute timing to actors.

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
  - only aggregation=sample / sampleCount=1 metrics are produced
  - no aggregation, no warm-up removal, no outlier removal, no frame
    selection, no GPU estimation, alignmentStatus stays "unverified"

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

REPORT_TYPE = "csv_profiler_timing_evidence"
CONFIG_TYPE = "ue_csv_profiler_adapter_config"
SOURCE_TYPE = "csv_profiler"
ADAPTER_ID = "ue_csv_profiler_v1"
ALIGNMENT_STATUS = "unverified"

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
    "encoding",
    "delimiter",
    "frameIdentity",
    "columns",
)

COLUMN_REQUIRED_KEYS = (
    "columnName",
    "metricKey",
    "metricFamily",
    "measurementKind",
    "rawUnit",
    "durationSemantic",
    "required",
)

COLUMN_OPTIONAL_KEYS = ("sourceMetricKey", "denominatorSemantic")

FRAME_IDENTITY_COLUMN_KEYS = ("mode", "columnName", "frameIdType")
FRAME_IDENTITY_RELATIVE_KEYS = ("mode", "frameIdType")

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
    "CSV_TIMING_EVIDENCE_READY",
    "REGISTRY_INVALID",
    "ADAPTER_CONFIG_INVALID",
    "SOURCE_MISSING",
    "SOURCE_CHANGED_DURING_PARSE",
    "CONFIG_CHANGED_DURING_PARSE",
    "REGISTRY_CHANGED_DURING_PARSE",
    "SOURCE_ENCODING_INVALID",
    "CSV_PARSE_INVALID",
    "HEADER_INVALID",
    "REQUIRED_COLUMN_MISSING",
    "DUPLICATE_COLUMN",
    "FRAME_ID_INVALID",
    "FRAME_ID_DUPLICATE",
    "FRAME_ORDER_INVALID",
    "NUMERIC_VALUE_INVALID",
    "TIMING_METRIC_INVALID",
    "GPU_TIMING_COLUMN_UNAVAILABLE",
    "NO_TIMING_SAMPLES",
    "ARTIFACT_VALIDATION_FAILED",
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
    "csvStructureValid",
    "headerValid",
    "configuredColumnsValid",
    "frameIdentityValid",
    "frameIdsUnique",
    "frameOrderValid",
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
    "metricOrderDeterministic",
    "frameOrderPreserved",
    "noSceneSpecificFacts",
    "noExecutableExpressions",
    "noCaptureActions",
    "noInsightsReads",
    "noLlmCalls",
    "noMcpCalls",
    "noSceneReads",
    "summaryArithmeticValid",
    "availabilityArithmeticValid",
    "artifactStructureValid",
)

# Audit operation names. The adapter records what it actually did; the
# behavioral validation flags are computed from this log (plus structural
# output checks), so they flip under corruption instead of being constants.
AUDIT_OP_NAMES = (
    "registry_validated",
    "config_validated",
    "source_read",
    "csv_parsed",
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
    "scene_fact_recorded",
    "executable_expression_evaluated",
    "capture_action_performed",
    "insights_read_performed",
    "llm_call_performed",
    "mcp_call_performed",
    "scene_read_performed",
)

# Config keys that must never exist (exact, case-insensitive). Expression /
# command keys come from the 15.1 contract; the rest are budget / slowness
# definitions, which an adapter config may not carry.
CONFIG_FORBIDDEN_KEYS = timing_evidence.FORBIDDEN_EXPRESSION_KEYS + (
    "budget",
    "budgetms",
    "slowthreshold",
    "targetfps",
    "criticalframems",
    "bottleneck",
    "threshold",
)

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


def _config_has_forbidden_keys(config):
    lowered = [key.lower() for key in _walk_keys(config)]
    return any(key in CONFIG_FORBIDDEN_KEYS for key in lowered)


def _config_has_scene_tokens(config):
    lowered = [text.lower() for text in _walk_strings(config) + _walk_keys(config)]
    return any(token in text for token in _SCENE_TOKENS for text in lowered)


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


def resolve_csv_source(registry):
    """Resolve the csv_profiler source definition in the registry."""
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


def _adapter_identity_matches(config, csv_source):
    if not isinstance(config, dict) or not isinstance(csv_source, dict):
        return False
    return (
        config.get("sourceType") == SOURCE_TYPE
        and config.get("adapterId") == ADAPTER_ID
        and config.get("adapterId") == csv_source.get("adapterId")
        and config.get("adapterVersion") == csv_source.get("adapterVersion")
    )


def _config_capabilities_ok(config, csv_source):
    """Every configured column must bind to the source's declared capabilities."""
    if not isinstance(config, dict) or not isinstance(csv_source, dict):
        return False
    supported_families = csv_source.get("supportedMetricFamilies")
    supported_units = csv_source.get("supportedUnits")
    if not isinstance(supported_families, list) or not isinstance(supported_units, list):
        return False
    for column in config.get("columns", []):
        if not isinstance(column, dict):
            return False
        if column.get("metricFamily") not in supported_families:
            return False
        if column.get("rawUnit") not in supported_units:
            return False
        if column.get("metricFamily") in ("gpu", "gpu_scope") and csv_source.get(
            "supportsGpuTiming"
        ) not in (True, "conditional"):
            return False
        if column.get("metricFamily") == "gpu_scope" and csv_source.get("supportsGpuScopes") is not True:
            return False
        if column.get("metricFamily") == "cpu_scope" and csv_source.get("supportsCpuScopes") is not True:
            return False
    return True


def validate_adapter_config(config, registry, csv_source):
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
    elif isinstance(csv_source, dict) and adapter_version != csv_source.get("adapterVersion"):
        problems.append(
            "adapter config adapterVersion %r must exactly match the registry "
            "source definition (%r)" % (adapter_version, csv_source.get("adapterVersion"))
        )
    if isinstance(csv_source, dict) and csv_source.get("enabled") is not True:
        problems.append("registry csv_profiler source must be enabled=true to parse")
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
            if frame_identity.get("frameIdType") != "csv_frame_index":
                problems.append("frameIdentity mode column requires frameIdType csv_frame_index")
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

    columns = config.get("columns")
    if not isinstance(columns, list) or not columns:
        problems.append("adapter config columns must be a non-empty list")
    else:
        seen_names, seen_keys = set(), set()
        for index, column in enumerate(columns):
            ctx = "columns[%d]" % index
            if not isinstance(column, dict):
                problems.append("%s is not an object" % ctx)
                continue
            allowed = set(COLUMN_REQUIRED_KEYS) | set(COLUMN_OPTIONAL_KEYS)
            if not set(column.keys()).issubset(allowed) or not set(COLUMN_REQUIRED_KEYS).issubset(set(column.keys())):
                problems.append(
                    "%s keys must be exactly the declared column schema "
                    "(missing: %s, extra: %s)" % (ctx, sorted(set(COLUMN_REQUIRED_KEYS) - set(column.keys())), sorted(set(column.keys()) - allowed))
                )
            column_name = column.get("columnName")
            if not isinstance(column_name, str) or not column_name:
                problems.append("%s columnName must be a non-empty string" % ctx)
            else:
                if column_name in seen_names:
                    problems.append("%s duplicates columnName %r (one source column may not map to two metricKeys)" % (ctx, column_name))
                seen_names.add(column_name)
            metric_key = column.get("metricKey")
            if not isinstance(metric_key, str) or not metric_key:
                problems.append("%s metricKey must be a non-empty string" % ctx)
            else:
                if metric_key in seen_keys:
                    problems.append("%s duplicates metricKey %r" % (ctx, metric_key))
                seen_keys.add(metric_key)
            if column.get("metricFamily") not in METRIC_FAMILIES:
                problems.append("%s metricFamily must be a canonical 15.1 family" % ctx)
            if column.get("measurementKind") not in MEASUREMENT_KINDS:
                problems.append("%s measurementKind must be a canonical 15.1 kind" % ctx)
            if column.get("rawUnit") not in UNITS:
                problems.append("%s rawUnit must be a canonical 15.1 unit" % ctx)
            if column.get("durationSemantic") not in DURATION_SEMANTICS:
                problems.append("%s durationSemantic must be a canonical 15.1 semantic" % ctx)
            if not isinstance(column.get("required"), bool):
                problems.append("%s required must be exactly a boolean" % ctx)
            if "sourceMetricKey" in column and (
                not isinstance(column.get("sourceMetricKey"), str) or not column.get("sourceMetricKey")
            ):
                problems.append("%s sourceMetricKey must be a non-empty string when present" % ctx)
            kind = column.get("measurementKind")
            unit = column.get("rawUnit")
            semantic = column.get("durationSemantic")
            family = column.get("metricFamily")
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
                denominator = column.get("denominatorSemantic")
                if not isinstance(denominator, str) or not denominator:
                    problems.append("%s percentage kind requires denominatorSemantic" % ctx)
            elif "denominatorSemantic" in column:
                problems.append("%s denominatorSemantic is only legal for percentage kind" % ctx)
            if family == "counter" and kind not in ("counter", "percentage"):
                problems.append("%s counter family requires counter or percentage kind" % ctx)
            if kind in ("counter", "percentage") and family != "counter":
                problems.append("%s %s kind requires metricFamily counter" % (ctx, kind))
        if isinstance(frame_identity, dict) and frame_identity.get("mode") == "column":
            if frame_identity.get("columnName") in seen_names:
                problems.append(
                    "frameIdentity column %r must not also be mapped as a metric column"
                    % (frame_identity.get("columnName"),)
                )

    if not _config_capabilities_ok(config, csv_source):
        problems.append(
            "every configured column metricFamily / rawUnit must be supported by "
            "the registry csv_profiler source definition (capability binding)"
        )
    if _config_has_forbidden_keys(config):
        problems.append(
            "adapter config must not carry executable expression / command fields "
            "or budget / slowness definitions"
        )
    if _config_has_scene_tokens(config):
        problems.append("adapter config must not mention scene identity, actors, or the current capture")

    return (not problems), problems


# ---------------------------------------------------------------------------
# Behavioral validation flags (computed from the audit log + structure)
# ---------------------------------------------------------------------------


def compute_behavior_flags(ops, metrics, record_count, frame_count, alignment_status):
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
        "noWarmupFiltering": "warmup_filtering_performed" not in ops and frame_count == record_count,
        "noOutlierFiltering": "outlier_filtering_performed" not in ops and frame_count == record_count,
        "noFrameSelection": "frame_selection_performed" not in ops and frame_count == record_count,
        "alignmentRemainsUnverified": "alignment_upgraded" not in ops and alignment_status == "unverified",
    }


def check_metric_order(frame_metrics, config_columns):
    """Metrics inside one frame must follow the adapter config column order."""
    if not isinstance(frame_metrics, list) or not isinstance(config_columns, list):
        return False
    expected = [
        "csv.%s.frame." % column.get("metricKey")
        for column in config_columns
        if isinstance(column, dict) and column.get("metricKey")
    ]
    actual = [metric.get("metricId", "") for metric in frame_metrics if isinstance(metric, dict)]
    if len(actual) != len(expected):
        return False
    return all(metric_id.startswith(prefix) for metric_id, prefix in zip(actual, expected))


def check_frame_order(frames, record_frame_ids):
    """Frames must appear in source record order (no sorting, no selection)."""
    if not isinstance(frames, list) or not isinstance(record_frame_ids, list):
        return False
    actual = [frame.get("frameId") for frame in frames if isinstance(frame, dict)]
    return actual == record_frame_ids


# ---------------------------------------------------------------------------
# Final ready gate (15.2.1): an artifact is only "ready" when every
# validation flag is True AND it carries at least one frame and one metric.
# ---------------------------------------------------------------------------


def _validate_reason_codes(artifact_status, reason_codes):
    """Hard bidirectional invariant between artifactStatus and reasonCodes.

    - every code must be a declared machine code
    - ready artifacts must carry CSV_TIMING_EVIDENCE_READY first
    - invalid artifacts must never carry CSV_TIMING_EVIDENCE_READY
    """
    problems = []
    if not isinstance(reason_codes, list) or not reason_codes:
        return False, ["reasonCodes must be a non-empty list"]
    for code in reason_codes:
        if code not in REASON_CODES:
            problems.append("reasonCodes carries undeclared machine code %r" % (code,))
    if artifact_status == "ready":
        if reason_codes[0] != "CSV_TIMING_EVIDENCE_READY":
            problems.append(
                "ready artifact must carry CSV_TIMING_EVIDENCE_READY as reasonCodes[0]"
            )
    elif artifact_status == "invalid":
        if "CSV_TIMING_EVIDENCE_READY" in reason_codes:
            problems.append("invalid artifact must not carry CSV_TIMING_EVIDENCE_READY")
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


def validate_csv_timing_artifact(artifact, registry, config=None):
    """Recompute publishability facts from a (possibly on-disk) artifact.

    Structure + the frozen 15.1 registry contract only: the raw CSV is never
    re-read here (raw lineage belongs to sourceSha256 and the source
    stability check). Returns (ok, problems, computed_flags) where
    computed_flags holds the key validation flags recomputed independently
    of artifact.validation, so a tampered on-disk artifact is caught.
    """
    problems = []
    computed = {}
    if not isinstance(artifact, dict):
        return False, ["csv timing artifact invalid: not an object"], {}
    if not isinstance(registry, dict):
        return False, ["csv timing artifact invalid: registry missing"], {}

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

    # Frame structure + per-metric contract re-validation (ready only).
    structure_ok = status == "ready"
    if status == "ready":
        if not isinstance(frames, list) or not frames:
            problems.append("ready artifact requires at least one frame")
            structure_ok = False
        else:
            previous_record = None
            previous_frame_id = None
            seen_ids = set()
            for frame in frames:
                if not isinstance(frame, dict) or set(frame.keys()) != {
                    "frameId",
                    "frameIdType",
                    "sourceRecordIndex",
                    "metrics",
                }:
                    problems.append(
                        "each frame must carry exactly frameId / frameIdType / "
                        "sourceRecordIndex / metrics"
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
                record_index = frame.get("sourceRecordIndex")
                if not isinstance(record_index, int) or isinstance(record_index, bool):
                    problems.append("frame sourceRecordIndex must be an integer")
                    structure_ok = False
                elif previous_record is not None and record_index <= previous_record:
                    problems.append("frame sourceRecordIndex must strictly increase in source order")
                    structure_ok = False
                if frame_id in seen_ids or (previous_frame_id is not None and frame_id <= previous_frame_id):
                    problems.append("frame frameIds must be unique and strictly increasing")
                    structure_ok = False
                seen_ids.add(frame_id)
                previous_record = record_index
                previous_frame_id = frame_id
                metrics = frame.get("metrics")
                if not isinstance(metrics, list) or not metrics:
                    problems.append("frame %r must carry at least one metric" % (frame_id,))
                    structure_ok = False
                    continue
                for metric in metrics:
                    metric_ok, metric_problems = timing_evidence.validate_metric(metric, registry)
                    if not metric_ok:
                        problems.append(
                            "frame %r metric re-validation failed: %s"
                            % (frame_id, "; ".join(metric_problems[:2]))
                        )
                        structure_ok = False
    computed["artifactStructureValid"] = structure_ok

    # Summary / availability arithmetic + behavior flags, recomputed from the
    # artifact's own frames and metrics (never from artifact.validation).
    if status == "ready" and isinstance(frames, list) and structure_ok:
        all_metrics = [metric for frame in frames for metric in frame.get("metrics", [])]
        gpu_measured = sum(
            1 for metric in all_metrics
            if metric.get("metricFamily") == "gpu" and metric.get("measurementStatus") == "measured"
        )
        gpu_missing = sum(
            1 for metric in all_metrics
            if metric.get("metricFamily") == "gpu" and metric.get("measurementStatus") == "missing"
        )
        csv_schema = artifact.get("csvSchema") if isinstance(artifact.get("csvSchema"), dict) else {}
        configured = csv_schema.get("configuredColumns") if isinstance(csv_schema.get("configuredColumns"), list) else []
        expected_summary = {
            "parsedRecordCount": len(frames),
            "frameCount": len(frames),
            "metricCount": len(all_metrics),
            "measuredDurationCount": sum(
                1 for metric in all_metrics
                if metric.get("measurementKind") == "duration"
                and metric.get("measurementStatus") == "measured"
            ),
            "missingDurationCount": sum(
                1 for metric in all_metrics
                if metric.get("measurementKind") == "duration"
                and metric.get("measurementStatus") == "missing"
            ),
            "counterCount": sum(
                1 for metric in all_metrics
                if metric.get("measurementKind") == "counter"
                and metric.get("measurementStatus") == "measured"
            ),
            "percentageCount": sum(
                1 for metric in all_metrics
                if metric.get("measurementKind") == "percentage"
                and metric.get("measurementStatus") == "measured"
            ),
            "configuredColumnCount": len(configured),
            "availableColumnCount": sum(1 for column in configured if column.get("present") is True),
            "missingOptionalColumnCount": sum(
                1 for column in configured
                if column.get("present") is not True and column.get("required") is not True
            ),
            "gpuTimingAvailable": gpu_measured > 0,
        }
        computed["summaryArithmeticValid"] = summary == expected_summary
        if summary != expected_summary:
            problems.append(
                "summary arithmetic mismatch: recomputed %s, artifact carries %s"
                % (_canonical_dumps(expected_summary), _canonical_dumps(summary))
            )
        expected_coverage = {"measuredSamples": gpu_measured, "missingSamples": gpu_missing}
        availability_ok = (
            availability.get("gpuTimingCoverage") == expected_coverage
            and availability.get("gpuTimingAvailable") is (gpu_measured > 0)
            and summary.get("gpuTimingAvailable") is (gpu_measured > 0)
        )
        computed["availabilityArithmeticValid"] = availability_ok
        if not availability_ok:
            problems.append(
                "availability arithmetic mismatch: gpuTimingAvailable must be "
                "measuredSamples > 0 and gpuTimingCoverage must equal the "
                "recomputed per-metric gpu counts"
            )
        computed["noAggregationPerformed"] = all(
            metric.get("aggregation") == "sample" and metric.get("sampleCount") == 1
            for metric in all_metrics
        )
        computed["missingNotConvertedToZero"] = all(
            not (metric.get("measurementStatus") == "missing" and metric.get("rawValue") == 0.0)
            for metric in all_metrics
        )
        frame_counts_match = summary.get("frameCount") == summary.get("parsedRecordCount")
        computed["noWarmupFiltering"] = frame_counts_match
        computed["noOutlierFiltering"] = frame_counts_match
        computed["noFrameSelection"] = frame_counts_match
        present_configured = [column for column in configured if column.get("present") is True]
        computed["metricOrderDeterministic"] = all(
            check_metric_order(frame.get("metrics", []), present_configured) for frame in frames
        )
        record_indices = [frame.get("sourceRecordIndex") for frame in frames]
        computed["frameOrderPreserved"] = (
            all(isinstance(index, int) for index in record_indices)
            and all(record_indices[i] < record_indices[i + 1] for i in range(len(record_indices) - 1))
        )
        if isinstance(config, dict) and isinstance(config.get("columns"), list):
            config_keys = [
                column.get("metricKey")
                for column in config["columns"]
                if isinstance(column, dict) and column.get("metricKey")
            ]
            artifact_keys = [column.get("metricKey") for column in configured]
            if config_keys != artifact_keys:
                problems.append(
                    "csvSchema.configuredColumns metricKey order must match the "
                    "adapter config column order"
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
# Metric construction (only aggregation=sample / sampleCount=1)
# ---------------------------------------------------------------------------


def _build_metric(column, frame_id, frame_id_type, decimal_value):
    """Build one 15.1 metric for a cell. decimal_value None means missing."""
    common = {
        "metricId": "csv.%s.frame.%d" % (column["metricKey"], frame_id),
        "metricFamily": column["metricFamily"],
        "name": column["columnName"],
        "clockDomain": FAMILY_CLOCK_DOMAIN[column["metricFamily"]],
        "aggregation": "sample",
        "sampleCount": 1,
        "frameRange": {
            "frameIdType": frame_id_type,
            "frameStart": frame_id,
            "frameEnd": frame_id,
        },
        "sourceRef": ADAPTER_ID,
        "measurementKind": column["measurementKind"],
        "measurementLevel": (
            "measured_timing" if column["measurementKind"] == "duration" else "measured_context"
        ),
        "sourceMetricKey": column.get("sourceMetricKey") or column["columnName"],
        "durationSemantic": column["durationSemantic"],
    }
    kind = column["measurementKind"]
    unit = column["rawUnit"]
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
            common["denominatorSemantic"] = column["denominatorSemantic"]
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
        else:  # cycles: no conversionMetadata in CSV -> conservative null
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
            common["denominatorSemantic"] = column["denominatorSemantic"]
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
        "metricCount": 0,
        "measuredDurationCount": 0,
        "missingDurationCount": 0,
        "counterCount": 0,
        "percentageCount": 0,
        "configuredColumnCount": 0,
        "availableColumnCount": 0,
        "missingOptionalColumnCount": 0,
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
    configured_columns = []
    if isinstance(config, dict) and isinstance(config.get("columns"), list):
        configured_columns = [
            {
                "columnName": column.get("columnName"),
                "metricKey": column.get("metricKey"),
                "present": False,
                "required": column.get("required") is True,
            }
            for column in config.get("columns")
            if isinstance(column, dict)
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
        "csvSchema": {
            "headerColumns": [],
            "configuredColumns": configured_columns,
            "unusedColumns": [],
        },
        "frameIdentity": frame_identity,
        "availability": {
            "gpuTimingAvailable": False,
            "gpuTimingCoverage": {"measuredSamples": 0, "missingSamples": 0},
            "columns": [],
        },
        "frames": [],
        "summary": _empty_summary(),
        "validation": {name: flags.get(name, False) for name in VALIDATION_FLAG_NAMES},
        "reasonCodes": list(reason_codes),
    }


def run_adapter(source_path, config_path, registry_path, output_path=None):
    """Parse one CSV profiler artifact into per-frame timing evidence.

    Returns the evidence artifact dict. When output_path is given the
    canonical JSON text is written there. Fail closed at every stage.
    """
    flags = {name: False for name in VALIDATION_FLAG_NAMES}
    ops = []
    reason_codes = []
    registry = None
    csv_source = None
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

    csv_source = resolve_csv_source(registry)
    if not isinstance(csv_source, dict) or csv_source.get("adapterId") != ADAPTER_ID:
        return fail("REGISTRY_INVALID")

    # 2. Adapter config: canonical hash + exact-schema validation.
    try:
        config_text = _read_config_text(config_path)
    except OSError:
        return fail("ADAPTER_CONFIG_INVALID")
    try:
        config = json.loads(config_text)
    except ValueError:
        return fail("ADAPTER_CONFIG_INVALID")
    parse_config_hash = _sha256_text(_canonical_dumps(config))
    config_ok, config_problems = validate_adapter_config(config, registry, csv_source)
    flags["adapterConfigValid"] = config_ok
    flags["sourceCapabilitiesRespected"] = _config_capabilities_ok(config, csv_source)
    flags["adapterIdentityMatchesRegistry"] = _adapter_identity_matches(config, csv_source)
    if not config_ok:
        return fail("ADAPTER_CONFIG_INVALID")
    ops.append("config_validated")

    adapter_version = config["adapterVersion"]

    # 3. Source bytes: raw hash, declared-encoding decode (fail closed).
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

    # 4. CSV structure: header is the first non-empty record; row widths
    #    must match exactly; truly empty records are skipped deterministically.
    # Parser boundary: protects only stdlib csv construction / iteration.
    # Any parser-specific failure fails closed; unrelated exceptions are real
    # bugs and must propagate.
    try:
        rows = list(csv.reader(io.StringIO(source_text), delimiter=config["delimiter"]))
    except (csv.Error, ValueError, TypeError):
        return fail("CSV_PARSE_INVALID")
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
            return fail("CSV_PARSE_INVALID")
        data_records.append((index, row))
    flags["csvStructureValid"] = True
    flags["headerValid"] = True
    ops.append("csv_parsed")

    header_map = {name: position for position, name in enumerate(header)}

    # 5. Configured columns vs header (required missing fails; optional
    #    missing is recorded as unavailable and never fabricates metrics).
    for column in config["columns"]:
        if column["columnName"] not in header_map and column["required"] is True:
            return fail("REQUIRED_COLUMN_MISSING")
    frame_identity = config["frameIdentity"]
    if frame_identity["mode"] == "column" and frame_identity["columnName"] not in header_map:
        return fail("REQUIRED_COLUMN_MISSING")
    flags["configuredColumnsValid"] = True

    # 6. Frame identity: uniqueness + strictly increasing order.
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
    if len(set(record_frame_ids)) != len(record_frame_ids):
        return fail("FRAME_ID_DUPLICATE")
    flags["frameIdsUnique"] = True
    if any(record_frame_ids[index] >= record_frame_ids[index + 1] for index in range(len(record_frame_ids) - 1)):
        return fail("FRAME_ORDER_INVALID")
    flags["frameOrderValid"] = True

    # 7. Numeric cells and metrics: every configured present column of every
    #    record produces exactly one metric; empty -> missing (never zero);
    #    malformed / non-finite / negative duration -> whole artifact invalid.
    frames = []
    all_metrics = []
    for source_record_index, row in data_records:
        frame_id = record_frame_ids[len(frames)]
        frame_metrics = []
        for column in config["columns"]:
            if column["columnName"] not in header_map:
                continue
            cell = row[header_map[column["columnName"]]]
            stripped = cell.strip()
            if not stripped:
                metric = _build_metric(column, frame_id, frame_id_type, None)
                ops.append("missing_recorded")
            else:
                decimal_value = _parse_finite_decimal(stripped)
                if decimal_value is None:
                    return fail("NUMERIC_VALUE_INVALID")
                kind = column["measurementKind"]
                if kind == "duration" and decimal_value < 0:
                    return fail("NUMERIC_VALUE_INVALID")
                if kind == "percentage" and decimal_value < 0:
                    return fail("NUMERIC_VALUE_INVALID")
                metric = _build_metric(column, frame_id, frame_id_type, decimal_value)
                if decimal_value == 0:
                    ops.append("zero_measured")
            ok, metric_problems = timing_evidence.validate_metric(metric, registry)
            if not ok:
                return fail("TIMING_METRIC_INVALID")
            ops.append("metric_validated")
            frame_metrics.append(metric)
            all_metrics.append(metric)
        frames.append(
            {
                "frameId": frame_id,
                "frameIdType": frame_id_type,
                "sourceRecordIndex": source_record_index,
                "metrics": frame_metrics,
            }
        )
    flags["numericValuesValid"] = True
    flags["metricContractsValid"] = True

    # 7.5 Zero-sample guard: a header-only CSV, or a parse that yields no
    #     metric at all, is not usable timing evidence.
    if not frames or not all_metrics:
        return fail("NO_TIMING_SAMPLES")

    # 8. Stability: source / config / registry re-read and re-hash after the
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

    # 9. Availability: capability stays "conditional"; availability is what
    #    this particular CSV actually delivered.
    gpu_columns = [column for column in config["columns"] if column["metricFamily"] == "gpu"]
    gpu_present = [column for column in gpu_columns if column["columnName"] in header_map]
    gpu_measured = sum(
        1 for metric in all_metrics if metric["metricFamily"] == "gpu" and metric["measurementStatus"] == "measured"
    )
    gpu_missing = sum(
        1 for metric in all_metrics if metric["metricFamily"] == "gpu" and metric["measurementStatus"] == "missing"
    )
    gpu_timing_available = gpu_measured > 0
    if gpu_columns and not gpu_present:
        reason_codes.append("GPU_TIMING_COLUMN_UNAVAILABLE")

    # 10. Summary: structural counts only - no averages, no percentiles,
    #     no slow-frame counts, no bottleneck terms.
    configured_columns = [
        {
            "columnName": column["columnName"],
            "metricKey": column["metricKey"],
            "present": column["columnName"] in header_map,
            "required": column["required"] is True,
        }
        for column in config["columns"]
    ]
    availability_columns = [
        {"columnName": column["columnName"], "present": column["columnName"] in header_map}
        for column in config["columns"]
    ]
    configured_names = {column["columnName"] for column in config["columns"]}
    frame_identity_name = (
        {frame_identity["columnName"]} if frame_identity["mode"] == "column" else set()
    )
    unused_columns = [
        name for name in header if name not in configured_names and name not in frame_identity_name
    ]
    summary = {
        "parsedRecordCount": len(data_records),
        "frameCount": len(frames),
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
        "counterCount": sum(
            1
            for metric in all_metrics
            if metric["measurementKind"] == "counter" and metric["measurementStatus"] == "measured"
        ),
        "percentageCount": sum(
            1
            for metric in all_metrics
            if metric["measurementKind"] == "percentage" and metric["measurementStatus"] == "measured"
        ),
        "configuredColumnCount": len(config["columns"]),
        "availableColumnCount": sum(1 for column in config["columns"] if column["columnName"] in header_map),
        "missingOptionalColumnCount": sum(
            1
            for column in config["columns"]
            if column["required"] is not True and column["columnName"] not in header_map
        ),
        "gpuTimingAvailable": gpu_timing_available,
    }

    # 11. Snapshot + provenance + computed validation flags.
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
    behavior = compute_behavior_flags(ops, all_metrics, len(data_records), len(frames), ALIGNMENT_STATUS)
    for name, value in behavior.items():
        flags[name] = value
    flags["noSceneSpecificFacts"] = "scene_fact_recorded" not in ops and not _config_has_scene_tokens(config)
    flags["noExecutableExpressions"] = (
        "executable_expression_evaluated" not in ops and not _config_has_forbidden_keys(config)
    )
    for name, op in (
        ("noCaptureActions", "capture_action_performed"),
        ("noInsightsReads", "insights_read_performed"),
        ("noLlmCalls", "llm_call_performed"),
        ("noMcpCalls", "mcp_call_performed"),
        ("noSceneReads", "scene_read_performed"),
    ):
        flags[name] = op not in ops
    present_columns = [column for column in config["columns"] if column["columnName"] in header_map]
    flags["metricOrderDeterministic"] = all(
        check_metric_order(frame["metrics"], present_columns) for frame in frames
    )
    flags["frameOrderPreserved"] = check_frame_order(frames, record_frame_ids)

    reason_codes.insert(0, "CSV_TIMING_EVIDENCE_READY")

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
        "csvSchema": {
            "headerColumns": header,
            "configuredColumns": configured_columns,
            "unusedColumns": unused_columns,
        },
        "frameIdentity": frame_identity,
        "availability": {
            "gpuTimingAvailable": gpu_timing_available,
            "gpuTimingCoverage": {"measuredSamples": gpu_measured, "missingSamples": gpu_missing},
            "columns": availability_columns,
        },
        "frames": frames,
        "summary": summary,
        "validation": {name: flags[name] for name in VALIDATION_FLAG_NAMES},
        "reasonCodes": reason_codes,
    }
    # 12. Final self-validation before publishing: recompute key flags from
    #     the artifact itself. A "ready" artifact with any false validation
    #     flag is never published (fail closed, frames dropped, snapshot null).
    structure_ok, _structure_problems, recomputed = validate_csv_timing_artifact(
        artifact, registry, config
    )
    for name, value in recomputed.items():
        flags[name] = value
    artifact["validation"] = {name: flags[name] for name in VALIDATION_FLAG_NAMES}

    # 13. Reason-code contract + final ready gate.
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
    """The adapter must never reach for analysis / capture / network tools."""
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
        "config": os.path.join(base, "csv_profiler_adapter_config.json"),
        "registry": os.path.join(base, "timing_source_registry.json"),
        "output": os.path.join(saved, "csv_profiler_timing_evidence.json"),
    }


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    paths = default_paths()
    parser = argparse.ArgumentParser(description="TAAgent 15.2 CSV profiler adapter")
    parser.add_argument("--source", default=None)
    parser.add_argument("--config", default=paths["config"])
    parser.add_argument("--registry", default=paths["registry"])
    parser.add_argument("--output", default=paths["output"])
    args = parser.parse_args(argv)
    if not args.source:
        print("error: --source is required (path to the UE CSV profiler artifact)")
        return 2
    artifact = run_adapter(args.source, args.config, args.registry, args.output)
    print("csv profiler timing evidence -> %s" % args.output)
    summary = artifact["summary"]
    print(
        "artifactStatus: %s, frames: %d, metrics: %d, reasonCodes: %s"
        % (
            artifact["artifactStatus"],
            summary["frameCount"],
            summary["metricCount"],
            ",".join(artifact["reasonCodes"]),
        )
    )
    return 0 if artifact["artifactStatus"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
