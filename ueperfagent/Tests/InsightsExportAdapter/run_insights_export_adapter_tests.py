"""Stage 15.3 - Unreal Insights Export Adapter test matrix.

Sections:
  1  Module hygiene + 15.1 contract reuse (spec 二/七十二/七十三)
  2  Constants + config schema surface (spec 八/九/六十六/六十七)
  3  Adapter config validation (valid default + per-rule negatives)
  4  Valid export fixtures A-N + frame grouping + event context
     (spec 六十九/七十/三十九-四十八)
  5  Behavior-flag / reason-code / gate / parser-boundary unit tests
     (spec 六十六/六十八, 15.2.1 discipline)
  6  Negative tests A-AD (spec 七十一/七十二)
  7  Artifact self-validator: recompute + corruption detection (spec 五十六-五十九)
  8  Shipped default config + default paths (spec 八/六)
  9  Determinism: ready and invalid, 10x byte-stable (spec 七十四)
 10  Artifact hygiene: no claims / no capture / no scene reads (spec 五十五/六十)

All fixtures are synthetic. No real Unreal Insights export exists in this
project yet (searched in 15.2); real-artifact acceptance stays PENDING and
is a precondition for 15.5 (spec 六十三-六十五).
"""

import copy
import csv
import hashlib
import importlib.util
import json
import os
import sys
import tempfile

# ---------------------------------------------------------------------------
# Paths + module loading
# ---------------------------------------------------------------------------

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_TAA_DIR = os.path.abspath(os.path.join(_TESTS_DIR, "..", ".."))

_TE_PATH = os.path.join(_TAA_DIR, "timing_evidence.py")
_ADAPTER_PATH = os.path.join(_TAA_DIR, "unreal_insights_export_adapter.py")
_REGISTRY_PATH = os.path.join(_TAA_DIR, "timing_source_registry.json")
_CONFIG_PATH = os.path.join(_TAA_DIR, "unreal_insights_export_adapter_config.json")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


timing_evidence = load_module("timing_evidence", _TE_PATH)
adapter = load_module("unreal_insights_export_adapter", _ADAPTER_PATH)
# The adapter's own spec-loaded instance is the single canonical contract
# object for these tests; alias identity is asserted against it.
timing_evidence = adapter.timing_evidence

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TOTAL = [0]


def check(condition, message):
    _TOTAL[0] += 1
    if not condition:
        raise AssertionError("CHECK FAILED: %s" % message)


def load_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def read_text(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def canonical_dumps(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_bytes(path, data):
    with open(path, "wb") as handle:
        handle.write(data)


TMP = tempfile.mkdtemp(prefix="taagent_153_")
_COUNTER = [0]


def next_counter():
    _COUNTER[0] += 1
    return _COUNTER[0]


SHIPPED_REGISTRY = load_json(_REGISTRY_PATH)
DEFAULT_CONFIG = load_json(_CONFIG_PATH)

# Pristine registry copy the adapter parses (tests never mutate this file).
_SHIPPED_REGISTRY_COPY = os.path.join(TMP, "shipped_registry.json")
write_text(_SHIPPED_REGISTRY_COPY, json.dumps(SHIPPED_REGISTRY, indent=2, ensure_ascii=False))


def make_config(mutations=None):
    config = copy.deepcopy(DEFAULT_CONFIG)
    if mutations:
        for key, value in mutations.items():
            config[key] = value
    return config


def write_mutated_registry(mutations):
    """Deep-mutate a pristine copy of the shipped registry; return its path."""
    registry = copy.deepcopy(SHIPPED_REGISTRY)
    for path, value in mutations:
        parts = path.split(".")
        target = registry
        for part in parts[:-1]:
            target = target[int(part)] if isinstance(target, list) else target[part]
        if isinstance(target, list):
            target[int(parts[-1])] = value
        else:
            target[parts[-1]] = value
    path = os.path.join(TMP, "registry_mut_%03d.json" % next_counter())
    write_text(path, json.dumps(registry, indent=2, ensure_ascii=False))
    return path


def run_export(csv_text, config_mutations=None, registry_path=None, as_bytes=None, source_name=None, config=None, output_path=None):
    if config is None:
        config = make_config(config_mutations or {})
    name = source_name or ("export_%03d" % next_counter())
    csv_path = os.path.join(TMP, "%s.txt" % name)
    config_path = os.path.join(TMP, "%s_config.json" % name)
    write_text(config_path, json.dumps(config, indent=2, ensure_ascii=False))
    if as_bytes is not None:
        write_bytes(csv_path, as_bytes)
    else:
        write_text(csv_path, csv_text)
    artifact = adapter.run_adapter(
        csv_path, config_path, registry_path or _SHIPPED_REGISTRY_COPY, output_path
    )
    return artifact, csv_path, config_path, config


def check_invalid_invariants(artifact, code):
    check(artifact["artifactStatus"] == "invalid", "%s: artifactStatus must be invalid" % code)
    check(artifact["timingSnapshotId"] is None, "%s: snapshot must be null" % code)
    check(artifact["frames"] == [], "%s: frames must be empty" % code)
    check(
        "INSIGHTS_TIMING_EVIDENCE_READY" not in artifact["reasonCodes"],
        "%s: no READY code on invalid" % code,
    )
    check(
        artifact["reasonCodes"]
        and all(item in adapter.REASON_CODES for item in artifact["reasonCodes"]),
        "%s: reasonCodes must be declared machine codes" % code,
    )
    check(artifact["summary"] == adapter._empty_summary(), "%s: summary must be empty" % code)


def artifact_strings(artifact):
    lowered = [str(text).lower() for text in adapter._walk_strings(artifact)]
    lowered.extend(str(key).lower() for key in adapter._walk_keys(artifact))
    return lowered


READY_CODE = "INSIGHTS_TIMING_EVIDENCE_READY"

# ---------------------------------------------------------------------------
# Fixture CSVs (synthetic; the default config maps
# Frame / Name / InclusiveDurationMs / ExclusiveDurationMs / GpuDurationMs)
# ---------------------------------------------------------------------------

FIXTURE_A = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,A,4.0,3.0\n"
    "0,B,2.5,2.0\n"
    "1,A,4.2,3.1\n"
)

FIXTURE_B = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs,GpuDurationMs\n"
    "0,A,4.0,3.0,9.2\n"
    "0,B,2.5,2.0,9.5\n"
    "1,A,4.2,3.1,9.8\n"
)

FIXTURE_D = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs,GpuDurationMs\n"
    "0,A,4.0,3.0,\n"
    "0,B,2.5,2.0,9.5\n"
)

FIXTURE_E = "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs,GpuDurationMs\n0,A,0,0,0\n"

FIXTURE_F = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,A,4.0,3.0\n"
    "0,B,2.5,2.0\n"
)

FIXTURE_G = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,B,4.0,3.0\n"
    "0,B,2.5,2.0\n"
)

FIXTURE_H = 'Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,"BasePass,Shadow",4.0,3.0\n'

FIXTURE_K = (
    "Name,InclusiveDurationMs,ExclusiveDurationMs\n"
    "A,4.0,3.0\n"
    "B,2.5,2.0\n"
)

FIXTURE_GROUPING = (
    "Frame,Name,Duration\n"
    "0,A,1.0\n"
    "0,B,2.0\n"
    "0,B,3.0\n"
    "1,A,1.5\n"
)

GROUPING_CONFIG = {
    "metricMappings": [
        {
            "columnName": "Duration",
            "metricKey": "scope_ms",
            "metricFamily": "cpu_scope",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "inclusive",
            "required": True,
            "sourceMetricKey": "Duration",
        }
    ]
}

CONTEXT_CONFIG = {
    "eventIdentity": {
        "eventNameColumn": "Name",
        "eventIdColumn": "EventId",
        "trackColumn": "Track",
        "threadColumn": "Thread",
        "depthColumn": "Depth",
        "parentIdColumn": "ParentId",
    }
}

FIXTURE_CONTEXT = (
    "Frame,Name,EventId,Track,Thread,Depth,ParentId,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,A,e1,T1,GameThread,0,,4.0,3.0\n"
    "0,B,e2,T2,RenderThread,1,e1,2.5,2.0\n"
)

RELATIVE_CONFIG = {
    "frameIdentity": {
        "mode": "capture_relative_row_order",
        "frameIdType": "capture_relative_index",
    }
}

SECONDS_US_CONFIG = {
    "metricMappings": [
        {
            "columnName": "IncSeconds",
            "metricKey": "scope_inc_s",
            "metricFamily": "cpu_scope",
            "measurementKind": "duration",
            "rawUnit": "seconds",
            "durationSemantic": "inclusive",
            "required": True,
            "sourceMetricKey": "IncSeconds",
        },
        {
            "columnName": "ExcMicros",
            "metricKey": "scope_exc_us",
            "metricFamily": "cpu_scope",
            "measurementKind": "duration",
            "rawUnit": "microseconds",
            "durationSemantic": "exclusive",
            "required": True,
            "sourceMetricKey": "ExcMicros",
        },
    ]
}

FIXTURE_SECONDS_US = "Frame,Name,IncSeconds,ExcMicros\n0,A,0.004,3000\n"

CYCLES_CONFIG = {
    "metricMappings": [
        {
            "columnName": "ScopeCycles",
            "metricKey": "scope_cycles",
            "metricFamily": "cpu_scope",
            "measurementKind": "duration",
            "rawUnit": "cycles",
            "durationSemantic": "inclusive",
            "required": True,
            "sourceMetricKey": "ScopeCycles",
        }
    ]
}

FIXTURE_CYCLES = "Frame,Name,ScopeCycles\n0,A,16000000000\n"

COUNTER_CONFIG = {
    "metricMappings": [
        {
            "columnName": "DrawCount",
            "metricKey": "draw_count",
            "metricFamily": "counter",
            "measurementKind": "counter",
            "rawUnit": "count",
            "durationSemantic": "counter",
            "required": True,
            "sourceMetricKey": "DrawCount",
        },
        {
            "columnName": "OccupancyPct",
            "metricKey": "occupancy_pct",
            "metricFamily": "counter",
            "measurementKind": "percentage",
            "rawUnit": "percentage",
            "durationSemantic": "sample",
            "required": True,
            "sourceMetricKey": "OccupancyPct",
            "denominatorSemantic": "frame",
        },
    ]
}

FIXTURE_COUNTER = "Frame,Name,DrawCount,OccupancyPct\n0,A,120,85.5\n"

THREAD_TOTALS_CONFIG = {
    "metricMappings": [
        {
            "columnName": "FrameTotal",
            "metricKey": "frame_total",
            "metricFamily": "frame",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "frame_total",
            "required": True,
            "sourceMetricKey": "FrameTotal",
        },
        {
            "columnName": "GameThread",
            "metricKey": "game_thread",
            "metricFamily": "game_thread",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "sample",
            "required": True,
            "sourceMetricKey": "GameThread",
        },
        {
            "columnName": "RenderThread",
            "metricKey": "render_thread",
            "metricFamily": "render_thread",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "sample",
            "required": True,
            "sourceMetricKey": "RenderThread",
        },
        {
            "columnName": "RHIThread",
            "metricKey": "rhi_thread",
            "metricFamily": "rhi_thread",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "sample",
            "required": True,
            "sourceMetricKey": "RHIThread",
        },
        {
            "columnName": "GPUTotal",
            "metricKey": "gpu_total",
            "metricFamily": "gpu",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "sample",
            "required": True,
            "sourceMetricKey": "GPUTotal",
        },
        {
            "columnName": "ScopeInc",
            "metricKey": "scope_inc",
            "metricFamily": "cpu_scope",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "inclusive",
            "required": True,
            "sourceMetricKey": "ScopeInc",
        },
    ]
}

FIXTURE_THREAD_TOTALS = (
    "Frame,Name,FrameTotal,GameThread,RenderThread,RHIThread,GPUTotal,ScopeInc\n"
    "0,A,16.7,12.0,9.5,8.1,15.2,4.0\n"
    "0,B,16.7,5.2,4.4,3.9,15.2,2.5\n"
    "1,A,17.1,12.4,9.7,8.3,15.6,4.2\n"
)

# ===========================================================================
# Section 1: module hygiene + 15.1 contract reuse
# ===========================================================================

check(timing_evidence.__name__ == "timing_evidence", "1: adapter loads the 15.1 contract module")
check(adapter._import_scan(), "1: import scan must pass")
source_text = read_text(_ADAPTER_PATH)
source_lowered = source_text.lower()
for token in (
    "import openai",
    "import anthropic",
    "import unreal",
    "import renderdoc",
    "import subprocess",
    "import requests",
    "import socket",
    "import pandas",
    "import numpy",
    "import statistics",
    "import insights",
    "import traceservices",
):
    check(token not in source_lowered, "1: adapter must not import %r" % token)
for token in timing_evidence.FORBIDDEN_SCENE_TOKENS:
    check(token not in source_lowered, "1: scene token %r must not appear in adapter source" % token)
for token in ("16.6", "33.3"):
    check(token not in source_lowered, "1: budget threshold %r must not appear in adapter source" % token)
check(
    "capture_action_performed" in source_text and "raw_utrace_read_performed" in source_text,
    "1: audit ops must be declared",
)
for module_name in ("pandas", "numpy", "subprocess", "socket", "requests", "urllib.request"):
    check(module_name not in sys.modules, "1: %s must not be loaded" % module_name)

# 15.1 contract reuse: identity aliases, never redefined.
for name in (
    "METRIC_FAMILIES",
    "DURATION_SEMANTICS",
    "FRAME_ID_TYPES",
    "MEASUREMENT_KINDS",
    "UNITS",
    "TIME_UNITS",
    "FAMILY_CLOCK_DOMAIN",
):
    check(
        getattr(adapter, name) is getattr(timing_evidence, name),
        "1: adapter.%s must be the 15.1 contract object itself" % name,
    )
check(adapter.timing_evidence.validate_registry is timing_evidence.validate_registry, "1: validate_registry reused")
check(adapter.timing_evidence.validate_metric is timing_evidence.validate_metric, "1: validate_metric reused")
check(adapter.timing_evidence.timing_snapshot_id is timing_evidence.timing_snapshot_id, "1: timing_snapshot_id reused")
check(not hasattr(adapter, "validate_registry"), "1: adapter must not redefine validate_registry")
check(not hasattr(adapter, "validate_metric"), "1: adapter must not redefine validate_metric")
check(not hasattr(adapter, "timing_snapshot_id"), "1: adapter must not redefine timing_snapshot_id")
check(
    adapter._SCENE_TOKENS is timing_evidence.FORBIDDEN_SCENE_TOKENS,
    "1: scene tokens reused from the contract",
)

# ===========================================================================
# Section 2: constants + config schema surface
# ===========================================================================

check(adapter.REPORT_TYPE == "unreal_insights_timing_evidence", "2: reportType")
check(adapter.CONFIG_TYPE == "ue_insights_export_adapter_config", "2: configType")
check(adapter.SOURCE_TYPE == "unreal_insights_export", "2: sourceType")
check(adapter.ADAPTER_ID == "ue_insights_export_v1", "2: adapterId")
check(adapter.ALIGNMENT_STATUS == "unverified", "2: alignmentStatus fixed unverified")
check(adapter.EXPORT_FORMAT == "delimited_table", "2: only delimited_table format")
check(adapter.EXPORT_GRANULARITY == "per_frame_event_sample", "2: granularity fixed")

expected_reason_codes = (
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
check(adapter.REASON_CODES == expected_reason_codes, "2: reason codes exact")
check(len(set(adapter.REASON_CODES)) == len(adapter.REASON_CODES), "2: reason codes unique")

expected_flags = (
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
check(adapter.VALIDATION_FLAG_NAMES == expected_flags, "2: validation flags exact")
check(len(set(adapter.VALIDATION_FLAG_NAMES)) == len(adapter.VALIDATION_FLAG_NAMES), "2: flags unique")
check(len(set(adapter.AUDIT_OP_NAMES)) == len(adapter.AUDIT_OP_NAMES), "2: audit ops unique")

check(
    set(DEFAULT_CONFIG.keys()) == set(adapter.CONFIG_REQUIRED_KEYS),
    "2: shipped config top-level keys exactly match the declared schema",
)
check(DEFAULT_CONFIG["format"] == "delimited_table", "2: shipped config format")
check(DEFAULT_CONFIG["encoding"] == "utf-8-sig", "2: shipped config encoding")
check(DEFAULT_CONFIG["delimiter"] == ",", "2: shipped config delimiter")
check(DEFAULT_CONFIG["exportGranularity"] == "per_frame_event_sample", "2: shipped config granularity")
check(
    DEFAULT_CONFIG["frameIdentity"]
    == {"mode": "column", "columnName": "Frame", "frameIdType": "insights_frame_index"},
    "2: shipped frame identity is explicit insights frame index",
)
check(DEFAULT_CONFIG["eventIdentity"] == {"eventNameColumn": "Name"}, "2: shipped event identity")
check(DEFAULT_CONFIG["columns"] == {"headerPolicy": "first_non_empty_record"}, "2: shipped header policy")
check(len(DEFAULT_CONFIG["metricMappings"]) == 3, "2: shipped config has three mappings")
check(
    [m["metricKey"] for m in DEFAULT_CONFIG["metricMappings"]]
    == ["scope_inclusive_ms", "scope_exclusive_ms", "gpu_scope_ms"],
    "2: shipped mapping order",
)
check(
    DEFAULT_CONFIG["metricMappings"][0]["durationSemantic"] == "inclusive"
    and DEFAULT_CONFIG["metricMappings"][1]["durationSemantic"] == "exclusive",
    "2: inclusive/exclusive are explicit per mapping, never derived",
)

# ===========================================================================
# Section 3: adapter config validation
# ===========================================================================

insights_source = adapter.resolve_insights_source(SHIPPED_REGISTRY)
check(isinstance(insights_source, dict), "3: registry carries the insights source")
ok, problems = adapter.validate_adapter_config(DEFAULT_CONFIG, SHIPPED_REGISTRY, insights_source)
check(ok and not problems, "3: shipped default config must validate clean: %s" % problems)
check(
    adapter._config_capabilities_ok(DEFAULT_CONFIG, insights_source),
    "3: default config binds to insights capabilities",
)
check(
    adapter._adapter_identity_matches(DEFAULT_CONFIG, insights_source),
    "3: default config identity matches registry",
)

CONFIG_NEGATIVES = [
    ("extra top-level key", {"extraField": True}),
    ("wrong schemaVersion", {"schemaVersion": 2}),
    ("wrong configType", {"configType": "other"}),
    ("wrong sourceType", {"sourceType": "csv_profiler"}),
    ("wrong adapterId", {"adapterId": "ue_csv_profiler_v1"}),
    ("wrong adapterVersion", {"adapterVersion": 2}),
    ("adapterVersion zero", {"adapterVersion": 0}),
    ("adapterVersion string", {"adapterVersion": "1"}),
    ("wrong format", {"format": "csv"}),
    ("wrong encoding", {"encoding": "latin-1"}),
    ("multi-char delimiter", {"delimiter": "||"}),
    ("newline delimiter", {"delimiter": "\n"}),
    ("quote delimiter", {"delimiter": '"'}),
    ("wrong granularity", {"exportGranularity": "frame_summary"}),
    (
        "frameIdentity column missing frameIdType",
        {"frameIdentity": {"mode": "column", "columnName": "Frame"}},
    ),
    (
        "frameIdentity column wrong frameIdType",
        {"frameIdentity": {"mode": "column", "columnName": "Frame", "frameIdType": "csv_frame_index"}},
    ),
    (
        "frameIdentity relative wrong frameIdType",
        {"frameIdentity": {"mode": "capture_relative_row_order", "frameIdType": "insights_frame_index"}},
    ),
    ("frameIdentity unknown mode", {"frameIdentity": {"mode": "auto", "frameIdType": "capture_relative_index"}}),
    ("eventIdentity missing eventNameColumn", {"eventIdentity": {}}),
    ("eventIdentity unknown key", {"eventIdentity": {"eventNameColumn": "Name", "actorName": "X"}}),
    ("eventIdentity empty column", {"eventIdentity": {"eventNameColumn": ""}}),
    ("columns wrong policy", {"columns": {"headerPolicy": "skip_preamble"}}),
    ("columns extra key", {"columns": {"headerPolicy": "first_non_empty_record", "rowFilter": True}}),
    ("empty metricMappings", {"metricMappings": []}),
    (
        "mapping missing required key",
        {"metricMappings": [{"columnName": "X", "metricKey": "x", "metricFamily": "cpu_scope", "measurementKind": "duration", "rawUnit": "milliseconds", "required": True}]},
    ),
    (
        "mapping extra key",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "x",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "inclusive",
                    "required": True,
                    "expression": "1+1",
                }
            ]
        },
    ),
    (
        "duplicate mapping columnName",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "x1",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "inclusive",
                    "required": True,
                },
                {
                    "columnName": "X",
                    "metricKey": "x2",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "exclusive",
                    "required": True,
                },
            ]
        },
    ),
    (
        "duplicate metricKey",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "same",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "inclusive",
                    "required": True,
                },
                {
                    "columnName": "Y",
                    "metricKey": "same",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "exclusive",
                    "required": True,
                },
            ]
        },
    ),
    (
        "duration with count unit",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "x",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "count",
                    "durationSemantic": "inclusive",
                    "required": True,
                }
            ]
        },
    ),
    (
        "counter with wrong semantic",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "x",
                    "metricFamily": "counter",
                    "measurementKind": "counter",
                    "rawUnit": "count",
                    "durationSemantic": "sample",
                    "required": True,
                }
            ]
        },
    ),
    (
        "percentage without denominatorSemantic",
        {
            "metricMappings": [
                {
                    "columnName": "X",
                    "metricKey": "x",
                    "metricFamily": "counter",
                    "measurementKind": "percentage",
                    "rawUnit": "percentage",
                    "durationSemantic": "sample",
                    "required": True,
                }
            ]
        },
    ),
    (
        "frame column reused as event name column",
        {"frameIdentity": {"mode": "column", "columnName": "Name", "frameIdType": "insights_frame_index"}},
    ),
    (
        "mapping column reused as event name column",
        {
            "metricMappings": [
                {
                    "columnName": "Name",
                    "metricKey": "x",
                    "metricFamily": "cpu_scope",
                    "measurementKind": "duration",
                    "rawUnit": "milliseconds",
                    "durationSemantic": "inclusive",
                    "required": True,
                }
            ]
        },
    ),
    ("actor attribution key", {"actorAttribution": {"actorName": "X"}}),
    ("causal claim key", {"causalClaim": "slow"}),
    ("bottleneck key", {"bottleneck": "OceanPlane"}),
    ("budget key", {"budgetMs": 16.6}),
    ("scene token", {"sourcePathHint": "current capture"}),
]
for label, mutations in CONFIG_NEGATIVES:
    bad = make_config(mutations)
    ok, problems = adapter.validate_adapter_config(bad, SHIPPED_REGISTRY, insights_source)
    check(not ok, "3: config negative %s must be rejected (%s)" % (label, problems))

# Capability binding negatives via registry mutation.
registry_no_ms = write_mutated_registry(
    [("sources.1.supportedUnits", ["seconds", "microseconds", "cycles", "count", "percentage"])]
)
registry_no_ms_data = load_json(registry_no_ms)
ok, problems = adapter.validate_adapter_config(
    DEFAULT_CONFIG, registry_no_ms_data, adapter.resolve_insights_source(registry_no_ms_data)
)
check(not ok, "3: milliseconds mapping against a registry without milliseconds must be rejected: %s" % problems[:2])

# Registry invariant: declaring gpu_scope requires supportsGpuScopes == true,
# so a valid "no gpu scope" registry drops both consistently.
registry_no_gpu_scope = write_mutated_registry(
    [
        ("sources.1.supportsGpuScopes", False),
        (
            "sources.1.supportedMetricFamilies",
            ["frame", "game_thread", "render_thread", "rhi_thread", "gpu", "cpu_scope", "counter"],
        ),
    ]
)
ok, problems = adapter.validate_adapter_config(
    DEFAULT_CONFIG, load_json(registry_no_gpu_scope), load_json(registry_no_gpu_scope)["sources"][1]
)
check(not ok, "3: gpu_scope mapping against a source without gpu scope capability must be rejected")

registry_cycles = write_mutated_registry(
    [("sources.1.supportedUnits", ["seconds", "milliseconds", "microseconds", "cycles", "count", "percentage"])]
)
ok, problems = adapter.validate_adapter_config(
    make_config(CYCLES_CONFIG), load_json(registry_cycles), load_json(registry_cycles)["sources"][1]
)
check(ok and not problems, "3: cycles mapping valid once the registry declares cycles: %s" % problems)

# ===========================================================================
# Section 4: valid fixtures A-N + frame grouping + event context
# ===========================================================================

# --- Fixture B: CPU + GPU scopes, full expected arithmetic. -----------------
artifact, csv_path, config_path, config = run_export(FIXTURE_B)
check(artifact["artifactStatus"] == "ready", "4B: ready")
check(artifact["reasonCodes"] == [READY_CODE], "4B: reasonCodes exactly READY")
check(all(artifact["validation"][name] is True for name in adapter.VALIDATION_FLAG_NAMES), "4B: all 38 flags true")
check(len(artifact["validation"]) == 38, "4B: exactly 38 validation flags")
check(artifact["alignmentStatus"] == "unverified", "4B: alignment stays unverified")
check(artifact["reportType"] == adapter.REPORT_TYPE, "4B: reportType")
check(artifact["schemaVersion"] == 1, "4B: schemaVersion")
check(artifact["timingRegistrySha256"] == sha256_bytes(read_bytes(_SHIPPED_REGISTRY_COPY)), "4B: registry sha")
check(artifact["source"]["sourceSha256"] == sha256_bytes(read_bytes(csv_path)), "4B: source sha")
check(artifact["source"]["byteSize"] == len(read_bytes(csv_path)), "4B: byteSize")
check(artifact["source"]["parseConfigHash"] == sha256_text(canonical_dumps(config)), "4B: parseConfigHash")
check(artifact["source"]["sourceType"] == "unreal_insights_export", "4B: sourceType")
check(artifact["source"]["adapterId"] == "ue_insights_export_v1", "4B: adapterId")
check(artifact["source"]["adapterVersion"] == 1, "4B: adapterVersion")
snapshot_recomputed = timing_evidence.timing_snapshot_id(
    artifact["source"]["sourceSha256"],
    "unreal_insights_export",
    "ue_insights_export_v1",
    1,
    artifact["source"]["parseConfigHash"],
)
check(artifact["timingSnapshotId"] == snapshot_recomputed, "4B: snapshot id equals the 15.1 recompute")
check(artifact["timingSnapshotId"] == adapter._compute_snapshot_id(
    artifact["source"]["sourceSha256"], 1, artifact["source"]["parseConfigHash"]
), "4B: snapshot id via adapter seam")

check(artifact["exportSchema"]["headerColumns"] == ["Frame", "Name", "InclusiveDurationMs", "ExclusiveDurationMs", "GpuDurationMs"], "4B: headerColumns")
check(artifact["exportSchema"]["unusedColumns"] == [], "4B: unusedColumns empty")
check(
    artifact["exportSchema"]["configuredMappings"]
    == [
        {"columnName": "InclusiveDurationMs", "metricKey": "scope_inclusive_ms", "present": True, "required": True},
        {"columnName": "ExclusiveDurationMs", "metricKey": "scope_exclusive_ms", "present": True, "required": True},
        {"columnName": "GpuDurationMs", "metricKey": "gpu_scope_ms", "present": True, "required": False},
    ],
    "4B: configuredMappings",
)

check(len(artifact["frames"]) == 2, "4B: two grouped frames")
frame0, frame1 = artifact["frames"]
check(frame0["frameId"] == 0 and frame0["frameIdType"] == "insights_frame_index", "4B: frame0 identity")
check(frame1["frameId"] == 1, "4B: frame1 identity")
check(len(frame0["events"]) == 2 and len(frame1["events"]) == 1, "4B: event grouping")
check([event["eventOrdinal"] for event in frame0["events"]] == [0, 1], "4B: ordinals within frame")
check(frame1["events"][0]["eventOrdinal"] == 0, "4B: ordinal resets per frame")
check([event["sourceRecordIndex"] for event in frame0["events"]] == [1, 2], "4B: record indices")
check(frame1["events"][0]["sourceRecordIndex"] == 3, "4B: record index continues")
check(frame0["events"][0]["eventContext"] == {"eventName": "A"}, "4B: event context A")
check(frame0["events"][1]["eventContext"] == {"eventName": "B"}, "4B: event context B")

event_metrics = frame0["events"][0]["metrics"]
check(len(event_metrics) == 3, "4B: three metrics per event")
check(event_metrics[0]["metricId"] == "insights.scope_inclusive_ms.frame.0.event.0", "4B: metricId format")
check(event_metrics[1]["metricId"] == "insights.scope_exclusive_ms.frame.0.event.0", "4B: metricId format")
check(event_metrics[2]["metricId"] == "insights.gpu_scope_ms.frame.0.event.0", "4B: metricId format")
check(frame0["events"][1]["metrics"][0]["metricId"] == "insights.scope_inclusive_ms.frame.0.event.1", "4B: ordinal in id")
check(frame1["events"][0]["metrics"][0]["metricId"] == "insights.scope_inclusive_ms.frame.1.event.0", "4B: frame in id")
all_ids = [m["metricId"] for f in artifact["frames"] for e in f["events"] for m in e["metrics"]]
check(len(set(all_ids)) == 9, "4B: nine distinct metric ids")
for metric in event_metrics:
    check(set(metric.keys()) == set(timing_evidence.METRIC_REQUIRED_FIELDS) | {"sourceMetricKey"}, "4B: metric field set")
    check(metric["aggregation"] == "sample" and metric["sampleCount"] == 1, "4B: sample-only metrics")
    check(metric["frameRange"] == {"frameIdType": "insights_frame_index", "frameStart": 0, "frameEnd": 0}, "4B: frameRange")
    check(metric["sourceRef"] == "ue_insights_export_v1", "4B: sourceRef")
    check(metric["measurementLevel"] == "measured_timing", "4B: measured_timing level")
check(event_metrics[0]["clockDomain"] == "cpu_wall" and event_metrics[0]["metricFamily"] == "cpu_scope", "4B: cpu scope domain")
check(event_metrics[2]["clockDomain"] == "gpu_duration" and event_metrics[2]["metricFamily"] == "gpu_scope", "4B: gpu scope domain")
check(event_metrics[0]["rawValue"] == 4.0 and event_metrics[0]["canonicalValueMs"] == 4.0, "4B: ms exact")
check(event_metrics[0]["conversionStatus"] == "exact", "4B: exact conversion")

check(
    artifact["summary"]
    == {
        "parsedRecordCount": 3,
        "frameCount": 2,
        "eventCount": 3,
        "metricCount": 9,
        "measuredDurationCount": 9,
        "missingDurationCount": 0,
        "cpuScopeMetricCount": 6,
        "gpuScopeMetricCount": 3,
        "frameMetricCount": 0,
        "gameThreadMetricCount": 0,
        "renderThreadMetricCount": 0,
        "rhiThreadMetricCount": 0,
        "gpuMetricCount": 0,
        "gpuTimingAvailable": True,
    },
    "4B: summary exact",
)
check(
    artifact["availability"]
    == {
        "cpuTimingAvailable": True,
        "gpuTimingAvailable": True,
        "cpuScopeCoverage": {"measuredSamples": 6, "missingSamples": 0},
        "gpuScopeCoverage": {"measuredSamples": 3, "missingSamples": 0},
        "configuredMappings": artifact["exportSchema"]["configuredMappings"],
    },
    "4B: availability exact",
)

ok, problems, computed = adapter.validate_insights_timing_artifact(artifact, SHIPPED_REGISTRY, config)
check(ok and not problems, "4B: self-validator accepts ready artifact: %s" % problems[:3])
check(all(computed[name] is True for name in computed), "4B: all recomputed flags true")
check(computed["artifactStructureValid"] is True, "4B: structure recomputed")
check(computed["summaryArithmeticValid"] is True, "4B: summary recomputed")
check(computed["availabilityArithmeticValid"] is True, "4B: availability recomputed")

roundtrip = json.loads(canonical_dumps(artifact))
check(roundtrip == artifact, "4B: canonical JSON round-trips exactly")

# --- Fixture A: CPU scopes only -> GPU_TIMING_UNAVAILABLE. -------------------
artifact_a, _, _, _ = run_export(FIXTURE_A)
check(artifact_a["artifactStatus"] == "ready", "4A: ready")
check(artifact_a["reasonCodes"] == [READY_CODE, "GPU_TIMING_UNAVAILABLE"], "4A: gpu unavailable code")
check(artifact_a["availability"]["gpuTimingAvailable"] is False, "4A: gpu not available")
check(artifact_a["availability"]["cpuTimingAvailable"] is True, "4A: cpu available")
check(artifact_a["availability"]["gpuScopeCoverage"] == {"measuredSamples": 0, "missingSamples": 0}, "4A: gpu coverage zero")
check(artifact_a["summary"]["gpuTimingAvailable"] is False, "4A: summary gpu false")
check(artifact_a["summary"]["metricCount"] == 6 and artifact_a["summary"]["eventCount"] == 3, "4A: counts")
check(artifact_a["frames"][0]["frameId"] == 0 and len(artifact_a["frames"]) == 2, "4A: grouping")
ok, problems, computed = adapter.validate_insights_timing_artifact(artifact_a, SHIPPED_REGISTRY)
check(ok and not problems, "4A: validator accepts cpu-only ready artifact: %s" % problems[:3])

# --- Fixture D: partial missing GPU. -----------------------------------------
artifact_d, _, _, _ = run_export(FIXTURE_D)
check(artifact_d["artifactStatus"] == "ready", "4D: ready")
check(artifact_d["summary"]["measuredDurationCount"] == 5 and artifact_d["summary"]["missingDurationCount"] == 1, "4D: measured/missing durations")
check(artifact_d["availability"]["gpuScopeCoverage"] == {"measuredSamples": 1, "missingSamples": 1}, "4D: gpu coverage partial")
check(artifact_d["availability"]["gpuTimingAvailable"] is True, "4D: gpu available from measured samples")
missing = [m for f in artifact_d["frames"] for e in f["events"] for m in e["metrics"] if m["measurementStatus"] == "missing"]
check(len(missing) == 1, "4D: one missing metric")
check(missing[0]["rawValue"] is None and missing[0]["canonicalValueMs"] is None, "4D: missing stays null, never zero")
check(missing[0]["conversionStatus"] == "unsupported", "4D: missing conversion unsupported")
check(missing[0]["metricId"] == "insights.gpu_scope_ms.frame.0.event.0", "4D: missing metric id")

# --- Fixture E: measured zero. ------------------------------------------------
artifact_e, _, _, _ = run_export(FIXTURE_E)
check(artifact_e["artifactStatus"] == "ready", "4E: ready")
zero_metrics = [m for f in artifact_e["frames"] for e in f["events"] for m in e["metrics"]]
check(all(m["measurementStatus"] == "measured" for m in zero_metrics), "4E: zero is measured, not missing")
check(all(m["rawValue"] == 0.0 and m["canonicalValueMs"] == 0.0 for m in zero_metrics), "4E: zero canonical value")
check(artifact_e["summary"]["measuredDurationCount"] == 3, "4E: measured count includes zeros")

# --- Fixtures F / G: same-frame multi-event and duplicate names. ------------
artifact_f, _, _, _ = run_export(FIXTURE_F)
check(len(artifact_f["frames"]) == 1 and len(artifact_f["frames"][0]["events"]) == 2, "4F: one frame, two events")
check([e["eventContext"]["eventName"] for e in artifact_f["frames"][0]["events"]] == ["A", "B"], "4F: source order")
artifact_g, _, _, _ = run_export(FIXTURE_G)
check(len(artifact_g["frames"]) == 1 and len(artifact_g["frames"][0]["events"]) == 2, "4G: duplicate names stay separate events")
names_g = [e["eventContext"]["eventName"] for e in artifact_g["frames"][0]["events"]]
check(names_g == ["B", "B"], "4G: both events named B")
ids_g = [m["metricId"] for f in artifact_g["frames"] for e in f["events"] for m in e["metrics"]]
check(ids_g == [
    "insights.scope_inclusive_ms.frame.0.event.0",
    "insights.scope_exclusive_ms.frame.0.event.0",
    "insights.scope_inclusive_ms.frame.0.event.1",
    "insights.scope_exclusive_ms.frame.0.event.1",
], "4G: duplicate names never merged, distinct ordinals")

# --- Fixture H: quoted event names. -------------------------------------------
artifact_h, _, _, _ = run_export(FIXTURE_H)
check(artifact_h["artifactStatus"] == "ready", "4H: ready")
check(artifact_h["frames"][0]["events"][0]["eventContext"]["eventName"] == "BasePass,Shadow", "4H: quoted name preserved")

# --- Fixture I: UTF-8 BOM. -----------------------------------------------------
artifact_i, _, _, _ = run_export(FIXTURE_A, as_bytes=b"\xef\xbb\xbf" + FIXTURE_A.encode("utf-8"))
check(artifact_i["artifactStatus"] == "ready", "4I: BOM + utf-8-sig ready")
check(artifact_i["exportSchema"]["headerColumns"][0] == "Frame", "4I: BOM stripped, header clean")
check(artifact_i["frames"] == artifact_a["frames"], "4I: BOM does not change metrics")

# --- Fixture J: CRLF vs LF. -----------------------------------------------------
artifact_j, _, _, _ = run_export(FIXTURE_A.replace("\n", "\r\n"))
check(artifact_j["artifactStatus"] == "ready", "4J: CRLF ready")
check(artifact_j["frames"] == artifact_a["frames"], "4J: same metrics as LF")
check(artifact_j["source"]["sourceSha256"] != artifact_a["source"]["sourceSha256"], "4J: raw bytes differ")
check(artifact_j["source"]["byteSize"] > artifact_a["source"]["byteSize"], "4J: CRLF raw size larger")

# --- Fixture K: relative-index mode (explicit capture_relative_row_order). ---
artifact_k, _, _, config_k = run_export(FIXTURE_K, config_mutations=RELATIVE_CONFIG)
check(artifact_k["artifactStatus"] == "ready", "4K: relative mode ready")
check(len(artifact_k["frames"]) == 2, "4K: each row its own frame")
check([f["frameId"] for f in artifact_k["frames"]] == [0, 1], "4K: capture-relative ids")
check(all(f["frameIdType"] == "capture_relative_index" for f in artifact_k["frames"]), "4K: frameIdType")
check(artifact_k["frameIdentity"] == RELATIVE_CONFIG["frameIdentity"], "4K: frameIdentity echoed")
check(all(len(f["events"]) == 1 for f in artifact_k["frames"]), "4K: one event per relative frame")

# --- Fixture L: seconds / microseconds conversions. ----------------------------
artifact_l, _, _, _ = run_export(FIXTURE_SECONDS_US, config_mutations=SECONDS_US_CONFIG)
check(artifact_l["artifactStatus"] == "ready", "4L: ready")
metrics_l = artifact_l["frames"][0]["events"][0]["metrics"]
check(metrics_l[0]["rawValue"] == 0.004 and metrics_l[0]["canonicalValueMs"] == 4.0, "4L: seconds x1000")
check(metrics_l[1]["rawValue"] == 3000.0 and metrics_l[1]["canonicalValueMs"] == 3.0, "4L: microseconds x0.001")
check(metrics_l[0]["conversionStatus"] == "exact", "4L: exact conversion")

# --- Fixture M: cycles (unconverted) with a registry declaring cycles. -------
registry_cycles_path = write_mutated_registry(
    [("sources.1.supportedUnits", ["seconds", "milliseconds", "microseconds", "cycles", "count", "percentage"])]
)
artifact_m, _, _, _ = run_export(FIXTURE_CYCLES, config_mutations=CYCLES_CONFIG, registry_path=registry_cycles_path)
check(artifact_m["artifactStatus"] == "ready", "4M: cycles parse ready (registry declares cycles)")
metric_m = artifact_m["frames"][0]["events"][0]["metrics"][0]
check(metric_m["rawValue"] == 16000000000.0, "4M: raw cycles preserved")
check(metric_m["canonicalValueMs"] is None, "4M: cycles canonical null, never guessed")
check(metric_m["conversionStatus"] == "missing_conversion_metadata", "4M: conversion status")
# Frozen registry integration note (15.1 registry stays untouched):
artifact_m_frozen, _, _, _ = run_export(FIXTURE_CYCLES, config_mutations=CYCLES_CONFIG)
check(artifact_m_frozen["artifactStatus"] == "invalid", "4M: frozen registry lacks cycles")
check(artifact_m_frozen["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "4M: capability binding refuses cycles against frozen registry")
check(artifact_m_frozen["validation"]["sourceCapabilitiesRespected"] is False, "4M: capability flag false")

# --- Fixture N: counter / percentage. -------------------------------------------
artifact_n, _, _, _ = run_export(FIXTURE_COUNTER, config_mutations=COUNTER_CONFIG)
check(artifact_n["artifactStatus"] == "ready", "4N: ready")
metrics_n = artifact_n["frames"][0]["events"][0]["metrics"]
check(metrics_n[0]["measurementLevel"] == "measured_context" and metrics_n[0]["measurementKind"] == "counter", "4N: counter context level")
check(metrics_n[0]["rawValue"] == 120.0 and metrics_n[0]["canonicalValueMs"] is None, "4N: counter canonical null")
check(metrics_n[0]["conversionStatus"] == "not_required", "4N: counter no conversion")
check(metrics_n[1]["measurementKind"] == "percentage" and metrics_n[1]["denominatorSemantic"] == "frame", "4N: percentage denominator")
check(metrics_n[1]["rawValue"] == 85.5 and metrics_n[1]["durationSemantic"] == "sample", "4N: percentage sample")
check(artifact_n["summary"]["metricCount"] == 2 and artifact_n["summary"]["measuredDurationCount"] == 0, "4N: no duration metrics")

# --- Fixture C: thread totals + scopes (explicit mappings, never summed). ------
artifact_c, _, _, _ = run_export(FIXTURE_THREAD_TOTALS, config_mutations=THREAD_TOTALS_CONFIG)
check(artifact_c["artifactStatus"] == "ready", "4C: ready")
check(artifact_c["summary"]["metricCount"] == 18 and artifact_c["summary"]["eventCount"] == 3, "4C: 3 events x 6 mappings")
check(artifact_c["summary"]["frameMetricCount"] == 3, "4C: frame family count")
check(artifact_c["summary"]["gameThreadMetricCount"] == 3, "4C: game thread count")
check(artifact_c["summary"]["renderThreadMetricCount"] == 3, "4C: render thread count")
check(artifact_c["summary"]["rhiThreadMetricCount"] == 3, "4C: rhi thread count")
check(artifact_c["summary"]["gpuMetricCount"] == 3, "4C: gpu count")
check(artifact_c["summary"]["cpuScopeMetricCount"] == 3, "4C: cpu scope count")
check(artifact_c["availability"]["cpuTimingAvailable"] is True, "4C: cpu timing available")
check(artifact_c["availability"]["gpuTimingAvailable"] is True, "4C: gpu timing available")
domains = {m["metricFamily"]: m["clockDomain"] for m in artifact_c["frames"][0]["events"][0]["metrics"]}
check(domains["frame"] == "frame_duration", "4C: frame domain")
check(domains["game_thread"] == "cpu_wall", "4C: game thread domain")
check(domains["gpu"] == "gpu_duration", "4C: gpu domain")
# Thread totals are explicit export rows, never summed from scopes:
totals = artifact_c["frames"][0]["events"][0]["metrics"]
check(totals[1]["rawValue"] == 12.0 and totals[5]["rawValue"] == 4.0, "4C: game thread total and scope stay separate rows")

# --- Frame-grouping fixture (spec 70): 1,1,1,2 with duplicate names. -----------
artifact_group, _, _, _ = run_export(FIXTURE_GROUPING, config_mutations=GROUPING_CONFIG)
check(artifact_group["artifactStatus"] == "ready", "4G70: ready")
check(len(artifact_group["frames"]) == 2, "4G70: 4 rows group into 2 frames")
frame_g0, frame_g1 = artifact_group["frames"]
check(frame_g0["frameId"] == 0 and len(frame_g0["events"]) == 3, "4G70: frame 0 has three events")
check(frame_g1["frameId"] == 1 and len(frame_g1["events"]) == 1, "4G70: frame 1 has one event")
check([e["eventOrdinal"] for e in frame_g0["events"]] == [0, 1, 2], "4G70: ordinals 0,1,2")
check([e["eventContext"]["eventName"] for e in frame_g0["events"]] == ["A", "B", "B"], "4G70: names in row order")
check(frame_g0["events"][1]["metrics"][0]["metricId"] == "insights.scope_ms.frame.0.event.1", "4G70: first B ordinal 1")
check(frame_g0["events"][2]["metrics"][0]["metricId"] == "insights.scope_ms.frame.0.event.2", "4G70: second B ordinal 2")
check(frame_g0["events"][1]["metrics"][0]["rawValue"] == 2.0 and frame_g0["events"][2]["metrics"][0]["rawValue"] == 3.0, "4G70: no cross-event merging")
check(artifact_group["summary"]["parsedRecordCount"] == 4 and artifact_group["summary"]["eventCount"] == 4, "4G70: every record one event")
check(artifact_group["summary"]["frameCount"] == 2, "4G70: frame count from grouping")

# --- Event context columns (provenance only). -----------------------------------
artifact_ctx, _, _, _ = run_export(FIXTURE_CONTEXT, config_mutations=CONTEXT_CONFIG)
check(artifact_ctx["artifactStatus"] == "ready", "4CTX: ready")
ctx_a = artifact_ctx["frames"][0]["events"][0]["eventContext"]
check(ctx_a == {"eventName": "A", "eventId": "e1", "track": "T1", "thread": "GameThread", "depth": 0}, "4CTX: context A (empty parentId omitted)")
ctx_b = artifact_ctx["frames"][0]["events"][1]["eventContext"]
check(ctx_b == {"eventName": "B", "eventId": "e2", "track": "T2", "thread": "RenderThread", "depth": 1, "parentId": "e1"}, "4CTX: context B with parentId")
check(artifact_ctx["exportSchema"]["unusedColumns"] == [], "4CTX: context columns are used, not unused")
# depth is provenance only: no additivity arithmetic anywhere in the artifact.
depth_metrics = [m for f in artifact_ctx["frames"] for e in f["events"] for m in e["metrics"]]
check(all(m["aggregation"] == "sample" for m in depth_metrics), "4CTX: depth never becomes aggregation")

# --- Empty rows are skipped deterministically. -----------------------------------
empty_rows_csv = (
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,A,4.0,3.0\n"
    "\n"
    "1,B,2.5,2.0\n"
)
artifact_empty, _, _, _ = run_export(empty_rows_csv)
check(artifact_empty["artifactStatus"] == "ready", "4EMPTY: ready")
check(artifact_empty["summary"]["parsedRecordCount"] == 2, "4EMPTY: two data records")
check([e["sourceRecordIndex"] for f in artifact_empty["frames"] for e in f["events"]] == [1, 3], "4EMPTY: blank row counted by csv, skipped by adapter")

# --- Path independence: same content, different location -> same snapshot. ------
artifact_p1, _, _, _ = run_export(FIXTURE_B)
artifact_p2, _, _, _ = run_export(FIXTURE_B)
check(artifact_p1["timingSnapshotId"] == artifact_p2["timingSnapshotId"], "4PATH: snapshot path-independent")
check(artifact_p1["source"]["sourceSha256"] == artifact_p2["source"]["sourceSha256"], "4PATH: content hash identical")
check(artifact_p1["source"]["sourcePath"] != artifact_p2["source"]["sourcePath"], "4PATH: paths differ")

# ===========================================================================
# Section 5: behavior flags / reason codes / gate / parser boundary
# ===========================================================================

behavior_cases = [
    (["aggregation_performed"], "noAggregationPerformed"),
    (["warmup_filtering_performed"], "noWarmupFiltering"),
    (["outlier_filtering_performed"], "noOutlierFiltering"),
    (["frame_selection_performed"], "noFrameSelection"),
    (["gpu_timing_estimated"], "gpuTimingNotEstimated"),
    (["missing_converted_to_zero"], "missingNotConvertedToZero"),
    (["alignment_upgraded"], "alignmentRemainsUnverified"),
]
for ops, flag in behavior_cases:
    behavior = adapter.compute_behavior_flags(ops, [], 3, 3, "unverified")
    check(behavior[flag] is False, "5: op %r flips %s" % (ops[0], flag))
    clean = adapter.compute_behavior_flags([], [], 3, 3, "unverified")
    check(clean[flag] is True, "5: clean log keeps %s true" % flag)
behavior = adapter.compute_behavior_flags([], [], 3, 2, "unverified")
check(behavior["noFrameSelection"] is False, "5: event_count != record_count flips noFrameSelection")
check(behavior["noWarmupFiltering"] is False, "5: event_count != record_count flips noWarmupFiltering")
check(behavior["noOutlierFiltering"] is False, "5: event_count != record_count flips noOutlierFiltering")
corrupt_metric = {"measurementStatus": "missing", "rawValue": 0.0}
check(adapter.compute_behavior_flags([], [corrupt_metric], 1, 1, "unverified")["missingNotConvertedToZero"] is False, "5: missing+0.0 flips flag")
aggregate_metric = {"aggregation": "mean", "sampleCount": 10}
check(adapter.compute_behavior_flags([], [aggregate_metric], 1, 1, "unverified")["noAggregationPerformed"] is False, "5: aggregate metric flips flag")
check(adapter.compute_behavior_flags([], [], 1, 1, "verified_same_capture")["alignmentRemainsUnverified"] is False, "5: upgraded alignment flips flag")

# Reason-code contract.
ok, problems = adapter._validate_reason_codes("ready", [READY_CODE])
check(ok and not problems, "5: ready with READY first")
ok, problems = adapter._validate_reason_codes("ready", [READY_CODE, "GPU_TIMING_UNAVAILABLE"])
check(ok and not problems, "5: ready with extra declared code")
ok, problems = adapter._validate_reason_codes("ready", ["GPU_TIMING_UNAVAILABLE"])
check(not ok, "5: ready without READY first")
ok, problems = adapter._validate_reason_codes("invalid", ["GPU_TIMING_UNAVAILABLE"])
check(ok and not problems, "5: invalid with declared code")
ok, problems = adapter._validate_reason_codes("invalid", [READY_CODE])
check(not ok, "5: invalid must not carry READY")
ok, problems = adapter._validate_reason_codes("ready", [])
check(not ok, "5: empty reasonCodes")
ok, problems = adapter._validate_reason_codes("ready", ["NOT_A_CODE"])
check(not ok, "5: undeclared code")
ok, problems = adapter._validate_reason_codes("partial", [READY_CODE])
check(not ok, "5: unknown status")

# Ready gate.
all_true = {name: True for name in adapter.VALIDATION_FLAG_NAMES}
check(adapter._ready_gate_passes(all_true, [{"x": 1}], [{"y": 1}]), "5: gate passes all-true + frames + metrics")
for name in adapter.VALIDATION_FLAG_NAMES:
    flags = dict(all_true)
    del flags[name]
    check(not adapter._ready_gate_passes(flags, [{"x": 1}], [{"y": 1}]), "5: gate fails on missing flag %s" % name)
flags = dict(all_true)
flags["registryValid"] = False
check(not adapter._ready_gate_passes(flags, [{"x": 1}], [{"y": 1}]), "5: gate fails on false flag")
flags = dict(all_true)
flags["registryValid"] = None
check(not adapter._ready_gate_passes(flags, [{"x": 1}], [{"y": 1}]), "5: gate fails on null flag")
flags = dict(all_true)
flags["registryValid"] = "yes"
check(not adapter._ready_gate_passes(flags, [{"x": 1}], [{"y": 1}]), "5: gate fails on non-bool flag")
check(not adapter._ready_gate_passes(all_true, [], [{"y": 1}]), "5: gate fails on empty frames")
check(not adapter._ready_gate_passes(all_true, [{"x": 1}], []), "5: gate fails on empty metrics")

# Metric / event order helpers.
order_metrics = [
    {"metricId": "insights.a.frame.0.event.0"},
    {"metricId": "insights.b.frame.0.event.0"},
]
check(adapter.check_metric_order(order_metrics, [{"metricKey": "a"}, {"metricKey": "b"}]), "5: metric order ok")
check(not adapter.check_metric_order(list(reversed(order_metrics)), [{"metricKey": "a"}, {"metricKey": "b"}]), "5: metric order reversed")
check(not adapter.check_metric_order(order_metrics[:1], [{"metricKey": "a"}, {"metricKey": "b"}]), "5: metric count mismatch")
check(not adapter.check_metric_order(order_metrics, []), "5: no expected order")
ordered_events = [{"events": [{"sourceRecordIndex": 1}, {"sourceRecordIndex": 2}]}]
check(adapter.check_event_order(ordered_events), "5: event order ok")
check(not adapter.check_event_order([{"events": [{"sourceRecordIndex": 2}, {"sourceRecordIndex": 1}]}]), "5: event order reversed")
check(not adapter.check_event_order([{"events": [{"sourceRecordIndex": "x"}]}]), "5: non-integer record index")

# Parser boundary: only stdlib csv failures are converted to
# EXPORT_PARSE_INVALID; unrelated exceptions propagate as real bugs.
artifact_ok_path, csv_path, config_path, config = run_export(FIXTURE_B)
old_reader = adapter.csv.reader
try:
    def _boom(*args, **kwargs):
        raise csv.Error("parser boundary boom")
    adapter.csv.reader = _boom
    bad = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter.csv.reader = old_reader
check(bad["artifactStatus"] == "invalid" and bad["reasonCodes"] == ["EXPORT_PARSE_INVALID"], "5: csv.Error -> EXPORT_PARSE_INVALID")
try:
    def _runtime_boom(*args, **kwargs):
        raise RuntimeError("not a parser failure")
    adapter.csv.reader = _runtime_boom
    raised = False
    try:
        adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
    except RuntimeError:
        raised = True
    check(raised, "5: unrelated exceptions propagate")
finally:
    adapter.csv.reader = old_reader

# ===========================================================================
# Section 6: negative tests A-AD
# ===========================================================================

registry_bad = write_mutated_registry([("guardrails.missingTimingMayBeZero", True)])
artifact, _, _, _ = run_export(FIXTURE_B, registry_path=registry_bad)
check_invalid_invariants(artifact, "NEG-A registry")
check(artifact["reasonCodes"] == ["REGISTRY_INVALID"], "NEG-A: REGISTRY_INVALID")
check(artifact["validation"]["registryValid"] is False, "NEG-A: registryValid false")

artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"extraField": True})
check_invalid_invariants(artifact, "NEG-B extra key")
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG-B: ADAPTER_CONFIG_INVALID")
check(artifact["validation"]["adapterConfigValid"] is False, "NEG-B: adapterConfigValid false")
check(artifact["validation"]["noExecutableExpressions"] is True, "NEG-B: expression flag unaffected by neutral extra key")
check(artifact["validation"]["noActorAttribution"] is True, "NEG-B: actor flag unaffected")

artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"adapterVersion": 2})
check_invalid_invariants(artifact, "NEG-C version")
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG-C: ADAPTER_CONFIG_INVALID")
check(artifact["source"]["adapterVersion"] == 2, "NEG-C: version echoed")

artifact, _, _, _ = run_export("Name,InclusiveDurationMs,ExclusiveDurationMs\nA,4.0,3.0\n")
check_invalid_invariants(artifact, "NEG-D frame column")
check(artifact["reasonCodes"] == ["REQUIRED_COLUMN_MISSING"], "NEG-D: REQUIRED_COLUMN_MISSING")

artifact, _, _, _ = run_export(
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,A,4.0,3.0\n1,B,2.5,2.0\n0,A,1.0,1.0\n"
)
check_invalid_invariants(artifact, "NEG-E frame order")
check(artifact["reasonCodes"] == ["FRAME_ORDER_INVALID"], "NEG-E: FRAME_ORDER_INVALID")
check(artifact["validation"]["frameOrderValid"] is False, "NEG-E: frameOrderValid false")

for label, bad_cell in (("NaN", "NaN"), ("Inf", "Infinity"), ("negative", "-1.5"), ("suffixed", "12ms"), ("empty-name", "")):
    if label == "empty-name":
        csv_text = "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,,4.0,3.0\n"
        expected = "EXPORT_PARSE_INVALID"
    else:
        csv_text = "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,A,%s,3.0\n" % bad_cell
        expected = "NUMERIC_VALUE_INVALID"
    artifact, _, _, _ = run_export(csv_text)
    check_invalid_invariants(artifact, "NEG %s" % label)
    check(artifact["reasonCodes"] == [expected], "NEG %s: %s" % (label, expected))
    check(artifact["validation"]["numericValuesValid"] is False, "NEG %s: numericValuesValid false" % label)

artifact, _, _, _ = run_export("Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0.5,A,4.0,3.0\n")
check_invalid_invariants(artifact, "NEG non-integer frame")
check(artifact["reasonCodes"] == ["FRAME_ID_INVALID"], "NEG: FRAME_ID_INVALID")
check(artifact["validation"]["frameIdentityValid"] is False, "NEG: frameIdentityValid false")

# J: unsupported unit via registry mutation.
artifact, _, _, _ = run_export(FIXTURE_B, registry_path=registry_no_ms)
check_invalid_invariants(artifact, "NEG-J unit")
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG-J: ADAPTER_CONFIG_INVALID")
check(artifact["validation"]["sourceCapabilitiesRespected"] is False, "NEG-J: capabilities false")

# K: gpu_scope mapped against a source without gpu scope capability.
artifact, _, _, _ = run_export(FIXTURE_B, registry_path=registry_no_gpu_scope)
check_invalid_invariants(artifact, "NEG-K gpu scope")
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG-K: ADAPTER_CONFIG_INVALID")

# M: metric that passes config but fails validate_metric (frame family +
# unknown semantic) -> TIMING_METRIC_INVALID.
FRAME_UNKNOWN_CONFIG = {
    "metricMappings": [
        {
            "columnName": "FrameTime",
            "metricKey": "frame_time",
            "metricFamily": "frame",
            "measurementKind": "duration",
            "rawUnit": "milliseconds",
            "durationSemantic": "unknown",
            "required": True,
            "sourceMetricKey": "FrameTime",
        }
    ]
}
artifact, _, _, _ = run_export("Frame,Name,FrameTime\n0,A,16.7\n", config_mutations=FRAME_UNKNOWN_CONFIG)
check_invalid_invariants(artifact, "NEG-M metric")
check(artifact["reasonCodes"] == ["TIMING_METRIC_INVALID"], "NEG-M: TIMING_METRIC_INVALID")
check(artifact["validation"]["metricContractsValid"] is False, "NEG-M: metricContractsValid false")

# N/O/P: stability mutations.
artifact_stable, csv_path, config_path, config = run_export(FIXTURE_B)
source_bytes = read_bytes(csv_path)
config_text = read_text(config_path)
registry_text = read_bytes(_SHIPPED_REGISTRY_COPY).decode("utf-8")
old_read_source = adapter._read_source_bytes
try:
    queue = [source_bytes, source_bytes + b"\n"]
    adapter._read_source_bytes = lambda path: queue.pop(0)
    artifact = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter._read_source_bytes = old_read_source
check_invalid_invariants(artifact, "NEG-N source mutation")
check(artifact["reasonCodes"] == ["SOURCE_CHANGED_DURING_PARSE"], "NEG-N: SOURCE_CHANGED_DURING_PARSE")
check(artifact["validation"]["sourceHashStable"] is False, "NEG-N: sourceHashStable false")
old_read_config = adapter._read_config_text
try:
    changed_config_text = config_text.replace('"adapterVersion": 1', '"adapterVersion": 2')
    check(changed_config_text != config_text, "NEG-O: semantic config change")
    queue = [config_text, changed_config_text]
    adapter._read_config_text = lambda path: queue.pop(0)
    artifact = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter._read_config_text = old_read_config
check_invalid_invariants(artifact, "NEG-O config mutation")
check(artifact["reasonCodes"] == ["CONFIG_CHANGED_DURING_PARSE"], "NEG-O: CONFIG_CHANGED_DURING_PARSE")
check(artifact["validation"]["configHashStable"] is False, "NEG-O: configHashStable false")
old_read_registry = adapter._read_registry_text
try:
    queue = [registry_text, registry_text + "\n"]
    adapter._read_registry_text = lambda path: queue.pop(0)
    artifact = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter._read_registry_text = old_read_registry
check_invalid_invariants(artifact, "NEG-P registry mutation")
check(artifact["reasonCodes"] == ["REGISTRY_CHANGED_DURING_PARSE"], "NEG-P: REGISTRY_CHANGED_DURING_PARSE")
check(artifact["validation"]["registryHashStable"] is False, "NEG-P: registryHashStable false")

# V/W/X: claim-key injections flip exactly their own flag.
artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"actorAttribution": {"actorName": "X"}})
check_invalid_invariants(artifact, "NEG-V actor")
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG-V: ADAPTER_CONFIG_INVALID")
check(artifact["validation"]["noActorAttribution"] is False, "NEG-V: noActorAttribution false")
check(artifact["validation"]["noCausalClaims"] is True, "NEG-V: causal flag unaffected")
check(artifact["validation"]["noBottleneckClaims"] is True, "NEG-V: bottleneck flag unaffected")
artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"causalClaim": "slow"})
check_invalid_invariants(artifact, "NEG-W causal")
check(artifact["validation"]["noCausalClaims"] is False, "NEG-W: noCausalClaims false")
check(artifact["validation"]["noActorAttribution"] is True, "NEG-W: actor flag unaffected")
artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"bottleneck": "X"})
check_invalid_invariants(artifact, "NEG-X bottleneck")
check(artifact["validation"]["noBottleneckClaims"] is False, "NEG-X: noBottleneckClaims false")
check(artifact["validation"]["noExecutableExpressions"] is True, "NEG-X: expression flag unaffected by claim key")
artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"budgetMs": 16.6})
check_invalid_invariants(artifact, "NEG budget")
check(artifact["validation"]["noExecutableExpressions"] is False, "NEG budget: expression/budget flag false")
check(artifact["validation"]["noBottleneckClaims"] is True, "NEG budget: bottleneck flag unaffected")

# Y: snapshot corruption via the compute seam.
old_compute = adapter._compute_snapshot_id
try:
    adapter._compute_snapshot_id = lambda sha, ver, cfg_hash: "ab" * 32
    artifact = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter._compute_snapshot_id = old_compute
check_invalid_invariants(artifact, "NEG-Y snapshot")
check(artifact["reasonCodes"] == ["ARTIFACT_VALIDATION_FAILED"], "NEG-Y: ARTIFACT_VALIDATION_FAILED")
check(artifact["validation"]["snapshotIdValid"] is False, "NEG-Y: snapshotIdValid false")
check(artifact["frames"] == [] and artifact["timingSnapshotId"] is None, "NEG-Y: no partial evidence")

# AC: header-only / empty-rows-only -> NO_TIMING_SAMPLES.
artifact, _, _, _ = run_export("Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n")
check_invalid_invariants(artifact, "NEG-AC header-only")
check(artifact["reasonCodes"] == ["NO_TIMING_SAMPLES"], "NEG-AC: NO_TIMING_SAMPLES")
artifact, _, _, _ = run_export("Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n\n\n")
check_invalid_invariants(artifact, "NEG-AC blank rows")
check(artifact["reasonCodes"] == ["NO_TIMING_SAMPLES"], "NEG-AC: NO_TIMING_SAMPLES blank")
artifact, _, _, _ = run_export(
    "Frame,Name,InclusiveDurationMs\n0,A,4.0\n",
    config_mutations={
        "metricMappings": [
            {
                "columnName": "GpuDurationMs",
                "metricKey": "gpu_scope_ms",
                "metricFamily": "gpu_scope",
                "measurementKind": "duration",
                "rawUnit": "milliseconds",
                "durationSemantic": "inclusive",
                "required": False,
                "sourceMetricKey": "GpuDurationMs",
            }
        ]
    },
)
check_invalid_invariants(artifact, "NEG-AC optional-only")
check(artifact["reasonCodes"] == ["NO_TIMING_SAMPLES"], "NEG-AC: only optional mappings, none present")

# AD: raw .utrace is refused before any read.
utrace_path = os.path.join(TMP, "capture_%03d.utrace" % next_counter())
write_text(utrace_path, FIXTURE_B)
artifact = adapter.run_adapter(utrace_path, config_path, _SHIPPED_REGISTRY_COPY, None)
check_invalid_invariants(artifact, "NEG-AD utrace")
check(artifact["reasonCodes"] == ["RAW_UTRACE_NOT_SUPPORTED"], "NEG-AD: RAW_UTRACE_NOT_SUPPORTED")
check(artifact["validation"]["noRawUtraceReads"] is True, "NEG-AD: noRawUtraceReads true (nothing was read)")
missing_utrace = os.path.join(TMP, "missing_%03d.utrace" % next_counter())
artifact = adapter.run_adapter(missing_utrace, config_path, _SHIPPED_REGISTRY_COPY, None)
check(artifact["reasonCodes"] == ["RAW_UTRACE_NOT_SUPPORTED"], "NEG-AD: refused even before existence check")

# Extra structural negatives.
artifact, _, _, _ = run_export(FIXTURE_B, source_name="missing_%03d" % next_counter())
artifact = adapter.run_adapter(
    os.path.join(TMP, "definitely_missing_%03d.txt" % next_counter()), config_path, _SHIPPED_REGISTRY_COPY, None
)
check_invalid_invariants(artifact, "NEG source missing")
check(artifact["reasonCodes"] == ["SOURCE_MISSING"], "NEG: SOURCE_MISSING")
artifact, _, _, _ = run_export(FIXTURE_A, as_bytes=b"\x80\x81\xfe" + FIXTURE_A.encode("utf-8"))
check_invalid_invariants(artifact, "NEG encoding")
check(artifact["reasonCodes"] == ["SOURCE_ENCODING_INVALID"], "NEG: SOURCE_ENCODING_INVALID")
# BOM under a non-sig encoding is a header problem, not a decode failure:
artifact, _, _, _ = run_export(FIXTURE_A, as_bytes=b"\xef\xbb\xbf" + FIXTURE_A.encode("utf-8"), config_mutations={"encoding": "utf-8"})
check_invalid_invariants(artifact, "NEG bom mismatch")
check(artifact["reasonCodes"] == ["REQUIRED_COLUMN_MISSING"], "NEG: BOM survives as part of the first header cell")
artifact, _, _, _ = run_export(
    "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,A,4.0,3.0\nFrame,Name,InclusiveDurationMs,ExclusiveDurationMs\n1,B,2.5,2.0\n"
)
check_invalid_invariants(artifact, "NEG repeated header")
check(artifact["reasonCodes"] == ["HEADER_INVALID"], "NEG: HEADER_INVALID repeated")
artifact, _, _, _ = run_export("Frame,Name,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,A,4.0,3.0\n")
check_invalid_invariants(artifact, "NEG duplicate header")
check(artifact["reasonCodes"] == ["DUPLICATE_COLUMN"], "NEG: DUPLICATE_COLUMN")
artifact, _, _, _ = run_export("Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,A,4.0\n")
check_invalid_invariants(artifact, "NEG width")
check(artifact["reasonCodes"] == ["EXPORT_PARSE_INVALID"], "NEG: EXPORT_PARSE_INVALID width")
artifact, _, _, _ = run_export('Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n0,"A",4.0,"3.0,2.0\n')
check_invalid_invariants(artifact, "NEG malformed quote")
check(artifact["reasonCodes"] == ["NUMERIC_VALUE_INVALID"], "NEG: malformed quote corrupts a numeric cell")
artifact, _, _, _ = run_export(
    "Frame,Name,EventId,Track,Thread,Depth,ParentId,InclusiveDurationMs,ExclusiveDurationMs\n"
    "0,A,e1,T1,GameThread,abc,,4.0,3.0\n",
    config_mutations=CONTEXT_CONFIG,
)
check_invalid_invariants(artifact, "NEG depth")
check(artifact["reasonCodes"] == ["NUMERIC_VALUE_INVALID"], "NEG: malformed depth is a numeric failure")
artifact, _, _, _ = run_export(FIXTURE_B, config_mutations={"columns": {"headerPolicy": "skip_preamble"}})
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG: wrong header policy")

# Gate seam: forcing the gate closed fails the whole artifact.
artifact_gated, csv_path, config_path, config = run_export(FIXTURE_B)
old_gate = adapter._ready_gate_passes
try:
    adapter._ready_gate_passes = lambda flags, frames, metrics: False
    artifact = adapter.run_adapter(csv_path, config_path, _SHIPPED_REGISTRY_COPY, None)
finally:
    adapter._ready_gate_passes = old_gate
check_invalid_invariants(artifact, "NEG gate")
check(artifact["reasonCodes"] == ["ARTIFACT_VALIDATION_FAILED"], "NEG gate: ARTIFACT_VALIDATION_FAILED")

# Malformed config / registry JSON files fail closed.
bad_config_path = os.path.join(TMP, "bad_config_%03d.json" % next_counter())
write_text(bad_config_path, "{not json")
artifact = adapter.run_adapter(csv_path, bad_config_path, _SHIPPED_REGISTRY_COPY, None)
check(artifact["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"], "NEG: malformed config JSON")
bad_registry_path = os.path.join(TMP, "bad_registry_%03d.json" % next_counter())
write_text(bad_registry_path, "{not json")
artifact = adapter.run_adapter(csv_path, config_path, bad_registry_path, None)
check(artifact["reasonCodes"] == ["REGISTRY_INVALID"], "NEG: malformed registry JSON")

# ===========================================================================
# Section 7: artifact self-validator corruption detection
# ===========================================================================

ready_artifact, _, _, _ = run_export(FIXTURE_B)

tampered = copy.deepcopy(ready_artifact)
tampered["summary"]["metricCount"] += 1
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: summary tamper rejected")
check(computed["summaryArithmeticValid"] is False, "7: summaryArithmeticValid recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["availability"]["cpuScopeCoverage"]["measuredSamples"] += 1
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: availability tamper rejected")
check(computed["availabilityArithmeticValid"] is False, "7: availabilityArithmeticValid recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"][0]["events"][0]["eventOrdinal"] = 99
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: ordinal tamper rejected")
check(computed["artifactStructureValid"] is False, "7: artifactStructureValid recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"][0]["events"][0]["eventContext"]["actorName"] = "X"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: actor context tamper rejected")
check(computed["noActorAttribution"] is False, "7: noActorAttribution recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["causalClaim"] = "OceanPlane is slow"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: causal claim tamper rejected")
check(computed["noCausalClaims"] is False, "7: noCausalClaims recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["bottleneck"] = "OceanPlane"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: bottleneck tamper rejected")
check(computed["noBottleneckClaims"] is False, "7: noBottleneckClaims recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["severity"] = "high"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: severity tamper rejected")
check(computed["noBottleneckClaims"] is False, "7: severity folds into bottleneck claims")

tampered = copy.deepcopy(ready_artifact)
tampered["alignmentStatus"] = "verified_same_capture"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: alignment tamper rejected")
check(computed["alignmentRemainsUnverified"] is False, "7: alignmentRemainsUnverified recomputed false")

tampered = copy.deepcopy(ready_artifact)
tampered["timingSnapshotId"] = None
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: null snapshot on ready rejected")

tampered = copy.deepcopy(ready_artifact)
tampered["reasonCodes"] = ["GPU_TIMING_UNAVAILABLE"]
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: reason tamper rejected")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"][0]["events"][0]["metrics"][0]["metricFamily"] = "gpu"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: metric tamper rejected")
check(computed["artifactStructureValid"] is False, "7: metric contract re-validated")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"] = []
tampered["summary"] = adapter._empty_summary()
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: empty frames on ready rejected")

tampered = copy.deepcopy(ready_artifact)
tampered["reportType"] = "csv_profiler_timing_evidence"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: wrong reportType rejected")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"][0]["events"][0]["metrics"][0]["aggregation"] = "mean"
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: aggregate metric tamper rejected")
check(computed["artifactStructureValid"] is False, "7: validate_metric re-validates aggregation per metric")

tampered = copy.deepcopy(ready_artifact)
tampered["frames"][0]["events"][0]["metrics"][0]["measurementStatus"] = "missing"
tampered["frames"][0]["events"][0]["metrics"][0]["rawValue"] = 0.0
ok, problems, computed = adapter.validate_insights_timing_artifact(tampered, SHIPPED_REGISTRY)
check(not ok, "7: missing-to-zero tamper rejected")
check(computed["artifactStructureValid"] is False, "7: missing status with a non-null rawValue violates the metric contract")

# Validator on a well-formed invalid artifact.
invalid_artifact, _, _, _ = run_export("Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n")
ok, problems, computed = adapter.validate_insights_timing_artifact(invalid_artifact, SHIPPED_REGISTRY)
check(ok and not problems, "7: well-formed invalid artifact validates as invalid: %s" % problems[:3])
ok, problems, computed = adapter.validate_insights_timing_artifact({"x": 1}, SHIPPED_REGISTRY)
check(not ok, "7: non-object artifact rejected")
ok, problems, computed = adapter.validate_insights_timing_artifact(ready_artifact, None)
check(not ok, "7: missing registry rejected")

# ===========================================================================
# Section 8: shipped default config + default paths
# ===========================================================================

ok, problems = adapter.validate_adapter_config(DEFAULT_CONFIG, SHIPPED_REGISTRY, insights_source)
check(ok and not problems, "8: shipped config validates against shipped registry")
check(
    sha256_text(canonical_dumps(DEFAULT_CONFIG)) == ready_artifact["source"]["parseConfigHash"],
    "8: parseConfigHash equals the canonical shipped-config hash",
)
paths = adapter.default_paths()
check(os.path.isfile(paths["config"]) and os.path.abspath(paths["config"]) == os.path.abspath(_CONFIG_PATH), "8: default config path")
check(os.path.isfile(paths["registry"]) and os.path.abspath(paths["registry"]) == os.path.abspath(_REGISTRY_PATH), "8: default registry path")
check(paths["output"].endswith(os.path.join("Saved", "TAAgent", "unreal_insights_timing_evidence.json")), "8: default output path")

# ===========================================================================
# Section 9: determinism - 10x byte-stable (ready and invalid)
# ===========================================================================

_, csv_path_d, config_path_d, _ = run_export(FIXTURE_B)
outputs = []
for _ in range(10):
    artifact = adapter.run_adapter(csv_path_d, config_path_d, _SHIPPED_REGISTRY_COPY, None)
    outputs.append(canonical_dumps(artifact))
check(len(set(outputs)) == 1, "9: run_adapter ready 10x byte-stable")

out_path = os.path.join(TMP, "cli_out_%03d.json" % next_counter())
cli_outputs = []
for _ in range(10):
    code = adapter.main(["--source", csv_path_d, "--config", config_path_d, "--registry", _SHIPPED_REGISTRY_COPY, "--output", out_path])
    check(code == 0, "9: CLI ready returns 0")
    cli_outputs.append(read_text(out_path))
check(len(set(cli_outputs)) == 1, "9: CLI ready 10x byte-stable")
check(json.loads(cli_outputs[0]) == json.loads(outputs[0]), "9: CLI output equals run_adapter output")

invalid_csv_path = os.path.join(TMP, "header_only_%03d.txt" % next_counter())
write_text(invalid_csv_path, "Frame,Name,InclusiveDurationMs,ExclusiveDurationMs\n")
invalid_outputs = []
for _ in range(10):
    artifact = adapter.run_adapter(invalid_csv_path, config_path_d, _SHIPPED_REGISTRY_COPY, None)
    invalid_outputs.append(canonical_dumps(artifact))
check(len(set(invalid_outputs)) == 1, "9: invalid 10x byte-stable")

utrace_determinism = []
for _ in range(10):
    artifact = adapter.run_adapter(utrace_path, config_path_d, _SHIPPED_REGISTRY_COPY, None)
    utrace_determinism.append(canonical_dumps(artifact))
check(len(set(utrace_determinism)) == 1, "9: utrace refusal 10x byte-stable")

code = adapter.main(["--source", invalid_csv_path, "--config", config_path_d, "--registry", _SHIPPED_REGISTRY_COPY, "--output", out_path])
check(code == 1, "9: CLI invalid returns 1")
code = adapter.main(["--config", config_path_d])
check(code == 2, "9: CLI without --source returns 2")
check(os.path.isfile(out_path), "9: output file was written by the ready run")
out_path_invalid = os.path.join(TMP, "cli_out_invalid_%03d.json" % next_counter())
adapter.main(["--source", invalid_csv_path, "--config", config_path_d, "--registry", _SHIPPED_REGISTRY_COPY, "--output", out_path_invalid])
check(not os.path.isfile(out_path_invalid), "9: invalid runs never write an evidence file")

# ===========================================================================
# Section 10: artifact hygiene - no claims, no capture, no scene reads
# ===========================================================================

artifact_text = canonical_dumps(ready_artifact).lower()
for token in ("16.6", "33.3"):
    check(token not in artifact_text, "10: artifact must not mention %r" % token)
# Claim terms are banned as claim-bearing keys/values; the validation flag
# names that declare the ban (e.g. noBottleneckClaims) are not claims.
claim_terms = ("bottleneck", "severity", "priority", "recommendation", "optimization", "causal", "attribution", "slowest", "worst")
all_keys = list(adapter._walk_keys(ready_artifact))
check(
    set(ready_artifact["validation"].keys()) == set(adapter.VALIDATION_FLAG_NAMES),
    "10: validation subtree holds exactly the declared flags",
)
for key in all_keys:
    key_lower = str(key).lower()
    in_validation = any(
        key is flag_key
        for flag_key in adapter._walk_keys(ready_artifact["validation"])
    )
    check(
        key_lower not in adapter.ARTIFACT_FORBIDDEN_KEYS
        and (in_validation or not any(term in key_lower for term in claim_terms)),
        "10: no claim-bearing key %r" % key,
    )
value_strings = list(adapter._walk_strings(ready_artifact))
for token in ("bottleneck", "severity", "priority", "recommendation", "optimization", "causalclaim", "actorattribution", "actorname", "slowest", "worst", "p95", "p99", "mean"):
    check(all(token not in text.lower() for text in value_strings), "10: no claim term %r in values" % token)
check(len(canonical_dumps(ready_artifact)) < 100 * 1024, "10: artifact under 100 KB")
check(all("," not in text for text in value_strings), "10: no commas inside artifact strings (token-scan friendly)")
check(all("capture" not in text for text in value_strings), "10: no capture actions recorded")
check(all(token not in text.lower() for token in timing_evidence.FORBIDDEN_SCENE_TOKENS for text in value_strings), "10: no scene tokens in artifact values")
check(ready_artifact["alignmentStatus"] == "unverified", "10: alignment never upgraded")
check(all(m["aggregation"] == "sample" for f in ready_artifact["frames"] for e in f["events"] for m in e["metrics"]), "10: sample-only metrics")
check(ready_artifact["summary"]["gpuTimingAvailable"] is True, "10: availability is evidence, not capability")

# ===========================================================================
# Summary
# ===========================================================================

print("")
print("=== 15.3 Unreal Insights Export Adapter test suite complete ===")
print("checks passed: %d" % _TOTAL[0])
print("adapter sha256:     %s" % sha256_bytes(read_bytes(_ADAPTER_PATH)))
print("config sha256:      %s" % sha256_bytes(read_bytes(_CONFIG_PATH)))
print("test suite sha256:  %s" % sha256_bytes(read_bytes(os.path.abspath(__file__))))
print("temp dir:           %s" % TMP)
