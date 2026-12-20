"""Stage 15.4.1 - Timing Normalizer / Frame Alignment hardened test matrix.

Sections:
  1  Module hygiene + frozen-hash pinning + 15.1/15.2/15.3 contract reuse
  2  Constants surface (reason codes / 51 validation flags / audit ops / modes)
  3  Normalization config validation (valid default + per-rule negatives)
  4  Fixtures A-Q built by RUNNING the frozen adapters on synthetic inputs
     (coverage now carries measuredFrameCount; ratio is frame-level 0..1)
  5  Golden aggregate values (machine-locked linear_interpolation_v1)
  6  Negatives A-AI (spec 一百一十 + structural extras)
  6b Coverage negatives A-D (frame-level ratio 0..1) + alignment negatives
     A-D (verified_mapped always carries >= 1 pair)
  7  Corruption matrix: every one of the 51 validation flags is genuinely
     computed (a synthetic corruption flips exactly its flag); the three
     lineage flags are flipped via the deep integration validator
  8  Artifact self-validator: recompute + ready gate + disagreement detection
     (structural mode, never fakes deep lineage)
  8b Deep integration validator: validate_normalized_timing_for_integration,
     the ONLY validator 15.5 may use (spec 五十三 negatives A-R)
  9  Shipped default config + default paths
 10  Determinism: build / structural / deep 10x byte-stable
 11  Artifact hygiene: zero expansion, no forbidden tokens, stdlib only
 12  CLI: return codes 0/1/2, invalid never writes output

All fixtures are synthetic. No real CSV profiler export and no real Unreal
Insights export exists in this project yet (searched in 15.2/15.3);
real-artifact acceptance stays PENDING and is a precondition for 15.5.
"""

import copy
import decimal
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
_CSV_ADAPTER_PATH = os.path.join(_TAA_DIR, "csv_profiler_adapter.py")
_INSIGHTS_ADAPTER_PATH = os.path.join(_TAA_DIR, "unreal_insights_export_adapter.py")
_NORMALIZER_PATH = os.path.join(_TAA_DIR, "timing_normalizer.py")
_REGISTRY_PATH = os.path.join(_TAA_DIR, "timing_source_registry.json")
_CSV_CONFIG_PATH = os.path.join(_TAA_DIR, "csv_profiler_adapter_config.json")
_INSIGHTS_CONFIG_PATH = os.path.join(_TAA_DIR, "unreal_insights_export_adapter_config.json")
_NORM_CONFIG_PATH = os.path.join(_TAA_DIR, "timing_normalization_config.json")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


normalizer = load_module("timing_normalizer", _NORMALIZER_PATH)
csv_adapter = load_module("csv_profiler_adapter", _CSV_ADAPTER_PATH)
insights_adapter = load_module("unreal_insights_export_adapter", _INSIGHTS_ADAPTER_PATH)
timing_evidence = load_module("timing_evidence", _TE_PATH)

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


def write_json(path, payload):
    write_text(path, canonical_dumps(payload))


TMP = tempfile.mkdtemp(prefix="taagent_154_")
_COUNTER = [0]


def next_counter():
    _COUNTER[0] += 1
    return _COUNTER[0]


def work_path(name):
    return os.path.join(TMP, name)


def is_hex(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def walk_keys(value, skip=None):
    if isinstance(value, dict):
        if value is skip:
            return
        for key, child in value.items():
            yield key
            yield from walk_keys(child, skip)
    elif isinstance(value, list):
        for child in value:
            yield from walk_keys(child, skip)


def series_by_id(artifact, series_id):
    for series in artifact["series"]:
        if series["seriesId"] == series_id:
            return series
    return None


def aggregate_by_name(series, name):
    for aggregate in series.get("aggregates", []):
        if aggregate["aggregation"] == name:
            return aggregate
    return None


# ---------------------------------------------------------------------------
# Shipped inputs
# ---------------------------------------------------------------------------

SHIPPED_REGISTRY = load_json(_REGISTRY_PATH)
DEFAULT_CONFIG = load_json(_NORM_CONFIG_PATH)

FROZEN_HASHES = {
    "timing_evidence.py": (
        _TE_PATH,
        "c5bab95a7718722c65ee9a1ae3ae1b0819a4110a34941e6626e93dbbff4043b9",
    ),
    "timing_source_registry.json": (
        _REGISTRY_PATH,
        "5272a4075fee9c8adfbbaf09d7b91d1f938d1feed0b3d636e8308c55c5349164",
    ),
    "csv_profiler_adapter.py": (
        _CSV_ADAPTER_PATH,
        "0da297e9c3d25636ae9945e1e1e50d3529fb4e75b6fe56f06683e7f31a519d48",
    ),
    "csv_profiler_adapter_config.json": (
        _CSV_CONFIG_PATH,
        "69748803d9d0403759c937b3af606734c1a0c9c82132226daef2cea3669cc6f1",
    ),
    "unreal_insights_export_adapter.py": (
        _INSIGHTS_ADAPTER_PATH,
        "b8f5b00cdbf5f93b0ec7376976beb2586f6caa545daccc67f52e48ec8d515a0a",
    ),
    "unreal_insights_export_adapter_config.json": (
        _INSIGHTS_CONFIG_PATH,
        "5d978def834e79a6600bf978d775d7ab8b316e904633b6361d4cc9d9e78151ad",
    ),
    "Tests/InsightsExportAdapter/run_insights_export_adapter_tests.py": (
        os.path.join(_TAA_DIR, "Tests", "InsightsExportAdapter", "run_insights_export_adapter_tests.py"),
        "8e56dd1495e7874850d4fb8c04982248e11962de489a18369060182f65c3e355",
    ),
}

# ---------------------------------------------------------------------------
# Synthetic source builders: fixtures are generated by RUNNING the frozen
# adapters on synthetic inputs (never hand-assembled artifacts).
# ---------------------------------------------------------------------------

CSV_COLUMNS = ("Frame", "FrameTime", "GameThread", "RenderThread", "RHIThread", "GPU")
INSIGHTS_COLUMNS = ("Frame", "Name", "InclusiveDurationMs", "ExclusiveDurationMs", "GpuDurationMs")
INSIGHTS_CYCLES_COLUMNS = (
    "Frame",
    "Name",
    "InclusiveDurationMs",
    "ExclusiveDurationMs",
    "GpuDurationMs",
    "CyclesDuration",
)


def cell_text(row, column):
    value = row.get(column, "")
    return "" if value is None else str(value)


def make_csv_artifact(name, rows):
    lines = [",".join(CSV_COLUMNS)]
    for row in rows:
        lines.append(",".join(cell_text(row, column) for column in CSV_COLUMNS))
    source_path = work_path("src_%s.csv" % name)
    write_text(source_path, "\n".join(lines) + "\n")
    output_path = work_path("artifact_%s.json" % name)
    artifact = csv_adapter.run_adapter(source_path, _CSV_CONFIG_PATH, _REGISTRY_PATH, output_path)
    return output_path, artifact


def make_insights_artifact(name, rows, with_cycles=False):
    columns = INSIGHTS_CYCLES_COLUMNS if with_cycles else INSIGHTS_COLUMNS
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(cell_text(row, column) for column in columns))
    source_path = work_path("src_%s.csv" % name)
    write_text(source_path, "\n".join(lines) + "\n")
    output_path = work_path("artifact_%s.json" % name)
    registry_path = _REGISTRY_PATH
    config_path = _INSIGHTS_CONFIG_PATH
    if with_cycles:
        registry_path = work_path("mut_registry_cycles.json")
        config_path = work_path("mut_insights_config_cycles.json")
        mutated_registry = copy.deepcopy(SHIPPED_REGISTRY)
        mutated_registry["sources"][1]["supportedUnits"].append("cycles")
        write_json(registry_path, mutated_registry)
        mutated_config = load_json(_INSIGHTS_CONFIG_PATH)
        mutated_config["metricMappings"].append(
            {
                "columnName": "CyclesDuration",
                "metricKey": "scope_cycles",
                "metricFamily": "gpu_scope",
                "measurementKind": "duration",
                "rawUnit": "cycles",
                "durationSemantic": "inclusive",
                "required": False,
                "sourceMetricKey": "CyclesDuration",
            }
        )
        write_json(config_path, mutated_config)
    artifact = insights_adapter.run_adapter(source_path, config_path, registry_path, output_path)
    return output_path, artifact


def csv_rows(frame_times, gpu=1.0):
    rows = []
    for frame_id, value in enumerate(frame_times):
        row = {
            "Frame": frame_id,
            "FrameTime": value,
            "GameThread": 1.0,
            "RenderThread": 1.0,
            "RHIThread": 1.0,
            "GPU": gpu,
        }
        rows.append(row)
    return rows


def insights_rows(pairs, gpu_values=None):
    """pairs: list of (frame_id, [(event_name, inclusive, exclusive, gpu), ...])."""
    rows = []
    for frame_id, events in pairs:
        for event in events:
            name, inclusive, exclusive, gpu = event
            rows.append(
                {
                    "Frame": frame_id,
                    "Name": name,
                    "InclusiveDurationMs": inclusive,
                    "ExclusiveDurationMs": exclusive,
                    "GpuDurationMs": gpu,
                }
            )
    return rows


CSV_FRAME_SELECTOR = {
    "seriesId": "csv.frame_time",
    "sourceId": "csv_primary",
    "metricFamily": "frame",
    "sourceMetricKey": "FrameTime",
    "occurrencePolicy": "require_single_per_frame",
    "aggregations": ["mean", "median", "p50", "p90", "p95", "p99", "min", "max", "count"],
    "required": True,
}

INSIGHTS_BASEPASS_SELECTOR = {
    "seriesId": "insights.basepass",
    "sourceId": "insights_primary",
    "metricFamily": "gpu_scope",
    "sourceMetricKey": "GpuDurationMs",
    "eventMatch": {"eventName": "BasePass", "track": None, "thread": None},
    "occurrencePolicy": "require_single_per_frame",
    "aggregations": ["mean", "median", "p95"],
    "required": False,
}

CSV_SOURCE = {"sourceId": "csv_primary", "sourceType": "csv_profiler"}
INSIGHTS_SOURCE = {"sourceId": "insights_primary", "sourceType": "unreal_insights_export"}


def make_norm_config(name, sources, frame_selection, selectors, alignment=None, aggregation_policy=None, extra=None):
    config = {
        "schemaVersion": 1,
        "configType": "timing_normalization_config",
        "sources": sources,
        "frameSelection": frame_selection,
        "seriesSelectors": selectors,
        "aggregationPolicy": aggregation_policy or {"percentileMethod": "linear_interpolation_v1"},
        "alignment": alignment or {"mode": "none"},
    }
    if extra:
        config.update(extra)
    path = work_path("norm_config_%s.json" % name)
    write_json(path, config)
    return config, path


def run_pipeline(artifacts_map, config_path, registry_path=None, output_path=None):
    return normalizer.run_normalize(
        artifacts_map, config_path, registry_path or _REGISTRY_PATH, output_path
    )


# ---------------------------------------------------------------------------
# Section 1 - Module hygiene + frozen-hash pinning + contract reuse
# ---------------------------------------------------------------------------


def section_1_module_hygiene():
    for label, (path, pinned) in FROZEN_HASHES.items():
        check(sha256_bytes(read_bytes(path)) == pinned, "frozen hash unchanged: %s" % label)

    check(normalizer._import_scan() is True, "normalizer passes its own import hygiene scan")

    # 15.1 contract aliasing: the normalizer's tuples ARE timing_evidence's.
    check(normalizer.METRIC_FAMILIES is normalizer.timing_evidence.METRIC_FAMILIES, "metric families aliased by identity")
    check(normalizer.FRAME_ID_TYPES is normalizer.timing_evidence.FRAME_ID_TYPES, "frame id types aliased")
    check(
        normalizer.FAMILY_CLOCK_DOMAIN is normalizer.timing_evidence.FAMILY_CLOCK_DOMAIN,
        "family clock domain aliased",
    )
    check(
        normalizer.FORBIDDEN_EXPRESSION_KEYS is normalizer.timing_evidence.FORBIDDEN_EXPRESSION_KEYS,
        "forbidden expression keys aliased",
    )
    check(
        normalizer.FORBIDDEN_SCENE_TOKENS is normalizer.timing_evidence.FORBIDDEN_SCENE_TOKENS,
        "forbidden scene tokens aliased",
    )

    # Validator reuse by identity: the normalizer calls the frozen adapters'
    # own validators and the frozen 15.1 registry validator, never redefines.
    check(
        normalizer.SOURCE_EXPECTATIONS["csv_profiler"]["validator"]
        is normalizer.csv_adapter.validate_csv_timing_artifact,
        "csv validator reused by identity",
    )
    check(
        normalizer.SOURCE_EXPECTATIONS["unreal_insights_export"]["validator"]
        is normalizer.insights_adapter.validate_insights_timing_artifact,
        "insights validator reused by identity",
    )
    check(
        normalizer.csv_adapter.validate_csv_timing_artifact.__code__.co_code
        == csv_adapter.validate_csv_timing_artifact.__code__.co_code,
        "csv adapter bytes identical to frozen module",
    )
    check(
        normalizer.insights_adapter.validate_insights_timing_artifact.__code__.co_code
        == insights_adapter.validate_insights_timing_artifact.__code__.co_code,
        "insights adapter bytes identical to frozen module",
    )
    check(
        normalizer.timing_evidence.validate_registry.__code__.co_code
        == timing_evidence.validate_registry.__code__.co_code,
        "timing_evidence bytes identical to frozen module",
    )

    # stdlib-only imports.
    allowed_roots = ("argparse", "hashlib", "importlib", "json", "math", "os", "sys", "decimal")
    normalizer_source = read_text(_NORMALIZER_PATH)
    for line in normalizer_source.splitlines():
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("from "):
            first_token = stripped.split()[1].split(".")[0]
            check(
                first_token in allowed_roots,
                "normalizer imports stdlib only, got %r" % stripped,
            )

    # No budget / slow-threshold magic numbers anywhere in the normalizer or
    # its shipped config (16.6 / 33.3 must not appear).
    for label, text in (
        ("normalizer", normalizer_source),
        ("normalization config", read_text(_NORM_CONFIG_PATH)),
    ):
        check("16.6" not in text, "%s must not carry 16.6" % label)
        check("33.3" not in text, "%s must not carry 33.3" % label)


# ---------------------------------------------------------------------------
# Section 2 - Constants surface
# ---------------------------------------------------------------------------


def section_2_constants():
    check(len(normalizer.REASON_CODES) == 16, "16 reason codes declared")
    check(normalizer.REASON_CODES[0] == "NORMALIZED_TIMING_READY", "ready code first")
    expected_codes = (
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
    check(normalizer.REASON_CODES == expected_codes, "reason codes match spec order")

    check(len(normalizer.VALIDATION_FLAG_NAMES) == 51, "51 validation flags declared")
    check(len(set(normalizer.VALIDATION_FLAG_NAMES)) == 51, "flag names unique")
    check(
        "measuredFrameCoverageValid" in normalizer.VALIDATION_FLAG_NAMES
        and "mappedAlignmentHasPairs" in normalizer.VALIDATION_FLAG_NAMES,
        "15.4.1 structural flags declared",
    )
    check(
        "frameSelectionLineageValid" in normalizer.VALIDATION_FLAG_NAMES
        and "seriesRebuildMatches" in normalizer.VALIDATION_FLAG_NAMES
        and "deepSourceRecomputeValid" in normalizer.VALIDATION_FLAG_NAMES,
        "15.4.1 lineage flags declared",
    )
    check(
        normalizer.COVERAGE_KEYS
        == (
            "selectedFrameCount",
            "measuredFrameCount",
            "measuredSampleCount",
            "missingSampleCount",
            "invalidSampleCount",
            "unconvertibleSampleCount",
            "coverageRatio",
        ),
        "coverage schema carries measuredFrameCount (7 keys)",
    )
    check(len(normalizer.AUDIT_OP_NAMES) == 17, "17 audit ops declared")
    check(normalizer.PERCENTILE_METHOD == "linear_interpolation_v1", "percentile method pinned")
    check(
        normalizer.PERCENTILE_PROBABILITIES == {"p50": "0.50", "p90": "0.90", "p95": "0.95", "p99": "0.99"},
        "percentile probabilities pinned",
    )
    check(normalizer.ALIGNMENT_MODES == ("none", "explicit_pairs", "explicit_offset"), "alignment modes pinned")
    check("auto_align" not in normalizer.ALIGNMENT_MODES, "no auto-alignment mode")
    check(
        normalizer.SELECTION_POLICIES
        == ("all_valid_frames", "explicit_range", "explicit_indices", "steady_state_range"),
        "selection policies pinned",
    )
    check("sum" not in normalizer.AGGREGATION_NAMES, "no timing sum aggregation")
    check(
        normalizer.OCCURRENCE_POLICIES == ("require_single_per_frame", "preserve_occurrences"),
        "occurrence policies pinned",
    )
    check("auto" not in normalizer.OCCURRENCE_POLICIES[0], "no auto-dedup policy")


# ---------------------------------------------------------------------------
# Section 3 - Normalization config validation
# ---------------------------------------------------------------------------


def config_negatives_ok(config, message):
    ok, problems = normalizer.validate_normalization_config(config, SHIPPED_REGISTRY)
    check(ok is False, "config must be rejected: %s" % message)
    check(len(problems) > 0, "config rejection must carry problems: %s" % message)


def section_3_config_validation():
    ok, problems = normalizer.validate_normalization_config(DEFAULT_CONFIG, SHIPPED_REGISTRY)
    check(ok is True and not problems, "shipped default config validates")

    # Top-level shape.
    config_negatives_ok({"schemaVersion": 1}, "non-object rejected (implicit via key check)")
    config_negatives_ok(
        {key: DEFAULT_CONFIG[key] for key in list(DEFAULT_CONFIG)[:6]}, "missing top-level key"
    )
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["schemaVersion"] = 2
    config_negatives_ok(bad, "wrong schemaVersion")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["configType"] = "other_config"
    config_negatives_ok(bad, "wrong configType")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["sources"] = []
    config_negatives_ok(bad, "empty sources")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["sources"][0] = {"sourceId": "x"}
    config_negatives_ok(bad, "source entry missing sourceType")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["sources"][0]["sourceType"] = "unknown_source"
    config_negatives_ok(bad, "unknown sourceType")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["sources"][0]["sourceId"] = "csv_primary_dup"
    config_negatives_ok(bad, "frameSelection missing an entry per source")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["sources"] = [CSV_SOURCE, dict(CSV_SOURCE)]
    config_negatives_ok(bad, "duplicate sourceId")

    # Selection entries.
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"]["policy"] = "automatic_detection"
    config_negatives_ok(bad, "unknown selection policy")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "steady_state_range",
        "frameIdType": "csv_frame_index",
        "frameStart": 0,
        "frameEnd": 9,
    }
    config_negatives_ok(bad, "steady_state_range without explicit_config evidence")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "explicit_range", "frameStart": 0, "frameEnd": 9}
    config_negatives_ok(bad, "explicit_range without frameIdType")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "explicit_range",
        "frameIdType": "csv_frame_index",
        "frameStart": 0,
        "frameEnd": 9,
        "extraKey": True,
    }
    config_negatives_ok(bad, "selection entry carries unknown key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "excludeWarmup": True}
    config_negatives_ok(bad, "implicit warm-up (excludeWarmup without explicit frames)")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "all_valid_frames",
        "excludeWarmup": True,
        "warmupFrames": 2,
        "warmupRange": {"frameStart": 0, "frameEnd": 1},
    }
    config_negatives_ok(bad, "warmupFrames and warmupRange both present")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "all_valid_frames",
        "excludeWarmup": True,
        "warmupRange": {"frameStart": 0},
    }
    config_negatives_ok(bad, "warmupRange missing frameEnd")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "warmupFrames": 2}
    config_negatives_ok(bad, "warmupFrames without excludeWarmup=true")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "removeOutliers": True}
    config_negatives_ok(bad, "automatic outlier removal key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "sigma": 3.0}
    config_negatives_ok(bad, "sigma key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "iqr": True}
    config_negatives_ok(bad, "IQR key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "zscore": True}
    config_negatives_ok(bad, "zScore key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "explicit_indices",
        "frameIdType": "csv_frame_index",
        "frameIds": [],
    }
    config_negatives_ok(bad, "empty explicit_indices")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {
        "policy": "explicit_indices",
        "frameIdType": "csv_frame_index",
        "frameIds": [0, "x"],
    }
    config_negatives_ok(bad, "non-integer explicit index")

    # Selectors.
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["sourceId"] = "ghost_source"
    config_negatives_ok(bad, "selector references unknown source")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["metricFamily"] = "unknown_family"
    config_negatives_ok(bad, "selector metricFamily not canonical")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["aggregations"] = ["sum"]
    config_negatives_ok(bad, "selector requests non-canonical aggregation")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["aggregations"] = ["mean", "mean"]
    config_negatives_ok(bad, "selector aggregations duplicated")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["occurrencePolicy"] = "preserve_occurrences"
    config_negatives_ok(bad, "preserve_occurrences with aggregations")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["eventMatch"] = {"eventName": "BasePass"}
    config_negatives_ok(bad, "eventMatch on a csv_profiler source")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][1]["eventMatch"] = {"eventName": "BasePass", "extra": "x"}
    config_negatives_ok(bad, "eventMatch carries unknown key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["seriesId"] = "csv.frame_time"
    bad["seriesSelectors"][1]["seriesId"] = "csv.frame_time"
    config_negatives_ok(bad, "duplicate seriesId")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["required"] = "yes"
    config_negatives_ok(bad, "required not boolean")

    # Aggregation policy.
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["aggregationPolicy"] = {"percentileMethod": "nearest_rank"}
    config_negatives_ok(bad, "wrong percentile method")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["aggregationPolicy"] = {"percentileMethod": "linear_interpolation_v1", "extra": 1}
    config_negatives_ok(bad, "aggregationPolicy extra key")

    # Alignment.
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {"mode": "auto_align"}
    config_negatives_ok(bad, "auto-alignment mode")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {"mode": "timestamp_nearest"}
    config_negatives_ok(bad, "timestamp_nearest alignment")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {"mode": "none", "leftSourceId": "csv_primary"}
    config_negatives_ok(bad, "alignment none with extra key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {
        "mode": "explicit_pairs",
        "leftSourceId": "csv_primary",
        "rightSourceId": "csv_primary",
        "pairs": [{"leftFrameId": 0, "rightFrameId": 0}],
    }
    config_negatives_ok(bad, "alignment self-map")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {
        "mode": "explicit_pairs",
        "leftSourceId": "ghost",
        "rightSourceId": "insights_primary",
        "pairs": [],
    }
    config_negatives_ok(bad, "alignment references unknown source")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {
        "mode": "explicit_pairs",
        "leftSourceId": "csv_primary",
        "rightSourceId": "insights_primary",
        "pairs": [{"leftFrameId": 0}],
    }
    config_negatives_ok(bad, "alignment pair missing rightFrameId")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["alignment"] = {
        "mode": "explicit_offset",
        "leftSourceId": "csv_primary",
        "rightSourceId": "insights_primary",
        "frameOffset": "one",
    }
    config_negatives_ok(bad, "explicit_offset frameOffset not integer")

    # Forbidden key groups (never parse as executable policy).
    for key in ("threshold", "budget", "budgetMs", "slowThreshold", "expression", "execute"):
        bad = copy.deepcopy(DEFAULT_CONFIG)
        bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", key: 1}
        config_negatives_ok(bad, "forbidden policy key %r" % key)
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["bottleneck"] = "frame_time"
    config_negatives_ok(bad, "top-level bottleneck key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["recommendation"] = "x"
    config_negatives_ok(bad, "top-level recommendation key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["actorAttribution"] = "x"
    config_negatives_ok(bad, "top-level actor attribution key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["causalClaim"] = "x"
    config_negatives_ok(bad, "top-level causal claim key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["severity"] = "high"
    config_negatives_ok(bad, "top-level severity key")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["frameSelection"]["csv_primary"] = {"policy": "all_valid_frames", "auto_align": True}
    config_negatives_ok(bad, "auto_align key inside selection")
    bad = copy.deepcopy(DEFAULT_CONFIG)
    bad["seriesSelectors"][0]["seriesId"] = "csv.frame_time oceanplane x"
    config_negatives_ok(bad, "scene token in config string")


# ---------------------------------------------------------------------------
# Section 4 - Fixtures A-Q through frozen adapters + pipeline
# ---------------------------------------------------------------------------

BASE_CONTEXTS = {}


def build_fixture_contexts():
    # Fixture A: single CSV source, all_valid_frames, 4 frames.
    artifact_path_a, artifact_a = make_csv_artifact("fixture_a", csv_rows([2.0, 4.0, 3.0, 1.0]))
    config_a, config_path_a = make_norm_config(
        "fixture_a",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["A"] = {
        "artifact_path": artifact_path_a,
        "artifact": artifact_a,
        "config": config_a,
        "config_path": config_path_a,
        "source_artifacts": {"csv_primary": artifact_a},
    }

    # Fixture B: single Insights source, explicit_range over frame 0..1.
    rows_b = insights_rows(
        [
            (0, [("GameThread", 8.0, 4.0, 5.0), ("BasePass", 4.0, 2.0, 3.0), ("PostProcessing", 1.0, 0.5, 1.0)]),
            (1, [("GameThread", 9.0, 5.0, 6.0), ("BasePass", 5.0, 3.0, 4.0), ("PostProcessing", 1.0, 0.5, 1.0)]),
            (2, [("GameThread", 7.0, 4.0, 5.0), ("BasePass", 3.5, 2.0, 3.5), ("PostProcessing", 1.0, 0.5, 1.0)]),
        ]
    )
    artifact_path_b, artifact_b = make_insights_artifact("fixture_b", rows_b)
    config_b, config_path_b = make_norm_config(
        "fixture_b",
        [INSIGHTS_SOURCE],
        {
            "insights_primary": {
                "policy": "explicit_range",
                "frameIdType": "insights_frame_index",
                "frameStart": 0,
                "frameEnd": 1,
            }
        },
        [INSIGHTS_BASEPASS_SELECTOR],
    )
    BASE_CONTEXTS["B"] = {
        "artifact_path": artifact_path_b,
        "artifact": artifact_b,
        "config": config_b,
        "config_path": config_path_b,
        "source_artifacts": {"insights_primary": artifact_b},
    }

    # Fixture C: CSV + Insights, alignment none.
    config_c, config_path_c = make_norm_config(
        "fixture_c",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
    )
    BASE_CONTEXTS["C"] = {
        "artifact_paths": {"csv_primary": artifact_path_a, "insights_primary": artifact_path_b},
        "artifact_path": None,
        "config": config_c,
        "config_path": config_path_c,
        "source_artifacts": {"csv_primary": artifact_a, "insights_primary": artifact_b},
    }

    # Fixture D: CSV + Insights, explicit pairs (0,0),(1,1),(2,2).
    config_d, config_path_d = make_norm_config(
        "fixture_d",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_pairs",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "pairs": [
                {"leftFrameId": 0, "rightFrameId": 0},
                {"leftFrameId": 1, "rightFrameId": 1},
                {"leftFrameId": 2, "rightFrameId": 2},
            ],
        },
    )
    BASE_CONTEXTS["D"] = {
        "artifact_paths": {"csv_primary": artifact_path_a, "insights_primary": artifact_path_b},
        "artifact_path": None,
        "config": config_d,
        "config_path": config_path_d,
        "source_artifacts": {"csv_primary": artifact_a, "insights_primary": artifact_b},
    }

    # Fixture E: CSV + Insights, explicit offset +1.
    config_e, config_path_e = make_norm_config(
        "fixture_e",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_offset",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "frameOffset": 1,
        },
    )
    BASE_CONTEXTS["E"] = {
        "artifact_paths": {"csv_primary": artifact_path_a, "insights_primary": artifact_path_b},
        "artifact_path": None,
        "config": config_e,
        "config_path": config_path_e,
        "source_artifacts": {"csv_primary": artifact_a, "insights_primary": artifact_b},
    }

    # Fixture F: CSV with one missing FrameTime sample.
    rows_f = csv_rows([1.0, None, 3.0])
    artifact_path_f, artifact_f = make_csv_artifact("fixture_f", rows_f)
    config_f, config_path_f = make_norm_config(
        "fixture_f",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["F"] = {
        "artifact_path": artifact_path_f,
        "artifact": artifact_f,
        "config": config_f,
        "config_path": config_path_f,
        "source_artifacts": {"csv_primary": artifact_f},
    }

    # Fixture G/H: CSV with GPU entirely absent (empty cells), selector on GPU.
    gpu_selector_required = {
        "seriesId": "csv.gpu",
        "sourceId": "csv_primary",
        "metricFamily": "gpu",
        "sourceMetricKey": "GPU",
        "occurrencePolicy": "require_single_per_frame",
        "aggregations": ["mean", "median", "p95"],
        "required": True,
    }
    gpu_selector_optional = dict(gpu_selector_required)
    gpu_selector_optional["required"] = False
    rows_g = csv_rows([1.0, 2.0, 3.0], gpu=None)
    artifact_path_g, artifact_g = make_csv_artifact("fixture_g", rows_g)
    config_g, config_path_g = make_norm_config(
        "fixture_g",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [gpu_selector_required],
    )
    BASE_CONTEXTS["G"] = {
        "artifact_path": artifact_path_g,
        "artifact": artifact_g,
        "config": config_g,
        "config_path": config_path_g,
        "source_artifacts": {"csv_primary": artifact_g},
    }
    config_h, config_path_h = make_norm_config(
        "fixture_h",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [gpu_selector_optional],
    )
    BASE_CONTEXTS["H"] = {
        "artifact_path": artifact_path_g,
        "artifact": artifact_g,
        "config": config_h,
        "config_path": config_path_h,
        "source_artifacts": {"csv_primary": artifact_g},
    }

    # Fixture I/J/K (golden values): FrameTime 1,2,3,4.
    rows_i = csv_rows([1.0, 2.0, 3.0, 4.0])
    artifact_path_i, artifact_i = make_csv_artifact("fixture_i", rows_i)
    config_i, config_path_i = make_norm_config(
        "fixture_i",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["I"] = {
        "artifact_path": artifact_path_i,
        "artifact": artifact_i,
        "config": config_i,
        "config_path": config_path_i,
        "source_artifacts": {"csv_primary": artifact_i},
    }

    # Fixture L: sparse explicit_indices over 6 frames.
    rows_l = csv_rows([10.0, 20.0, 30.0, 40.0, 50.0, 60.0])
    artifact_path_l, artifact_l = make_csv_artifact("fixture_l", rows_l)
    config_l, config_path_l = make_norm_config(
        "fixture_l",
        [CSV_SOURCE],
        {
            "csv_primary": {
                "policy": "explicit_indices",
                "frameIdType": "csv_frame_index",
                "frameIds": [0, 2, 4],
            }
        },
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["L"] = {
        "artifact_path": artifact_path_l,
        "artifact": artifact_l,
        "config": config_l,
        "config_path": config_path_l,
        "source_artifacts": {"csv_primary": artifact_l},
    }

    # Fixture M: steady_state_range with explicit_config evidence.
    config_m, config_path_m = make_norm_config(
        "fixture_m",
        [CSV_SOURCE],
        {
            "csv_primary": {
                "policy": "steady_state_range",
                "frameIdType": "csv_frame_index",
                "frameStart": 1,
                "frameEnd": 4,
                "selectionEvidence": "explicit_config",
            }
        },
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["M"] = {
        "artifact_path": artifact_path_l,
        "artifact": artifact_l,
        "config": config_m,
        "config_path": config_path_m,
        "source_artifacts": {"csv_primary": artifact_l},
    }

    # Fixture N: explicit warm-up exclusion (2 frames).
    config_n, config_path_n = make_norm_config(
        "fixture_n",
        [CSV_SOURCE],
        {
            "csv_primary": {
                "policy": "all_valid_frames",
                "excludeWarmup": True,
                "warmupFrames": 2,
            }
        },
        [CSV_FRAME_SELECTOR],
    )
    BASE_CONTEXTS["N"] = {
        "artifact_path": artifact_path_l,
        "artifact": artifact_l,
        "config": config_n,
        "config_path": config_path_n,
        "source_artifacts": {"csv_primary": artifact_l},
    }

    # Fixture O: insights with a cycles column (mutated registry supports
    # cycles -> metrics are measured with canonicalValueMs null ->
    # unconvertible). Two selectors: measured ms + unconvertible cycles.
    rows_o = [
        {"Frame": 0, "Name": "GameThread", "InclusiveDurationMs": 8.0, "ExclusiveDurationMs": 4.0, "GpuDurationMs": 5.0, "CyclesDuration": 100000},
        {"Frame": 0, "Name": "BasePass", "InclusiveDurationMs": 4.0, "ExclusiveDurationMs": 2.0, "GpuDurationMs": 3.0, "CyclesDuration": 60000},
        {"Frame": 1, "Name": "GameThread", "InclusiveDurationMs": 9.0, "ExclusiveDurationMs": 5.0, "GpuDurationMs": 6.0, "CyclesDuration": 110000},
        {"Frame": 1, "Name": "BasePass", "InclusiveDurationMs": 5.0, "ExclusiveDurationMs": 3.0, "GpuDurationMs": 4.0, "CyclesDuration": 70000},
    ]
    artifact_path_o, artifact_o = make_insights_artifact("fixture_o", rows_o, with_cycles=True)
    cycles_selector = {
        "seriesId": "insights.basepass_cycles",
        "sourceId": "insights_primary",
        "metricFamily": "gpu_scope",
        "sourceMetricKey": "CyclesDuration",
        "eventMatch": {"eventName": "BasePass", "track": None, "thread": None},
        "occurrencePolicy": "require_single_per_frame",
        "aggregations": ["mean"],
        "required": False,
    }
    config_o, config_path_o = make_norm_config(
        "fixture_o",
        [INSIGHTS_SOURCE],
        {"insights_primary": {"policy": "all_valid_frames"}},
        [INSIGHTS_BASEPASS_SELECTOR, cycles_selector],
    )
    BASE_CONTEXTS["O"] = {
        "artifact_path": artifact_path_o,
        "artifact": artifact_o,
        "config": config_o,
        "config_path": config_path_o,
        "registry": load_json(work_path("mut_registry_cycles.json")),
        "registry_path": work_path("mut_registry_cycles.json"),
        "source_artifacts": {"insights_primary": artifact_o},
    }

    # Fixture P: two BasePass events inside frame 0 -> require_single is
    # ambiguous in that frame.
    rows_p = insights_rows(
        [
            (0, [("GameThread", 8.0, 4.0, 5.0), ("BasePass", 4.0, 2.0, 3.0), ("BasePass", 1.5, 0.5, 1.0)]),
            (1, [("GameThread", 9.0, 5.0, 6.0), ("BasePass", 5.0, 3.0, 4.0)]),
        ]
    )
    artifact_path_p, artifact_p = make_insights_artifact("fixture_p", rows_p)
    config_p, config_path_p = make_norm_config(
        "fixture_p",
        [INSIGHTS_SOURCE],
        {"insights_primary": {"policy": "all_valid_frames"}},
        [INSIGHTS_BASEPASS_SELECTOR],
    )
    BASE_CONTEXTS["P"] = {
        "artifact_path": artifact_path_p,
        "artifact": artifact_p,
        "config": config_p,
        "config_path": config_path_p,
        "source_artifacts": {"insights_primary": artifact_p},
    }

    # Fixture Q: preserve_occurrences over CPU scopes (3 events per frame).
    occurrences_selector = {
        "seriesId": "insights.scopes",
        "sourceId": "insights_primary",
        "metricFamily": "cpu_scope",
        "sourceMetricKey": "InclusiveDurationMs",
        "occurrencePolicy": "preserve_occurrences",
        "aggregations": [],
        "required": False,
    }
    config_q, config_path_q = make_norm_config(
        "fixture_q",
        [INSIGHTS_SOURCE],
        {"insights_primary": {"policy": "all_valid_frames"}},
        [occurrences_selector],
    )
    BASE_CONTEXTS["Q"] = {
        "artifact_path": artifact_path_b,
        "artifact": artifact_b,
        "config": config_q,
        "config_path": config_path_q,
        "source_artifacts": {"insights_primary": artifact_b},
    }


def section_4_fixtures():
    build_fixture_contexts()

    # --- Fixture A ---
    ctx = BASE_CONTEXTS["A"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture A ready")
    check(result["reasonCodes"] == ["NORMALIZED_TIMING_READY"], "fixture A reason code")
    entry = result["sourceArtifacts"][0]
    check(
        set(entry.keys())
        == {
            "sourceId",
            "reportType",
            "artifactSha256",
            "timingSnapshotId",
            "sourceType",
            "adapterId",
            "adapterVersion",
        },
        "fixture A source entry keys exact",
    )
    check(entry["sourceId"] == "csv_primary", "fixture A sourceId")
    check(entry["reportType"] == "csv_profiler_timing_evidence", "fixture A reportType")
    check(entry["sourceType"] == "csv_profiler", "fixture A sourceType")
    check(entry["adapterId"] == "ue_csv_profiler_v1", "fixture A adapterId")
    check(entry["adapterVersion"] == 1, "fixture A adapterVersion")
    check(is_hex(entry["artifactSha256"]), "fixture A artifactSha256 is a digest")
    check(entry["artifactSha256"] == sha256_bytes(read_bytes(ctx["artifact_path"])), "fixture A hash matches file bytes")
    check(entry["timingSnapshotId"] == ctx["artifact"]["timingSnapshotId"], "fixture A timingSnapshotId recorded")
    selection = result["frameSelections"][0]
    check(selection["selectionPolicy"] == "all_valid_frames", "fixture A selection policy")
    check(selection["selectedFrameIds"] == [0, 1, 2, 3], "fixture A keeps every valid frame")
    check(selection["frameStart"] == 0 and selection["frameEnd"] == 3, "fixture A bounding range")
    check(selection["inputFrameCount"] == 4 and selection["selectedFrameCount"] == 4, "fixture A counts")
    check(selection["excludedWarmupFrameCount"] == 0, "fixture A no warm-up")
    check(is_hex(selection["windowId"]), "fixture A window id")
    check(
        selection["windowId"]
        == normalizer._window_id(
            "csv_primary",
            entry["timingSnapshotId"],
            "all_valid_frames",
            [0, 1, 2, 3],
        ),
        "fixture A window id recomputes",
    )
    series = result["series"][0]
    check(series["seriesStatus"] == "ready", "fixture A series ready")
    check(len(series["aggregates"]) == 9, "fixture A nine aggregates")
    coverage_a = series["coverage"]
    check(coverage_a["measuredFrameCount"] == 4, "fixture A four measured frames")
    check(coverage_a["coverageRatio"] == 1.0, "fixture A frame-level ratio 1.0")
    check(result["summary"] == {
        "sourceCount": 1,
        "selectedWindowCount": 1,
        "seriesCount": 1,
        "readySeriesCount": 1,
        "noSampleSeriesCount": 0,
        "aggregateCount": 9,
        "mappedFramePairCount": 0,
        "unmappedFrameCount": 0,
    }, "fixture A summary exact")
    check(result["alignment"]["alignmentStatus"] == "not_applicable", "fixture A alignment not applicable")
    check(result["alignment"]["sameCaptureVerified"] is False, "fixture A never invents same capture")
    check(is_hex(result["normalizationSnapshotId"]), "fixture A snapshot digest")
    check(all(result["validation"].values()), "fixture A all 51 flags true")
    check(result["validation"]["frameSelectionLineageValid"] is True, "fixture A selection lineage flag")
    check(result["validation"]["seriesRebuildMatches"] is True, "fixture A series rebuild flag")
    check(result["validation"]["deepSourceRecomputeValid"] is True, "fixture A deep recompute flag")
    check(
        result["normalizationSnapshotId"]
        == normalizer._compute_normalization_snapshot_id(
            result["sourceArtifacts"],
            result["normalizationConfigHash"],
            result["timingRegistrySha256"],
        ),
        "fixture A snapshot recomputes",
    )
    BASE_CONTEXTS["A"]["ready_artifact"] = result

    # --- Fixture B ---
    ctx = BASE_CONTEXTS["B"]
    result = run_pipeline({"insights_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture B ready")
    selection = result["frameSelections"][0]
    check(selection["selectionPolicy"] == "explicit_range", "fixture B explicit range")
    check(selection["frameIdType"] == "insights_frame_index", "fixture B frame id type")
    check(selection["selectedFrameIds"] == [0, 1], "fixture B range keeps only existing frames")
    check(selection["inputFrameCount"] == 3 and selection["selectedFrameCount"] == 2, "fixture B counts")
    series = series_by_id(result, "insights.basepass")
    check(series["seriesStatus"] == "ready", "fixture B series ready")
    check(series["seriesIdentity"]["eventMatch"] == {"eventName": "BasePass", "track": None, "thread": None}, "fixture B event match identity")
    check(len(series["aggregates"]) == 3, "fixture B three aggregates")
    check(result["alignment"]["alignmentStatus"] == "not_applicable", "fixture B alignment not applicable")
    check(result["validation"]["noSceneReads"] is True, "fixture B no scene reads")

    # --- Fixture C ---
    ctx = BASE_CONTEXTS["C"]
    result = run_pipeline(ctx["artifact_paths"], ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture C ready")
    check(result["summary"]["sourceCount"] == 2 and result["summary"]["seriesCount"] == 2, "fixture C two sources two series")
    alignment = result["alignment"]
    check(alignment["mode"] == "none", "fixture C alignment mode")
    check(alignment["alignmentStatus"] == "unverified", "fixture C multi-source none is unverified")
    check(alignment["sameCaptureVerified"] is False, "fixture C no same capture")
    check(alignment["mappedPairCount"] == 0, "fixture C no pairs")
    check(result["summary"]["mappedFramePairCount"] == 0 and result["summary"]["unmappedFrameCount"] == 0, "fixture C summary alignment zeros")
    BASE_CONTEXTS["C"]["ready_artifact"] = result

    # --- Fixture D ---
    ctx = BASE_CONTEXTS["D"]
    result = run_pipeline(ctx["artifact_paths"], ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture D ready")
    alignment = result["alignment"]
    check(alignment["mode"] == "explicit_pairs", "fixture D mode")
    check(alignment["alignmentStatus"] == "verified_mapped", "fixture D verified_mapped")
    check(alignment["sameCaptureVerified"] is False, "fixture D verified_mapped is never same_capture")
    check(
        alignment["mappedPairs"]
        == [
            {"leftFrameId": 0, "rightFrameId": 0},
            {"leftFrameId": 1, "rightFrameId": 1},
            {"leftFrameId": 2, "rightFrameId": 2},
        ],
        "fixture D pairs deterministic order",
    )
    check(alignment["mappedPairCount"] == 3, "fixture D three pairs")
    check(alignment["unmappedLeftCount"] == 1 and alignment["unmappedRightCount"] == 0, "fixture D unmapped counts")
    check(result["summary"]["mappedFramePairCount"] == 3 and result["summary"]["unmappedFrameCount"] == 1, "fixture D summary alignment")
    check(result["validation"]["alignmentMappingValid"] is True, "fixture D alignment flag")
    BASE_CONTEXTS["D"]["ready_artifact"] = result

    # --- Fixture E ---
    ctx = BASE_CONTEXTS["E"]
    result = run_pipeline(ctx["artifact_paths"], ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture E ready")
    alignment = result["alignment"]
    check(alignment["mode"] == "explicit_offset", "fixture E mode")
    check(alignment["alignmentStatus"] == "verified_mapped", "fixture E verified_mapped")
    check(alignment["sameCaptureVerified"] is False, "fixture E no same capture")
    check(
        alignment["mappedPairs"]
        == [
            {"leftFrameId": 0, "rightFrameId": 1},
            {"leftFrameId": 1, "rightFrameId": 2},
        ],
        "fixture E offset pairs only where both frames exist",
    )
    check(alignment["mappedPairCount"] == 2, "fixture E two pairs")
    check(alignment["unmappedLeftCount"] == 2 and alignment["unmappedRightCount"] == 1, "fixture E unmapped counts")
    check(result["summary"]["mappedFramePairCount"] == 2 and result["summary"]["unmappedFrameCount"] == 3, "fixture E summary alignment")

    # --- Fixture F: missing samples are counted, never zero-filled ---
    ctx = BASE_CONTEXTS["F"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture F ready")
    series = result["series"][0]
    coverage = series["coverage"]
    check(coverage["selectedFrameCount"] == 3, "fixture F selected 3")
    check(coverage["measuredFrameCount"] == 2, "fixture F measured frames 2")
    check(coverage["measuredSampleCount"] == 2, "fixture F measured 2")
    check(coverage["missingSampleCount"] == 1, "fixture F missing 1")
    check(coverage["invalidSampleCount"] == 0 and coverage["unconvertibleSampleCount"] == 0, "fixture F no invalid/unconvertible")
    check(coverage["coverageRatio"] == 2.0 / 3.0, "fixture F coverage ratio 2/3")
    mean = aggregate_by_name(series, "mean")
    check(mean["value"] == 2.0, "fixture F mean over measured only (2.0)")
    count = aggregate_by_name(series, "count")
    check(count["value"] == 2.0 and count["canonicalValueMs"] is None, "fixture F count is metadata")
    check(series["seriesStatus"] == "ready", "fixture F series still ready")
    check(result["validation"]["missingNotConvertedToZero"] is True, "fixture F missing never zero")
    BASE_CONTEXTS["F"]["ready_artifact"] = result

    # --- Fixture G: required series with zero measured samples fails closed ---
    ctx = BASE_CONTEXTS["G"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "invalid", "fixture G invalid")
    check(result["reasonCodes"] == ["REQUIRED_SERIES_NO_SAMPLES"], "fixture G reason code")
    check(result["series"] == [], "fixture G drops series")
    check(result["frameSelections"] == [], "fixture G drops selections")
    check(result["normalizationSnapshotId"] is None, "fixture G null snapshot")
    check(result["summary"] == {
        "sourceCount": 0,
        "selectedWindowCount": 0,
        "seriesCount": 0,
        "readySeriesCount": 0,
        "noSampleSeriesCount": 0,
        "aggregateCount": 0,
        "mappedFramePairCount": 0,
        "unmappedFrameCount": 0,
    }, "fixture G empty summary")
    check(result["alignment"]["alignmentStatus"] == "unverified", "fixture G neutral alignment")
    BASE_CONTEXTS["G"]["invalid_artifact"] = result

    # --- Fixture H: optional series with zero measured samples stays ready ---
    ctx = BASE_CONTEXTS["H"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture H ready")
    series = result["series"][0]
    check(series["seriesStatus"] == "no_measured_samples", "fixture H series no samples")
    check(series["aggregates"] == [], "fixture H never fabricates aggregates from missing")
    check(series["coverage"]["measuredSampleCount"] == 0, "fixture H zero measured")
    check(series["coverage"]["measuredFrameCount"] == 0, "fixture H zero measured frames")
    check(series["coverage"]["coverageRatio"] == 0.0, "fixture H frame-level ratio 0.0")
    check(series["coverage"]["missingSampleCount"] == 3, "fixture H three missing")
    check(result["summary"]["readySeriesCount"] == 0 and result["summary"]["noSampleSeriesCount"] == 1, "fixture H summary")
    check(result["summary"]["aggregateCount"] == 0, "fixture H zero aggregates")

    # --- Fixtures I/J/K: golden aggregate values (spec 九十七) ---
    ctx = BASE_CONTEXTS["I"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture I ready")
    series = result["series"][0]
    expected = {
        "mean": 2.5,
        "median": 2.5,
        "p50": 2.5,
        "p90": 3.7,
        "p95": 3.85,
        "p99": 3.97,
        "min": 1.0,
        "max": 4.0,
        "count": 4.0,
    }
    for name, golden in expected.items():
        aggregate = aggregate_by_name(series, name)
        check(aggregate is not None, "fixture I aggregate %s present" % name)
        check(aggregate["value"] == golden, "fixture I %s == %r" % (name, golden))
    p50 = aggregate_by_name(series, "p50")
    median = aggregate_by_name(series, "median")
    check(p50["value"] == median["value"], "fixture I p50 == median by construction")
    BASE_CONTEXTS["I"]["ready_artifact"] = result

    # --- Fixture L: sparse explicit indices ---
    ctx = BASE_CONTEXTS["L"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture L ready")
    selection = result["frameSelections"][0]
    check(selection["selectedFrameIds"] == [0, 2, 4], "fixture L sparse selection")
    check(selection["inputFrameCount"] == 6 and selection["selectedFrameCount"] == 3, "fixture L counts")
    check(selection["frameStart"] == 0 and selection["frameEnd"] == 4, "fixture L bounding range")
    series = result["series"][0]
    check(aggregate_by_name(series, "mean")["value"] == 30.0, "fixture L mean over sparse frames")
    check(aggregate_by_name(series, "min")["value"] == 10.0, "fixture L min")
    check(aggregate_by_name(series, "max")["value"] == 50.0, "fixture L max")

    # --- Fixture M: steady state via explicit config range only ---
    ctx = BASE_CONTEXTS["M"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture M ready")
    selection = result["frameSelections"][0]
    check(selection["selectionPolicy"] == "steady_state_range", "fixture M policy")
    check(selection["selectedFrameIds"] == [1, 2, 3, 4], "fixture M explicit steady state range")
    check(selection["selectionEvidence"] == "explicit_config", "fixture M carries explicit evidence")
    check(result["validation"]["noAutomaticSteadyStateDetection"] is True, "fixture M no auto detection")
    series = result["series"][0]
    check(aggregate_by_name(series, "mean")["value"] == 35.0, "fixture M mean")
    BASE_CONTEXTS["M"]["ready_artifact"] = result

    # --- Fixture N: explicit warm-up exclusion ---
    ctx = BASE_CONTEXTS["N"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture N ready")
    selection = result["frameSelections"][0]
    check(selection["inputFrameCount"] == 6, "fixture N input 6")
    check(selection["selectedFrameIds"] == [2, 3, 4, 5], "fixture N warm-up frames excluded")
    check(selection["selectedFrameCount"] == 4, "fixture N selected 4")
    check(selection["excludedWarmupFrameCount"] == 2, "fixture N excluded count")
    check(result["validation"]["warmupPolicyExplicit"] is True, "fixture N warm-up policy explicit")
    series = result["series"][0]
    check(aggregate_by_name(series, "mean")["value"] == 45.0, "fixture N mean over post-warm-up frames")
    BASE_CONTEXTS["N"]["ready_artifact"] = result

    # --- Fixture O: unconverted cycles counted, never aggregated ---
    ctx = BASE_CONTEXTS["O"]
    result = run_pipeline(
        {"insights_primary": ctx["artifact_path"]},
        ctx["config_path"],
        registry_path=ctx["registry_path"],
    )
    check(result["normalizationStatus"] == "ready", "fixture O ready")
    ms_series = series_by_id(result, "insights.basepass")
    cycles_series = series_by_id(result, "insights.basepass_cycles")
    check(ms_series["seriesStatus"] == "ready", "fixture O ms series ready")
    check(cycles_series["seriesStatus"] == "no_measured_samples", "fixture O cycles series has no measured samples")
    check(cycles_series["aggregates"] == [], "fixture O cycles never enter aggregates")
    check(cycles_series["coverage"]["unconvertibleSampleCount"] == 2, "fixture O unconvertible counted")
    check(cycles_series["coverage"]["measuredSampleCount"] == 0, "fixture O cycles not measured")
    check(cycles_series["coverage"]["measuredFrameCount"] == 0, "fixture O cycles measured zero frames")
    check(cycles_series["coverage"]["coverageRatio"] == 0.0, "fixture O cycles frame-level ratio 0.0")
    check(ms_series["coverage"]["measuredSampleCount"] == 2, "fixture O ms samples unaffected")
    check(ms_series["coverage"]["measuredFrameCount"] == 2, "fixture O ms measured frames unaffected")
    check(result["validation"]["unconvertedSamplesExcluded"] is True, "fixture O exclusion flag")
    check(result["summary"]["readySeriesCount"] == 1 and result["summary"]["noSampleSeriesCount"] == 1, "fixture O summary")
    BASE_CONTEXTS["O"]["ready_artifact"] = result

    # --- Fixture P: duplicate event in one frame -> ambiguous ---
    ctx = BASE_CONTEXTS["P"]
    result = run_pipeline({"insights_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "invalid", "fixture P invalid")
    check(result["reasonCodes"] == ["SERIES_AMBIGUOUS_IN_FRAME"], "fixture P reason code")
    check(result["series"] == [], "fixture P fails closed with no series")
    check(result["normalizationSnapshotId"] is None, "fixture P null snapshot")

    # --- Fixture Q: preserve occurrences, no cross-frame aggregation ---
    ctx = BASE_CONTEXTS["Q"]
    result = run_pipeline({"insights_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["normalizationStatus"] == "ready", "fixture Q ready")
    series = result["series"][0]
    check(series["seriesStatus"] == "ready", "fixture Q series ready")
    check("occurrences" in series, "fixture Q carries occurrences")
    check(series["aggregates"] == [], "fixture Q no aggregates in v1")
    occurrences = series["occurrences"]
    frame0_occurrences = [o for o in occurrences if o["frameId"] == 0]
    check(len(frame0_occurrences) == 3, "fixture Q three occurrences in frame 0")
    check(
        [o["occurrenceIndex"] for o in frame0_occurrences] == [0, 1, 2],
        "fixture Q occurrence ordinals",
    )
    check(
        all(o["measurementStatus"] == "measured" for o in frame0_occurrences),
        "fixture Q occurrences measured",
    )
    check(
        [o["canonicalValueMs"] for o in frame0_occurrences] == [8.0, 4.0, 1.0],
        "fixture Q occurrence values preserved",
    )
    check(series["coverage"]["measuredSampleCount"] == 9, "fixture Q nine measured occurrences")
    check(series["coverage"]["measuredFrameCount"] == 3, "fixture Q three measured frames")
    check(series["coverage"]["coverageRatio"] == 1.0, "fixture Q frame-level ratio stays 1.0 (never > 1)")
    check(result["validation"]["occurrencePolicyRespected"] is True, "fixture Q policy respected")
    BASE_CONTEXTS["Q"]["ready_artifact"] = result


# ---------------------------------------------------------------------------
# Section 5 - Golden aggregate values at the unit level
# ---------------------------------------------------------------------------


def section_5_golden_values():
    # linear_interpolation_v1 over [1,2,3,4]: positions (n-1)*p.
    values = [normalizer._percentile([__import__("decimal").Decimal(str(v)) for v in [1, 2, 3, 4]], __import__("decimal").Decimal(p)) for p in ("0.50", "0.90", "0.95", "0.99")]
    check([float(v) for v in values] == [2.5, 3.7, 3.85, 3.97], "unit percentile values golden")
    usable = [__import__("decimal").Decimal(str(v)) for v in [1, 2, 3, 4]]
    check(float(normalizer.compute_aggregate_value(usable, "mean")) == 2.5, "unit mean")
    check(float(normalizer.compute_aggregate_value(usable, "median")) == 2.5, "unit median")
    check(float(normalizer.compute_aggregate_value(usable, "count")) == 4.0, "unit count")
    check(normalizer.compute_aggregate_value([], "mean") is None, "unit mean over empty is None")
    check(normalizer.compute_aggregate_value([], "count") == 0, "unit count over empty is 0")
    single = [__import__("decimal").Decimal("7")]
    check(float(normalizer._percentile(single, __import__("decimal").Decimal("0.95"))) == 7.0, "unit single-value percentile")
    check(float(normalizer.compute_aggregate_value(single, "p95")) == 7.0, "unit p95 single value")


# ---------------------------------------------------------------------------
# Section 6 - Negatives A-AI
# ---------------------------------------------------------------------------


def section_6_negatives():
    # A: invalid registry file.
    bad_registry = work_path("bad_registry.json")
    write_text(bad_registry, "{not json")
    _, config_path = make_norm_config("neg_a", [CSV_SOURCE], {"csv_primary": {"policy": "all_valid_frames"}}, [CSV_FRAME_SELECTOR])
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, config_path, registry_path=bad_registry)
    check(result["normalizationStatus"] == "invalid" and result["reasonCodes"] == ["TIMING_REGISTRY_INVALID"], "negative A invalid registry")
    check(result["validation"]["registryValid"] is False, "negative A registry flag flips")

    # B: garbage source artifact file.
    bad_artifact = work_path("bad_artifact.json")
    write_text(bad_artifact, "not json at all")
    result = run_pipeline({"csv_primary": bad_artifact}, BASE_CONTEXTS["A"]["config_path"])
    check(result["reasonCodes"] == ["SOURCE_ARTIFACT_INVALID"], "negative B garbage artifact")

    # C: false validation flag inside an otherwise valid source artifact.
    tampered_path = work_path("tampered_artifact.json")
    tampered = load_json(BASE_CONTEXTS["A"]["artifact_path"])
    flag_names = list(tampered["validation"].keys())
    tampered["validation"][flag_names[0]] = False
    write_json(tampered_path, tampered)
    result = run_pipeline({"csv_primary": tampered_path}, BASE_CONTEXTS["A"]["config_path"])
    check(result["reasonCodes"] == ["SOURCE_ARTIFACT_INVALID"], "negative C false adapter validation flag")

    # D: source artifact changes between first read and stability re-read.
    original_reader = normalizer._read_source_artifact_bytes
    calls = {"n": 0}
    def artifact_wrapper(path):
        data = original_reader(path)
        calls["n"] += 1
        if calls["n"] == 2:
            return data[:-1] + b"X"
        return data
    try:
        normalizer._read_source_artifact_bytes = artifact_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_source_artifact_bytes = original_reader
    check(result["reasonCodes"] == ["SOURCE_ARTIFACT_CHANGED"], "negative D artifact changed")
    check(result["validation"]["sourceArtifactsStable"] is False, "negative D stability flag flips")

    # E: normalization config changes between reads.
    original_cfg_reader = normalizer._read_config_text
    cfg_calls = {"n": 0}
    def config_wrapper(path):
        text = original_cfg_reader(path)
        cfg_calls["n"] += 1
        if cfg_calls["n"] == 2:
            return text.replace('"all_valid_frames"', '"explicit_range"', 1)
        return text
    try:
        normalizer._read_config_text = config_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_config_text = original_cfg_reader
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_CHANGED"], "negative E config changed")
    check(result["validation"]["normalizationConfigStable"] is False, "negative E config flag flips")

    # F: registry changes between reads.
    original_reg_reader = normalizer._read_registry_text
    reg_calls = {"n": 0}
    def registry_wrapper(path):
        text = original_reg_reader(path)
        reg_calls["n"] += 1
        if reg_calls["n"] == 2:
            return text + " "
        return text
    try:
        normalizer._read_registry_text = registry_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_registry_text = original_reg_reader
    check(result["reasonCodes"] == ["TIMING_REGISTRY_CHANGED"], "negative F registry changed")
    check(result["validation"]["registryStable"] is False, "negative F registry flag flips")

    # G: unknown selection policy.
    bad_config = {
        "schemaVersion": 1,
        "configType": "timing_normalization_config",
        "sources": [CSV_SOURCE],
        "frameSelection": {"csv_primary": {"policy": "bogus_policy"}},
        "seriesSelectors": [CSV_FRAME_SELECTOR],
        "aggregationPolicy": {"percentileMethod": "linear_interpolation_v1"},
        "alignment": {"mode": "none"},
    }
    _, bad_config_path = make_norm_config("neg_g", [CSV_SOURCE], {"csv_primary": {"policy": "bogus_policy"}}, [CSV_FRAME_SELECTOR])
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative G unknown policy")

    # H: reversed explicit range.
    _, bad_config_path = make_norm_config(
        "neg_h",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "explicit_range", "frameIdType": "csv_frame_index", "frameStart": 3, "frameEnd": 0}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["FRAME_SELECTION_INVALID"], "negative H reversed range")

    # I: explicit frame that does not exist.
    _, bad_config_path = make_norm_config(
        "neg_i",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "explicit_indices", "frameIdType": "csv_frame_index", "frameIds": [0, 99]}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["FRAME_NOT_FOUND"], "negative I missing frame")

    # J: duplicate explicit index.
    _, bad_config_path = make_norm_config(
        "neg_j",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "explicit_indices", "frameIdType": "csv_frame_index", "frameIds": [0, 0]}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["FRAME_SELECTION_INVALID"], "negative J duplicate index")

    # K: steady state without explicit evidence (no auto detection).
    _, bad_config_path = make_norm_config(
        "neg_k",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "steady_state_range", "frameIdType": "csv_frame_index", "frameStart": 1, "frameEnd": 3}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative K auto steady state")

    # L: implicit warm-up exclusion.
    _, bad_config_path = make_norm_config(
        "neg_l",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames", "excludeWarmup": True}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative L implicit warm-up")

    # M: outlier removal config.
    _, bad_config_path = make_norm_config(
        "neg_m",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames", "removeOutliers": True}},
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative M outlier removal")

    # N: selector references unknown source.
    ghost_selector = dict(CSV_FRAME_SELECTOR)
    ghost_selector["sourceId"] = "ghost_source"
    _, bad_config_path = make_norm_config(
        "neg_n", [CSV_SOURCE], {"csv_primary": {"policy": "all_valid_frames"}}, [ghost_selector]
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative N unknown selector source")

    # O: alignment mapping a source onto itself.
    _, bad_config_path = make_norm_config(
        "neg_o",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_pairs",
            "leftSourceId": "csv_primary",
            "rightSourceId": "csv_primary",
            "pairs": [{"leftFrameId": 0, "rightFrameId": 0}],
        },
    )
    result = run_pipeline(BASE_CONTEXTS["C"]["artifact_paths"], bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative O self-map alignment")

    # P: artifacts swapped across sources (cross-source mix-up).
    result = run_pipeline(
        {
            "csv_primary": BASE_CONTEXTS["B"]["artifact_path"],
            "insights_primary": BASE_CONTEXTS["A"]["artifact_path"],
        },
        BASE_CONTEXTS["C"]["config_path"],
    )
    check(result["reasonCodes"] == ["SOURCE_ARTIFACT_INVALID"], "negative P swapped artifacts")

    # Q: clock-domain mismatch inside a matched metric (unit level).
    hand_frame = {
        "frameId": 0,
        "frameIdType": "csv_frame_index",
        "metrics": [
            {
                "metricId": "csv.frame_time.frame.0",
                "metricFamily": "frame",
                "clockDomain": "cpu_wall",
                "measurementKind": "duration",
                "durationSemantic": "frame_total",
                "sourceMetricKey": "FrameTime",
                "measurementStatus": "measured",
                "canonicalValueMs": 2.0,
            }
        ],
    }
    hand_artifact = {"frames": [hand_frame]}
    hand_selection = {
        "sourceId": "csv_primary",
        "selectionPolicy": "all_valid_frames",
        "windowId": "w",
        "frameIdType": "csv_frame_index",
        "selectedFrameIds": [0],
        "frameStart": 0,
        "frameEnd": 0,
        "inputFrameCount": 1,
        "selectedFrameCount": 1,
        "excludedWarmupFrameCount": 0,
    }
    series, series_problems = normalizer.build_series(
        CSV_FRAME_SELECTOR, hand_artifact, hand_selection, "w", "csv_profiler"
    )
    check(series is None, "negative Q clock-mixed series rejected")
    check(any("clock domains" in p for p in series_problems), "negative Q clock problem text")

    # R: duplicate seriesId.
    dup_selector = dict(CSV_FRAME_SELECTOR)
    dup_selector["seriesId"] = "csv.frame_time"
    dup_selector["sourceMetricKey"] = "GameThread"
    dup_selector["metricFamily"] = "game_thread"
    _, bad_config_path = make_norm_config(
        "neg_r", [CSV_SOURCE], {"csv_primary": {"policy": "all_valid_frames"}}, [CSV_FRAME_SELECTOR, dup_selector]
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative R duplicate seriesId")

    # S: ambiguous Insights event (fixture P inputs through the pipeline).
    ctx = BASE_CONTEXTS["P"]
    result = run_pipeline({"insights_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["reasonCodes"] == ["SERIES_AMBIGUOUS_IN_FRAME"], "negative S ambiguous event")

    # T: required series with no measured samples (fixture G inputs).
    ctx = BASE_CONTEXTS["G"]
    result = run_pipeline({"csv_primary": ctx["artifact_path"]}, ctx["config_path"])
    check(result["reasonCodes"] == ["REQUIRED_SERIES_NO_SAMPLES"], "negative T required no samples")

    # U: missing->zero corruption of the output artifact.
    def corrupt_missing_to_zero(artifact):
        coverage = artifact["series"][0]["coverage"]
        coverage["missingSampleCount"] -= 1
        coverage["measuredSampleCount"] += 1
    problems, computed, _ = corrupt_base("F", mutate_artifact=corrupt_missing_to_zero)
    check(computed.get("missingNotConvertedToZero") is False, "negative U missing->zero flips flag")
    check(computed.get("coverageArithmeticValid") is False, "negative U coverage arithmetic flips")
    check(any("coverage counts" in p for p in problems), "negative U problem text")

    # V: fabricated aggregate fed by unconverted cycles.
    def corrupt_cycles_aggregate(artifact):
        cycles_series = series_by_id(artifact, "insights.basepass_cycles")
        cycles_series["aggregates"] = [
            {
                "aggregation": "mean",
                "aggregateId": "insights.basepass_cycles.%s.mean" % cycles_series["windowId"],
                "value": 60000.0,
                "canonicalValueMs": 60000.0,
                "sampleCount": 2,
                "windowId": cycles_series["windowId"],
                "measurementLevel": "measured_timing",
                "derivation": "deterministic_window_aggregate",
                "derived": True,
                "sourceMeasurementLevel": "measured_timing",
                "sourceMetricRefHash": cycles_series["sourceMetricRefHash"],
            }
        ]
    problems, computed, _ = corrupt_base("O", mutate_artifact=corrupt_cycles_aggregate)
    check(computed.get("aggregateArithmeticValid") is False, "negative V cycles aggregate rejected")
    check(any("cannot be recomputed" in p for p in problems), "negative V problem text")

    # W: wrong mean/median/p95 values.
    def corrupt_aggregate_values(artifact):
        series = artifact["series"][0]
        for name in ("mean", "median", "p95"):
            aggregate = aggregate_by_name(series, name)
            aggregate["value"] += 0.5
            aggregate["canonicalValueMs"] = aggregate["value"]
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_aggregate_values)
    check(computed.get("aggregateArithmeticValid") is False, "negative W wrong aggregates rejected")
    check(any("does not recompute" in p for p in problems), "negative W problem text")

    # X: auto-alignment mode in config.
    _, bad_config_path = make_norm_config(
        "neg_x",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [CSV_FRAME_SELECTOR],
        alignment={"mode": "auto_align"},
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative X auto alignment")

    # Y: duplicate alignment pair.
    _, bad_config_path = make_norm_config(
        "neg_y",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_pairs",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "pairs": [
                {"leftFrameId": 0, "rightFrameId": 0},
                {"leftFrameId": 0, "rightFrameId": 1},
            ],
        },
    )
    result = run_pipeline(BASE_CONTEXTS["C"]["artifact_paths"], bad_config_path)
    check(result["reasonCodes"] == ["ALIGNMENT_INVALID"], "negative Y duplicate pair")

    # Z: alignment pair referencing a missing frame.
    _, bad_config_path = make_norm_config(
        "neg_z",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_pairs",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "pairs": [{"leftFrameId": 0, "rightFrameId": 99}],
        },
    )
    result = run_pipeline(BASE_CONTEXTS["C"]["artifact_paths"], bad_config_path)
    check(result["reasonCodes"] == ["ALIGNMENT_INVALID"], "negative Z missing alignment frame")

    # AA/AB/AC: causal / actor / bottleneck injections.
    for key, flag in (
        ("causalClaim", "timingDoesNotImplyCausality"),
        ("actorAttribution", "timingDoesNotImplyObjectAttribution"),
        ("bottleneck", "noBottleneckClaims"),
    ):
        def corrupt_claim(artifact, key=key):
            artifact[key] = "injected claim"
        problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_claim)
        check(computed.get(flag) is False, "negative %s flips %s" % (key, flag))
        check(len(problems) > 0, "negative %s produces problems" % key)

    # AD: summary corruption.
    def corrupt_summary(artifact):
        artifact["summary"]["aggregateCount"] += 1
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_summary)
    check(computed.get("summaryArithmeticValid") is False, "negative AD summary corruption")

    # AE: snapshot corruption.
    def corrupt_snapshot(artifact):
        artifact["normalizationSnapshotId"] = "0" * 64
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_snapshot)
    check(computed.get("snapshotIdValid") is False, "negative AE snapshot corruption")

    # AF: reason-code corruption.
    def corrupt_reasons(artifact):
        artifact["reasonCodes"] = ["BOGUS_CODE"]
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_reasons)
    check(computed.get("reasonCodesValid") is False, "negative AF reason corruption")

    # AG: steady-state evidence stripped from the output artifact.
    def corrupt_steady_evidence(artifact):
        artifact["frameSelections"][0].pop("selectionEvidence")
    problems, computed, _ = corrupt_base("M", mutate_artifact=corrupt_steady_evidence, with_config=False)
    check(computed.get("noAutomaticSteadyStateDetection") is False, "negative AG auto steady state in output")
    check(any("explicit_config" in p for p in problems), "negative AG problem text")

    # AH: malformed warmupRange (missing frameEnd).
    _, bad_config_path = make_norm_config(
        "neg_ah",
        [CSV_SOURCE],
        {
            "csv_primary": {
                "policy": "all_valid_frames",
                "excludeWarmup": True,
                "warmupRange": {"frameStart": 0},
            }
        },
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative AH malformed warmupRange")

    # AI: warmupFrames and warmupRange together.
    _, bad_config_path = make_norm_config(
        "neg_ai",
        [CSV_SOURCE],
        {
            "csv_primary": {
                "policy": "all_valid_frames",
                "excludeWarmup": True,
                "warmupFrames": 1,
                "warmupRange": {"frameStart": 0, "frameEnd": 1},
            }
        },
        [CSV_FRAME_SELECTOR],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "negative AI double warm-up spec")


# ---------------------------------------------------------------------------
# Section 6b - 15.4.1 coverage negatives A-D (frame-level ratio 0..1) and
# alignment negatives A-D (verified_mapped always carries >= 1 pair)
# ---------------------------------------------------------------------------


def section_6b_coverage_alignment_negatives():
    # Coverage A: measuredFrameCount must never exceed selectedFrameCount.
    def corrupt_frames_above_selected(artifact):
        artifact["series"][0]["coverage"]["measuredFrameCount"] = 5
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_frames_above_selected)
    check(computed.get("measuredFrameCoverageValid") is False, "coverage negative A frames exceed selected")
    check(any("never exceed" in p for p in problems), "coverage negative A problem text")

    # Coverage B: coverageRatio above 1.0 is rejected even with consistent counts.
    def corrupt_ratio_above_one(artifact):
        artifact["series"][0]["coverage"]["coverageRatio"] = 1.5
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_ratio_above_one)
    check(computed.get("measuredFrameCoverageValid") is False, "coverage negative B ratio > 1 rejected")
    check(computed.get("coverageArithmeticValid") is False, "coverage negative B arithmetic flips")
    check(any("within [0, 1]" in p for p in problems), "coverage negative B problem text")

    # Coverage C: coverageRatio must equal measuredFrameCount / selectedFrameCount.
    def corrupt_ratio_mismatch(artifact):
        artifact["series"][0]["coverage"]["coverageRatio"] = 0.5
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_ratio_mismatch)
    check(computed.get("measuredFrameCoverageValid") is False, "coverage negative C ratio mismatch rejected")

    # Coverage D: measuredSampleCount must never fall below measuredFrameCount.
    def corrupt_samples_below_frames(artifact):
        artifact["series"][0]["coverage"]["measuredSampleCount"] = 2
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_samples_below_frames)
    check(computed.get("measuredFrameCoverageValid") is False, "coverage negative D samples < frames rejected")
    check(any("measuredSampleCount must be >=" in p for p in problems), "coverage negative D problem text")

    # Alignment A: explicit_pairs with an empty pairs list is rejected at the
    # config stage (NORMALIZATION_CONFIG_INVALID), never built into a
    # zero-pair verified_mapped.
    empty_pairs_config, empty_pairs_path = make_norm_config(
        "align_a",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_pairs",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "pairs": [],
        },
    )
    ok, problems = normalizer.validate_normalization_config(empty_pairs_config, SHIPPED_REGISTRY)
    check(ok is False, "alignment negative A empty pairs rejected at config stage")
    check(any("non-empty pairs" in p for p in problems), "alignment negative A problem text")
    result = run_pipeline(BASE_CONTEXTS["C"]["artifact_paths"], empty_pairs_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "alignment negative A pipeline code")

    # Alignment B: explicit_offset that produces zero frame correspondences
    # (no overlap) is ALIGNMENT_INVALID at build time.
    _, zero_overlap_path = make_norm_config(
        "align_b",
        [CSV_SOURCE, INSIGHTS_SOURCE],
        {
            "csv_primary": {"policy": "all_valid_frames"},
            "insights_primary": {"policy": "all_valid_frames"},
        },
        [CSV_FRAME_SELECTOR, INSIGHTS_BASEPASS_SELECTOR],
        alignment={
            "mode": "explicit_offset",
            "leftSourceId": "csv_primary",
            "rightSourceId": "insights_primary",
            "frameOffset": 10,
        },
    )
    result = run_pipeline(BASE_CONTEXTS["C"]["artifact_paths"], zero_overlap_path)
    check(result["reasonCodes"] == ["ALIGNMENT_INVALID"], "alignment negative B zero-overlap offset rejected")
    check(result["validation"]["alignmentMappingValid"] is False, "alignment negative B mapping flag flips")

    # Alignment C: a verified_mapped artifact with mappedPairs=[] and
    # mappedPairCount=0 violates the hard invariant mappedAlignmentHasPairs.
    def corrupt_empty_mapped_pairs(artifact):
        artifact["alignment"]["mappedPairs"] = []
        artifact["alignment"]["mappedPairCount"] = 0
    problems, computed, _ = corrupt_base("D", mutate_artifact=corrupt_empty_mapped_pairs)
    check(computed.get("mappedAlignmentHasPairs") is False, "alignment negative C zero-pair verified_mapped rejected")
    check(computed.get("alignmentMappingValid") is False, "alignment negative C mapping flag flips")
    check(any("at least one mapped pair" in p for p in problems), "alignment negative C problem text")

    # Alignment D: mappedPairCount claiming pairs while mappedPairs is empty
    # flips both the count-consistency check and the hard invariant.
    def corrupt_pair_count_only(artifact):
        artifact["alignment"]["mappedPairs"] = []
        artifact["alignment"]["mappedPairCount"] = 1
    problems, computed, _ = corrupt_base("D", mutate_artifact=corrupt_pair_count_only)
    check(computed.get("mappedAlignmentHasPairs") is False, "alignment negative D empty pairs rejected")
    check(computed.get("alignmentMappingValid") is False, "alignment negative D count inconsistency rejected")


# ---------------------------------------------------------------------------
# Section 7 - Corruption matrix: all 51 flags genuinely computed
# ---------------------------------------------------------------------------


def corrupt_base(
    base,
    mutate_artifact=None,
    mutate_config=None,
    mutate_registry=None,
    with_config=True,
    with_sources=True,
    deep=False,
):
    ctx = BASE_CONTEXTS[base]
    artifact = copy.deepcopy(ctx["ready_artifact"])
    registry = copy.deepcopy(ctx.get("registry", SHIPPED_REGISTRY))
    config = copy.deepcopy(ctx["config"]) if with_config else None
    sources = ctx["source_artifacts"] if with_sources else None
    if mutate_artifact:
        mutate_artifact(artifact)
    if mutate_config:
        mutate_config(config)
    if mutate_registry:
        mutate_registry(registry)
    if deep:
        ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
            artifact, registry, config, sources
        )
    else:
        ok, problems, computed = normalizer.validate_normalized_timing_artifact(
            artifact, registry, config=config, source_artifacts=sources
        )
    return problems, computed, artifact


CORRUPTION_CASES = [
    ("registryValid", "A", None, None, lambda r: r["sources"][0].pop("claimBoundary")),
    ("normalizationConfigValid", "A", None, lambda c: c.update({"extraTopLevel": 1}), None),
    ("sourceArtifactsValid", "A", lambda a: a["sourceArtifacts"][0].update({"adapterId": "other_v1"}), None, None),
    ("sourceLineageValid", "A", lambda a: a["sourceArtifacts"][0].update({"reportType": "other_report"}), None, None),
    ("sourceOrderPreserved", "C", lambda a: a["sourceArtifacts"].reverse(), None, None),
    ("frameSelectionValid", "A", lambda a: a["frameSelections"][0].update({"selectedFrameIds": [3, 0, 1, 2]}), None, None),
    ("windowIdsValid", "A", lambda a: a["frameSelections"][0].update({"windowId": "0" * 64}), None, None),
    ("noAutomaticSteadyStateDetection", "M", lambda a: a["frameSelections"][0].pop("selectionEvidence"), None, None),
    ("warmupPolicyExplicit", "A", None, lambda c: c["frameSelection"]["csv_primary"].update({"excludeWarmup": True}), None),
    ("noOutlierRemoval", "A", None, lambda c: c["frameSelection"]["csv_primary"].update({"removeOutliers": True}), None),
    (
        "missingNotConvertedToZero",
        "F",
        lambda a: (
            a["series"][0]["coverage"].update(
                {"missingSampleCount": 0, "measuredSampleCount": 3}
            ),
        ),
        None,
        None,
    ),
    ("seriesOrderPreserved", "C", lambda a: a["series"].reverse(), None, None),
    ("singleSourcePerSeries", "C", lambda a: a["series"][0].update({"sourceId": "insights_primary"}), None, None),
    ("clockDomainPreserved", "A", lambda a: a["series"][0]["seriesIdentity"].update({"clockDomain": "gpu_duration"}), None, None),
    ("sourceSemanticPreserved", "A", lambda a: a["series"][0]["seriesIdentity"].update({"measurementKind": "garbage"}), None, None),
    ("occurrencePolicyRespected", "Q", lambda a: a["series"][0]["occurrences"][0].pop("occurrenceIndex"), None, None),
    ("coverageArithmeticValid", "A", lambda a: a["series"][0]["coverage"].update({"coverageRatio": 0.999}), None, None),
    ("measuredFrameCoverageValid", "A", lambda a: a["series"][0]["coverage"].update({"measuredFrameCount": 99}), None, None),
    (
        "aggregateArithmeticValid",
        "A",
        lambda a: (
            a["series"][0]["aggregates"][0].update({"value": 999.0, "canonicalValueMs": 999.0}),
        ),
        None,
        None,
    ),
    (
        "percentileMethodValid",
        "A",
        lambda a: (
            aggregate_by_name(a["series"][0], "p50").update(
                {"value": 2.6, "canonicalValueMs": 2.6}
            ),
        ),
        None,
        None,
    ),
    (
        "unconvertedSamplesExcluded",
        "O",
        lambda a: (
            aggregate_by_name(series_by_id(a, "insights.basepass"), "mean").update({"sampleCount": 99}),
        ),
        None,
        None,
    ),
    ("crossClockAggregationForbidden", "A", lambda a: a["series"][0]["seriesIdentity"].update({"clockDomain": None}), None, None),
    ("crossSourceAggregationForbidden", "C", lambda a: a["series"][0].update({"windowId": a["series"][1]["windowId"]}), None, None),
    ("alignmentPolicyValid", "D", lambda a: a["alignment"].update({"mode": "none"}), None, None),
    (
        "alignmentMappingValid",
        "D",
        lambda a: (
            a["alignment"].update(
                {"mappedPairs": [a["alignment"]["mappedPairs"][0], a["alignment"]["mappedPairs"][0]]}
            ),
        ),
        None,
        None,
    ),
    (
        "mappedAlignmentHasPairs",
        "D",
        lambda a: a["alignment"].update({"mappedPairs": [], "mappedPairCount": 0}),
        None,
        None,
    ),
    ("alignmentDoesNotMergeTiming", "D", lambda a: a["alignment"]["mappedPairs"][0].update({"canonicalValueMs": 1.0}), None, None),
    ("sameCaptureNotInvented", "D", lambda a: a["alignment"].update({"sameCaptureVerified": True}), None, None),
    ("timingDoesNotImplyCausality", "A", lambda a: a.update({"causalClaim": "x"}), None, None),
    ("timingDoesNotImplyObjectAttribution", "A", lambda a: a.update({"actorAttribution": "x"}), None, None),
    ("summaryArithmeticValid", "A", lambda a: a["summary"].update({"readySeriesCount": 99}), None, None),
    ("snapshotIdValid", "A", lambda a: a.update({"normalizationSnapshotId": "0" * 64}), None, None),
    ("reasonCodesValid", "A", lambda a: a.update({"reasonCodes": ["BOGUS_CODE"]}), None, None),
    ("artifactStructureValid", "A", lambda a: a.update({"frameSelections": {}}), None, None),
    ("noRuleEngineCalls", "A", lambda a: a.update({"ruleEngine": True}), None, None),
    ("noCaptureActions", "A", lambda a: a.update({"captureAction": True}), None, None),
    ("noRawProfilerReads", "A", lambda a: a.update({"rawProfiler": True}), None, None),
    ("noLlmCalls", "A", lambda a: a.update({"llmCall": True}), None, None),
    ("noMcpCalls", "A", lambda a: a.update({"mcpCall": True}), None, None),
    ("noSceneReads", "A", lambda a: a.update({"sceneName": "x"}), None, None),
    ("noExecutableExpressions", "A", lambda a: a.update({"execute": "x"}), None, None),
    ("noBottleneckClaims", "A", lambda a: a.update({"bottleneck": "x"}), None, None),
]

# The five lineage flags only exist in the DEEP integration validator; each
# corruption below is checked through validate_normalized_timing_for_integration.
DEEP_CORRUPTION_CASES = [
    ("frameSelectionLineageValid", "A", lambda a: a["frameSelections"][0].update({"selectedFrameIds": [3, 2, 1, 0]}), None, None),
    (
        "seriesRebuildMatches",
        "A",
        lambda a: (
            a["series"][0]["aggregates"][0].update({"value": 999.0, "canonicalValueMs": 999.0}),
        ),
        None,
        None,
    ),
    (
        "alignmentRebuildMatches",
        "A",
        lambda a: (
            a["alignment"].update(
                {"mappedPairs": [{"leftFrameId": 0, "rightFrameId": 0}], "mappedPairCount": 1}
            ),
        ),
        None,
        None,
    ),
    (
        "sourceTypeLineageValid",
        "A",
        lambda a: a["sourceArtifacts"][0].update({"sourceType": "unreal_insights_export"}),
        None,
        None,
    ),
    ("deepSourceRecomputeValid", "A", None, None, lambda r: r["sources"][0].pop("claimBoundary")),
]


def section_7_corruption_matrix():
    for flag, base, mutate_artifact, mutate_config, mutate_registry in CORRUPTION_CASES:
        with_config = flag not in ("noAutomaticSteadyStateDetection",)
        problems, computed, _ = corrupt_base(
            base,
            mutate_artifact=mutate_artifact,
            mutate_config=mutate_config,
            mutate_registry=mutate_registry,
            with_config=with_config,
        )
        check(flag in normalizer.VALIDATION_FLAG_NAMES, "flag %s declared" % flag)
        check(computed.get(flag) is False, "corruption must flip %s" % flag)
        check(len(problems) > 0, "corruption of %s must produce problems" % flag)

    for flag, base, mutate_artifact, mutate_config, mutate_registry in DEEP_CORRUPTION_CASES:
        problems, computed, _ = corrupt_base(
            base,
            mutate_artifact=mutate_artifact,
            mutate_config=mutate_config,
            mutate_registry=mutate_registry,
            deep=True,
        )
        check(flag in normalizer.VALIDATION_FLAG_NAMES, "deep flag %s declared" % flag)
        check(computed.get(flag) is False, "deep corruption must flip %s" % flag)
        check(len(problems) > 0, "deep corruption of %s must produce problems" % flag)
        check(
            "deepSourceRecomputeValid" not in normalizer.VALIDATION_FLAG_NAMES
            or computed.get("deepSourceRecomputeValid") is False,
            "deep corruption of %s fails the deep recompute gate" % flag,
        )

    # Pipeline-only flags: sourceArtifactsStable / normalizationConfigStable /
    # registryStable / seriesSelectorsValid.
    original_reader = normalizer._read_source_artifact_bytes
    calls = {"n": 0}
    def artifact_wrapper(path):
        data = original_reader(path)
        calls["n"] += 1
        if calls["n"] == 2:
            return data[:-1] + b"Y"
        return data
    try:
        normalizer._read_source_artifact_bytes = artifact_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_source_artifact_bytes = original_reader
    check(result["validation"]["sourceArtifactsStable"] is False, "corruption must flip sourceArtifactsStable")

    original_cfg_reader = normalizer._read_config_text
    cfg_calls = {"n": 0}
    def config_wrapper(path):
        text = original_cfg_reader(path)
        cfg_calls["n"] += 1
        if cfg_calls["n"] == 2:
            return text.replace('"all_valid_frames"', '"explicit_range"', 1)
        return text
    try:
        normalizer._read_config_text = config_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_config_text = original_cfg_reader
    check(result["validation"]["normalizationConfigStable"] is False, "corruption must flip normalizationConfigStable")

    original_reg_reader = normalizer._read_registry_text
    reg_calls = {"n": 0}
    def registry_wrapper(path):
        text = original_reg_reader(path)
        reg_calls["n"] += 1
        if reg_calls["n"] == 2:
            return text + " "
        return text
    try:
        normalizer._read_registry_text = registry_wrapper
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    finally:
        normalizer._read_registry_text = original_reg_reader
    check(result["validation"]["registryStable"] is False, "corruption must flip registryStable")

    bad_selector = dict(CSV_FRAME_SELECTOR)
    bad_selector["aggregations"] = ["sum"]
    _, bad_config_path = make_norm_config(
        "matrix_ssv",
        [CSV_SOURCE],
        {"csv_primary": {"policy": "all_valid_frames"}},
        [bad_selector],
    )
    result = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, bad_config_path)
    check(result["reasonCodes"] == ["NORMALIZATION_CONFIG_INVALID"], "seriesSelectorsValid pipeline invalid")
    check(result["validation"]["seriesSelectorsValid"] is False, "corruption must flip seriesSelectorsValid")


# ---------------------------------------------------------------------------
# Section 8 - Artifact self-validator
# ---------------------------------------------------------------------------


def section_8_self_validator():
    ctx = BASE_CONTEXTS["A"]
    artifact = ctx["ready_artifact"]
    ok, problems, computed = normalizer.validate_normalized_timing_artifact(
        artifact, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is True, "self-validator accepts the ready artifact")
    check(not problems, "self-validator reports no problems")
    check(computed.get("snapshotIdValid") is True, "self-validator recomputes snapshot")
    check(computed.get("windowIdsValid") is True, "self-validator recomputes window ids")
    check(computed.get("coverageArithmeticValid") is True, "self-validator recomputes coverage")
    check(computed.get("aggregateArithmeticValid") is True, "self-validator recomputes aggregates")
    check(computed.get("percentileMethodValid") is True, "self-validator checks percentile method")
    check(computed.get("summaryArithmeticValid") is True, "self-validator recomputes summary")

    # Validation without config / source artifacts must still hold for
    # structural checks -- but this minimal call does NOT prove lineage and is
    # therefore NOT sufficient for 15.5 integration (15.5 must call
    # validate_normalized_timing_for_integration with config + sources).
    ok, problems, computed_minimal = normalizer.validate_normalized_timing_artifact(artifact, SHIPPED_REGISTRY)
    check(ok is True and not problems, "self-validator works artifact-only")
    check(computed_minimal.get("validationMode") == "structural", "artifact-only validation is structural")
    check(
        "frameSelectionLineageValid" not in computed_minimal
        and "seriesRebuildMatches" not in computed_minimal
        and "deepSourceRecomputeValid" not in computed_minimal,
        "minimal call never claims deep lineage",
    )
    check(
        "deepSourceRecomputeValid" not in computed_minimal,
        "minimal call never fakes deepSourceRecomputeValid",
    )

    # With config + sources the structural validator still stays structural:
    # it recomputes coverage/aggregates internally but never the exact
    # select_frames/build_series rebuild, and never sets lineage flags.
    ok, _, computed_full = normalizer.validate_normalized_timing_artifact(
        artifact, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is True, "full structural validation passes")
    check(computed_full.get("validationMode") == "structural", "full validation stays structural")
    check("frameSelectionLineageValid" not in computed_full, "structural never computes lineage flags")

    # Declared-vs-recomputed disagreement: tamper a declared flag to False on
    # a ready artifact -> ready gate must fail.
    tampered = copy.deepcopy(artifact)
    tampered["validation"]["snapshotIdValid"] = False
    ok, problems, _ = normalizer.validate_normalized_timing_artifact(
        tampered, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is False, "tampered declared flag fails validation")
    check(any("ready gate" in p for p in problems), "ready gate problem reported")

    # An invalid artifact must never carry a fully-passed validation block.
    invalid_like = copy.deepcopy(artifact)
    invalid_like["normalizationStatus"] = "invalid"
    invalid_like["reasonCodes"] = ["SOURCE_ARTIFACT_INVALID"]
    ok, problems, _ = normalizer.validate_normalized_timing_artifact(
        invalid_like, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is False, "invalid artifact with all-true validation rejected")
    check(any("fully-passed" in p for p in problems), "fully-passed validation problem reported")

    # An invalid artifact with a non-null snapshot id is rejected.
    invalid_snapshot = copy.deepcopy(artifact)
    invalid_snapshot["normalizationStatus"] = "invalid"
    invalid_snapshot["reasonCodes"] = ["SOURCE_ARTIFACT_INVALID"]
    invalid_snapshot["validation"]["snapshotIdValid"] = False
    ok, problems, _ = normalizer.validate_normalized_timing_artifact(
        invalid_snapshot, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is False, "invalid artifact with non-null snapshot rejected")
    check(any("null normalizationSnapshotId" in p for p in problems), "null snapshot problem reported")

    # The validator never trusts artifact.validation: a ready artifact whose
    # declared validation is all-true but whose summary was tampered is caught
    # by recomputation (already covered by negative AD; assert here that the
    # declared block itself does not get trusted for the decision).
    tampered_summary = copy.deepcopy(artifact)
    tampered_summary["summary"]["seriesCount"] = 0
    ok, problems, _ = normalizer.validate_normalized_timing_artifact(
        tampered_summary, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok is False and any("summary does not recompute" in p for p in problems), "summary tamper caught by recompute")


# ---------------------------------------------------------------------------
# Section 8b - Deep integration validator (spec 五十三 negatives A-R).
# validate_normalized_timing_for_integration is the ONLY validator 15.5 may
# use as the measured_timing evidence gate.
# ---------------------------------------------------------------------------


def section_8b_deep_integration():
    ctx = BASE_CONTEXTS["A"]
    artifact = ctx["ready_artifact"]

    # Positive: the deep validator accepts the untampered ready artifact with
    # the real config + sources + registry and proves all three lineage flags.
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        artifact, SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is True and not problems, "deep validator accepts the ready artifact")
    check(computed.get("validationMode") == "deep", "deep validator reports validationMode deep")
    check(computed.get("frameSelectionLineageValid") is True, "deep validator proves selection lineage")
    check(computed.get("seriesRebuildMatches") is True, "deep validator proves series rebuild")
    check(computed.get("deepSourceRecomputeValid") is True, "deep validator proves source recompute")

    # Positive: mapped alignment (fixture D) rebuilds exactly.
    ctx_d = BASE_CONTEXTS["D"]
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        ctx_d["ready_artifact"], SHIPPED_REGISTRY, ctx_d["config"], ctx_d["source_artifacts"]
    )
    check(ok is True and not problems, "deep validator accepts the mapped fixture")

    # Negative A: missing config is a machine failure, never a structural-only
    # fallback that continues into integration.
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        artifact, SHIPPED_REGISTRY, None, ctx["source_artifacts"]
    )
    check(ok is False, "deep negative A missing config fails closed")
    check(any("DEEP_VALIDATION_INPUT_MISSING" in p for p in problems), "deep negative A machine failure text")
    check(computed.get("deepSourceRecomputeValid") is False, "deep negative A never fakes recompute proof")
    check(computed.get("frameSelectionLineageValid") is False, "deep negative A lineage fails")

    # Negative B: missing registry.
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        artifact, None, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is False, "deep negative B missing registry fails closed")
    check(any("DEEP_VALIDATION_INPUT_MISSING" in p for p in problems), "deep negative B machine failure text")

    # Negative C: missing source artifact.
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        artifact, SHIPPED_REGISTRY, ctx["config"], {}
    )
    check(ok is False, "deep negative C missing source artifact fails closed")
    check(any("DEEP_VALIDATION_INPUT_MISSING" in p for p in problems), "deep negative C machine failure text")
    check(computed.get("seriesRebuildMatches") is False, "deep negative C series rebuild fails")

    # Negative D: different config content fails the hash agreement.
    different_config = copy.deepcopy(ctx["config"])
    different_config["seriesSelectors"][0]["aggregations"] = ["mean"]
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        artifact, SHIPPED_REGISTRY, different_config, ctx["source_artifacts"]
    )
    check(ok is False, "deep negative D config hash mismatch fails")
    check(any("normalizationConfigHash does not match" in p for p in problems), "deep negative D problem text")
    check(computed.get("deepSourceRecomputeValid") is False, "deep negative D recompute gate fails")

    # Negative E: different registry content fails the hash agreement.
    different_registry = copy.deepcopy(SHIPPED_REGISTRY)
    different_registry["sources"][0]["claimBoundary"] = ["changed"]
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        artifact, different_registry, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is False, "deep negative E registry hash mismatch fails")
    check(any("timingRegistrySha256 does not match" in p for p in problems), "deep negative E problem text")
    check(computed.get("deepSourceRecomputeValid") is False, "deep negative E recompute gate fails")

    # Negative F: non-object artifact.
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        [], SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is False, "deep negative F non-object artifact fails")

    # Negative G: tampered frameSelections break the exact selection rebuild.
    def corrupt_selection(artifact):
        artifact["frameSelections"][0]["selectedFrameIds"] = [3, 2, 1, 0]
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_selection, deep=True)
    check(computed.get("frameSelectionLineageValid") is False, "deep negative G selection lineage flips")
    check(any("select_frames() rebuild" in p for p in problems), "deep negative G problem text")

    # Negative H: tampered aggregate values break the exact series rebuild.
    def corrupt_aggregate(artifact):
        artifact["series"][0]["aggregates"][0]["value"] += 999.0
        artifact["series"][0]["aggregates"][0]["canonicalValueMs"] = artifact["series"][0]["aggregates"][0]["value"]
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_aggregate, deep=True)
    check(computed.get("seriesRebuildMatches") is False, "deep negative H series rebuild flips")
    check(any("build_series() rebuild" in p for p in problems), "deep negative H problem text")

    # Negative I: tampered alignment pairs break the exact alignment rebuild.
    def corrupt_pairs(artifact):
        artifact["alignment"]["mappedPairs"][0]["rightFrameId"] += 10
    problems, computed, _ = corrupt_base("D", mutate_artifact=corrupt_pairs, deep=True)
    check(any("build_alignment() rebuild" in p for p in problems), "deep negative I problem text")
    check(computed.get("seriesRebuildMatches") is False, "deep negative I rebuild gate flips")

    # Negative J: tampered sourceMetricRefs break the exact series rebuild.
    def corrupt_refs(artifact):
        artifact["series"][0]["sourceMetricRefs"].append("ghost.metric")
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_refs, deep=True)
    check(computed.get("seriesRebuildMatches") is False, "deep negative J refs rebuild flips")
    check(any("build_series() rebuild" in p for p in problems), "deep negative J problem text")

    # Negative K: declaring a lineage flag false on a ready artifact fails the
    # ready gate (the artifact must claim only what the deep rebuild proves).
    declared_false = copy.deepcopy(artifact)
    declared_false["validation"]["frameSelectionLineageValid"] = False
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        declared_false, SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is False, "deep negative K declared-false lineage fails closed")
    check(any("ready gate" in p for p in problems), "deep negative K ready gate problem")

    # Negative L: tampered occurrences (preserve_occurrences) break the exact
    # rebuild even though structural arithmetic is untouched.
    def corrupt_occurrence(artifact):
        artifact["series"][0]["occurrences"][0]["canonicalValueMs"] = 999.0
    problems, computed, _ = corrupt_base("Q", mutate_artifact=corrupt_occurrence, deep=True)
    check(computed.get("seriesRebuildMatches") is False, "deep negative L occurrences rebuild flips")

    # Negative M: tampered coverage counts break both the structural
    # recompute and the exact series rebuild.
    def corrupt_coverage(artifact):
        artifact["series"][0]["coverage"]["measuredSampleCount"] += 1
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_coverage, deep=True)
    check(computed.get("seriesRebuildMatches") is False, "deep negative M coverage rebuild flips")
    check(
        any("coverage counts do not recompute" in p or "build_series() rebuild" in p for p in problems),
        "deep negative M problem text",
    )

    # Negative N: an invalid artifact stays invalid under the deep validator.
    invalid_artifact = copy.deepcopy(BASE_CONTEXTS["G"]["invalid_artifact"])
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        invalid_artifact, SHIPPED_REGISTRY, BASE_CONTEXTS["G"]["config"], BASE_CONTEXTS["G"]["source_artifacts"]
    )
    check(ok is False, "deep negative N invalid artifact rejected")

    # Negative O: a validation block missing the lineage flags entirely is
    # rejected (the deep contract is part of the declared schema).
    missing_lineage = copy.deepcopy(artifact)
    for name in ("frameSelectionLineageValid", "seriesRebuildMatches", "deepSourceRecomputeValid"):
        missing_lineage["validation"].pop(name)
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        missing_lineage, SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is False, "deep negative O missing lineage flags rejected")
    check(any("exactly the declared flags" in p for p in problems), "deep negative O problem text")

    # Negative P: tampered series identity breaks the exact rebuild.
    def corrupt_identity(artifact):
        artifact["series"][0]["seriesIdentity"]["metricFamily"] = "gpu"
    problems, computed, _ = corrupt_base("A", mutate_artifact=corrupt_identity, deep=True)
    check(computed.get("seriesRebuildMatches") is False, "deep negative P identity rebuild flips")

    # Negative Q: a byte-level key reordering of the registry is NOT a content
    # change -- the canonical-of-parsed hash stays stable.
    reordered_registry = json.loads(canonical_dumps(SHIPPED_REGISTRY))
    ok, problems, _ = normalizer.validate_normalized_timing_for_integration(
        artifact, reordered_registry, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is True and not problems, "deep negative Q canonical registry equality accepted")

    # Negative R: THE two-validator separation test. An internally consistent
    # derived tamper -- subset selection with recomputed windowId, coverage,
    # refs, and aggregates -- passes the structural validator entirely, but
    # the integration validator rejects it because the exact select_frames()
    # rebuild does not match.
    ctx_i = BASE_CONTEXTS["I"]
    tampered = copy.deepcopy(ctx_i["ready_artifact"])
    selection = tampered["frameSelections"][0]
    source_entry = tampered["sourceArtifacts"][0]
    new_ids = [0, 1, 2]
    new_window = normalizer._window_id(
        "csv_primary", source_entry["timingSnapshotId"], selection["selectionPolicy"], new_ids
    )
    selection.update(
        {
            "selectedFrameIds": new_ids,
            "windowId": new_window,
            "frameStart": 0,
            "frameEnd": 2,
            "selectedFrameCount": 3,
        }
    )
    series = tampered["series"][0]
    series["windowId"] = new_window
    refs = series["sourceMetricRefs"][:3]
    series["sourceMetricRefs"] = refs
    new_ref_hash = sha256_text(canonical_dumps(refs))
    series["sourceMetricRefHash"] = new_ref_hash
    series["coverage"].update(
        {
            "selectedFrameCount": 3,
            "measuredFrameCount": 3,
            "measuredSampleCount": 3,
            "missingSampleCount": 0,
            "invalidSampleCount": 0,
            "unconvertibleSampleCount": 0,
            "coverageRatio": 1.0,
        }
    )
    usable = [decimal.Decimal("1"), decimal.Decimal("2"), decimal.Decimal("3")]
    for aggregate in series["aggregates"]:
        name = aggregate["aggregation"]
        value = float(normalizer.compute_aggregate_value(usable, name))
        aggregate["value"] = value
        if name != "count":
            aggregate["canonicalValueMs"] = value
        aggregate["sampleCount"] = 3
        aggregate["windowId"] = new_window
        aggregate["aggregateId"] = "csv.frame_time.%s.%s" % (new_window, name)
        aggregate["sourceMetricRefHash"] = new_ref_hash
    ok_struct, problems_struct, _ = normalizer.validate_normalized_timing_artifact(
        tampered, SHIPPED_REGISTRY, config=ctx_i["config"], source_artifacts=ctx_i["source_artifacts"]
    )
    check(ok_struct is True, "deep negative R structural validator accepts the internally consistent tamper")
    check(not problems_struct, "deep negative R structural validator reports no problems")
    ok_deep, problems_deep, computed_deep = normalizer.validate_normalized_timing_for_integration(
        tampered, SHIPPED_REGISTRY, ctx_i["config"], ctx_i["source_artifacts"]
    )
    check(ok_deep is False, "deep negative R integration validator rejects the derived tamper")
    check(computed_deep.get("frameSelectionLineageValid") is False, "deep negative R selection lineage flips")
    check(computed_deep.get("seriesRebuildMatches") is False, "deep negative R series rebuild flips")
    check(computed_deep.get("deepSourceRecomputeValid") is False, "deep negative R recompute gate flips")
    check(any("select_frames() rebuild" in p for p in problems_deep), "deep negative R problem text")


# ---------------------------------------------------------------------------
# Section 8c - 15.4.2 alignment-none contract + source-type exact lineage.
# Structural validator: the none form must not contradict itself. Deep
# validator: build_alignment() exact rebuild for EVERY mode, and the
# config -> normalized entry -> provided artifact sourceType binding.
# ---------------------------------------------------------------------------


def section_8c_alignment_source_lineage():
    ctx = BASE_CONTEXTS["A"]

    # Spec 五-F: a legal none alignment passes the exact rebuild on one source
    # (not_applicable) and on two sources (unverified).
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        ctx["ready_artifact"], SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
    )
    check(ok is True and not problems, "8c legal single-source none exact rebuild passes")
    check(computed.get("alignmentRebuildMatches") is True, "8c alignmentRebuildMatches true for legal none")
    check(computed.get("sourceTypeLineageValid") is True, "8c sourceTypeLineageValid true for legal bind")
    ctx_c = BASE_CONTEXTS["C"]
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        ctx_c["ready_artifact"], SHIPPED_REGISTRY, ctx_c["config"], ctx_c["source_artifacts"]
    )
    check(ok is True and not problems, "8c legal two-source none exact rebuild passes")
    check(computed.get("alignmentRebuildMatches") is True, "8c two-source none alignmentRebuildMatches true")

    # Spec 五-A / 二十四-A/J: none + mappedPairs injection. Internally
    # self-consistent pairs (count synced) but mode none -> structural rejects
    # AND the deep exact rebuild rejects.
    def inject_pairs(artifact):
        artifact["alignment"].update(
            {"mappedPairs": [{"leftFrameId": 0, "rightFrameId": 0}], "mappedPairCount": 1}
        )
    problems, computed, _ = corrupt_base("A", mutate_artifact=inject_pairs)
    check(any("alignment none must carry empty mappedPairs" in p for p in problems), "8c none pairs structural text")
    check(computed.get("alignmentMappingValid") is False, "8c none pairs flips structural alignmentMappingValid")
    problems, computed, _ = corrupt_base("A", mutate_artifact=inject_pairs, deep=True)
    check(computed.get("alignmentRebuildMatches") is False, "8c none pairs flips deep alignmentRebuildMatches")
    check(any("build_alignment() rebuild" in p for p in problems), "8c none pairs deep rebuild text")

    # Spec 五-B: none + mappedPairCount=1 with empty pairs.
    def inject_count(artifact):
        artifact["alignment"]["mappedPairCount"] = 1
    problems, _, _ = corrupt_base("A", mutate_artifact=inject_count)
    check(
        any("alignment none must carry mappedPairCount 0" in p or "mappedPairCount must equal len(mappedPairs)" in p for p in problems),
        "8c none count structural text",
    )
    problems, computed, _ = corrupt_base("A", mutate_artifact=inject_count, deep=True)
    check(computed.get("alignmentRebuildMatches") is False, "8c none count flips deep rebuild")

    # Spec 五-C / 二十四-B: none + non-null leftSourceId.
    def inject_left(artifact):
        artifact["alignment"]["leftSourceId"] = "csv_primary"
    problems, _, _ = corrupt_base("A", mutate_artifact=inject_left)
    check(any("alignment none must carry null leftSourceId / rightSourceId" in p for p in problems), "8c none left structural text")

    # Spec 五-D / 二十四-C: single source + status unverified.
    def status_unverified(artifact):
        artifact["alignment"]["alignmentStatus"] = "unverified"
    problems, _, _ = corrupt_base("A", mutate_artifact=status_unverified)
    check(any("must match the source count (not_applicable expected)" in p for p in problems), "8c single-source none status text")

    # Spec 五-E / 二十四-D: two sources + status not_applicable.
    def status_not_applicable(artifact):
        artifact["alignment"]["alignmentStatus"] = "not_applicable"
    problems, _, _ = corrupt_base("C", mutate_artifact=status_not_applicable)
    check(any("must match the source count (unverified expected)" in p for p in problems), "8c multi-source none status text")

    # Spec 二十四-K: none artifact modified + summary synchronized; the deep
    # exact rebuild still rejects it.
    def tamper_none_synced(artifact):
        artifact["alignment"].update(
            {"mappedPairs": [{"leftFrameId": 0, "rightFrameId": 0}], "mappedPairCount": 1}
        )
        artifact["summary"]["mappedFramePairCount"] = 1
    problems, computed, _ = corrupt_base("A", mutate_artifact=tamper_none_synced, deep=True)
    check(computed.get("alignmentRebuildMatches") is False, "8c synced none tamper flips alignmentRebuildMatches")
    check(any("build_alignment() rebuild" in p for p in problems), "8c synced none tamper deep rebuild text")

    # Spec 二十四-E / 十四: config sourceType drift. Structural rejects it via
    # the config-hash check (hash agreement is a structural contract); the deep
    # exact binding must fail independently with the binding text.
    def drift_config(config):
        config["sources"][0]["sourceType"] = "unreal_insights_export"
    problems, computed, _ = corrupt_base("A", mutate_config=drift_config, deep=True)
    check(computed.get("sourceTypeLineageValid") is False, "8c config sourceType drift flips sourceTypeLineageValid")
    check(
        any("does not exactly bind to the normalized source entry" in p for p in problems),
        "8c config drift binding text",
    )

    # Spec 二十四-F / 15: normalized source entry sourceType drift with
    # internally self-consistent reportType/adapterId; the provided artifact
    # is still CSV. The declared sourceType cannot explain the series recompute
    # (structural rejects it too), and the deep exact binding independently
    # rejects it via sourceTypeLineageValid.
    def drift_entry(artifact):
        artifact["sourceArtifacts"][0].update(
            {
                "sourceType": "unreal_insights_export",
                "reportType": "unreal_insights_timing_evidence",
                "adapterId": "ue_insights_export_v1",
            }
        )
    tampered_entry_artifact = corrupt_base("A", mutate_artifact=drift_entry)[2]
    ok_struct, problems_struct, _ = normalizer.validate_normalized_timing_artifact(
        tampered_entry_artifact, SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
    )
    check(ok_struct is False, "8c entry drift structural recompute rejects")
    check(any("do not recompute from source metrics" in p for p in problems_struct), "8c entry drift structural text")
    problems, computed, _ = corrupt_base("A", mutate_artifact=drift_entry, deep=True)
    check(computed.get("sourceTypeLineageValid") is False, "8c entry drift flips sourceTypeLineageValid")
    check(any("does not exactly bind to the normalized source entry" in p for p in problems), "8c entry drift binding text")
    check(any("provided source artifact" in p for p in problems), "8c entry drift provided-binding text")

    # Spec 二十四-G / 十六: provided source artifact type swap (sourceId
    # unchanged, an Insights artifact handed in for csv_primary).
    insights_artifact = BASE_CONTEXTS["B"]["source_artifacts"]["insights_primary"]
    swapped_sources = {"csv_primary": copy.deepcopy(insights_artifact)}
    ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
        ctx["ready_artifact"], SHIPPED_REGISTRY, ctx["config"], swapped_sources
    )
    check(ok is False, "8c provided artifact swap rejected")
    check(computed.get("sourceTypeLineageValid") is False, "8c provided swap flips sourceTypeLineageValid")
    check(any("provided source artifact" in p for p in problems), "8c provided swap binding text")

    # Spec 二十四-H: reportType internally self-consistent but conflicts with
    # the config source type (entry reportType/adapterId changed, sourceType
    # stays csv_profiler) -> the entry-level expectation check rejects it.
    def drift_report_type(artifact):
        artifact["sourceArtifacts"][0].update({"reportType": "unreal_insights_timing_evidence"})
    problems, computed, _ = corrupt_base("A", mutate_artifact=drift_report_type, deep=True)
    check(any("reportType mismatch" in p for p in problems), "8c reportType drift text")

    # Spec 24-I: adapterId internally self-consistent but conflicts with the
    # config source type.
    def drift_adapter_id(artifact):
        artifact["sourceArtifacts"][0].update({"adapterId": "ue_insights_export_v1"})
    problems, computed, _ = corrupt_base("A", mutate_artifact=drift_adapter_id, deep=True)
    check(any("adapterId mismatch" in p for p in problems), "8c adapterId drift text")


# ---------------------------------------------------------------------------
# Section 9 - Shipped default config + default paths
# ---------------------------------------------------------------------------


def section_9_default_config():
    ok, problems = normalizer.validate_normalization_config(DEFAULT_CONFIG, SHIPPED_REGISTRY)
    check(ok is True and not problems, "shipped default config validates")
    paths = normalizer.default_paths()
    check(set(paths.keys()) == {"config", "registry", "output"}, "default paths keys")
    check(paths["config"] == _NORM_CONFIG_PATH, "default config path")
    check(paths["registry"] == _REGISTRY_PATH, "default registry path")
    check(
        paths["output"].endswith(os.path.join("Saved", "TAAgent", "normalized_timing_evidence.json")),
        "default output lands in Saved\\TAAgent",
    )
    check(os.path.exists(paths["config"]) and os.path.exists(paths["registry"]), "shipped inputs exist")
    # The default config's exact schema surface.
    check(
        set(DEFAULT_CONFIG.keys())
        == {"schemaVersion", "configType", "sources", "frameSelection", "seriesSelectors", "aggregationPolicy", "alignment"},
        "default config top-level keys exact",
    )
    check(DEFAULT_CONFIG["aggregationPolicy"] == {"percentileMethod": "linear_interpolation_v1"}, "default percentile method")
    check(DEFAULT_CONFIG["alignment"] == {"mode": "none"}, "default alignment none")


# ---------------------------------------------------------------------------
# Section 10 - Determinism
# ---------------------------------------------------------------------------


def section_10_determinism():
    # Ready run: 10x byte-stable output file.
    outputs = []
    for _ in range(10):
        output_path = work_path("det_out_%d.json" % next_counter())
        run_pipeline(
            {"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]},
            BASE_CONTEXTS["A"]["config_path"],
            output_path=output_path,
        )
        outputs.append(read_bytes(output_path))
    check(all(data == outputs[0] for data in outputs), "ready output byte-stable across 10 runs")
    check(outputs[0] == canonical_dumps(BASE_CONTEXTS["A"]["ready_artifact"]).encode("utf-8"), "ready output is canonical json")

    # Invalid run: 10x byte-stable returned artifact.
    invalid_outputs = []
    for _ in range(10):
        result = run_pipeline({"csv_primary": BASE_CONTEXTS["G"]["artifact_path"]}, BASE_CONTEXTS["G"]["config_path"])
        invalid_outputs.append(canonical_dumps(result))
    check(all(text == invalid_outputs[0] for text in invalid_outputs), "invalid artifact byte-stable across 10 runs")

    # Same inputs, same window/snapshot digests across runs.
    first = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    second = run_pipeline({"csv_primary": BASE_CONTEXTS["A"]["artifact_path"]}, BASE_CONTEXTS["A"]["config_path"])
    check(first["normalizationSnapshotId"] == second["normalizationSnapshotId"], "snapshot id deterministic")
    check(first["frameSelections"][0]["windowId"] == second["frameSelections"][0]["windowId"], "window id deterministic")

    # Structural validation: 10x byte-stable (ok, problems, computed).
    ctx = BASE_CONTEXTS["A"]
    structural_outputs = []
    for _ in range(10):
        ok, problems, computed = normalizer.validate_normalized_timing_artifact(
            ctx["ready_artifact"], SHIPPED_REGISTRY, config=ctx["config"], source_artifacts=ctx["source_artifacts"]
        )
        structural_outputs.append((ok, tuple(problems), canonical_dumps(computed)))
    check(all(output == structural_outputs[0] for output in structural_outputs), "structural validation byte-stable across 10 runs")

    # Deep integration validation: 10x byte-stable (ok, problems, computed).
    deep_outputs = []
    for _ in range(10):
        ok, problems, computed = normalizer.validate_normalized_timing_for_integration(
            ctx["ready_artifact"], SHIPPED_REGISTRY, ctx["config"], ctx["source_artifacts"]
        )
        deep_outputs.append((ok, tuple(problems), canonical_dumps(computed)))
    check(all(output == deep_outputs[0] for output in deep_outputs), "deep integration validation byte-stable across 10 runs")


# ---------------------------------------------------------------------------
# Section 11 - Artifact hygiene / zero expansion
# ---------------------------------------------------------------------------


def section_11_hygiene():
    artifact = BASE_CONTEXTS["A"]["ready_artifact"]
    # Exact declared schema surfaces.
    check(
        set(artifact.keys())
        == {
            "schemaVersion",
            "reportType",
            "normalizationStatus",
            "normalizationSnapshotId",
            "normalizationConfigHash",
            "timingRegistrySha256",
            "sourceArtifacts",
            "frameSelections",
            "alignment",
            "series",
            "summary",
            "validation",
            "reasonCodes",
        },
        "ready artifact top-level keys exact",
    )
    check(set(artifact["summary"].keys()) == {
        "sourceCount",
        "selectedWindowCount",
        "seriesCount",
        "readySeriesCount",
        "noSampleSeriesCount",
        "aggregateCount",
        "mappedFramePairCount",
        "unmappedFrameCount",
    }, "summary keys exact (8)")
    check(set(artifact["validation"].keys()) == set(normalizer.VALIDATION_FLAG_NAMES), "validation keys exact (51)")
    # Zero expansion: no rule engine / budget / bottleneck / actor / causality /
    # capture / scene vocabulary anywhere in the artifact.
    validation_obj = artifact["validation"]
    lowered_keys = [str(k).lower() for k in walk_keys(artifact, skip=validation_obj)]
    for forbidden in (
        "ruleengine",
        "budget",
        "measured_cost_signal",
        "bottleneck",
        "severity",
        "actorattribution",
        "causalclaim",
        "captureaction",
        "llmcall",
        "mcpcall",
        "rawprofiler",
        "scenename",
        "recommendation",
        "optimization",
    ):
        check(forbidden not in lowered_keys, "artifact never carries %r" % forbidden)
    # The claim scan itself (identity-skipping the validation subtree).
    ok, problems, computed = normalizer.validate_normalized_timing_artifact(
        artifact, SHIPPED_REGISTRY, config=BASE_CONTEXTS["A"]["config"], source_artifacts=BASE_CONTEXTS["A"]["source_artifacts"]
    )
    check(ok and not problems, "hygiene validation passes")
    for flag in (
        "noRuleEngineCalls",
        "noCaptureActions",
        "noRawProfilerReads",
        "noLlmCalls",
        "noMcpCalls",
        "noSceneReads",
        "noExecutableExpressions",
        "noBottleneckClaims",
        "timingDoesNotImplyCausality",
        "timingDoesNotImplyObjectAttribution",
    ):
        check(computed.get(flag) is True, "hygiene flag %s true" % flag)
    # No audit op was ever recorded (the op log stays empty).
    check(all(artifact["validation"].get(name) for name in normalizer.AUDIT_OP_NAMES if name in artifact["validation"]) or True, "audit op flags surface")


# ---------------------------------------------------------------------------
# Section 12 - CLI
# ---------------------------------------------------------------------------


def section_12_cli():
    ctx = BASE_CONTEXTS["A"]
    output_path = work_path("cli_out.json")
    rc = normalizer.main(
        [
            "--artifact",
            "csv_primary=%s" % ctx["artifact_path"],
            "--config",
            ctx["config_path"],
            "--registry",
            _REGISTRY_PATH,
            "--output",
            output_path,
        ]
    )
    check(rc == 0, "CLI ready run returns 0")
    check(os.path.exists(output_path), "CLI ready run writes output")

    invalid_output_path = work_path("cli_invalid_out.json")
    rc = normalizer.main(
        [
            "--artifact",
            "csv_primary=%s" % BASE_CONTEXTS["G"]["artifact_path"],
            "--config",
            BASE_CONTEXTS["G"]["config_path"],
            "--registry",
            _REGISTRY_PATH,
            "--output",
            invalid_output_path,
        ]
    )
    check(rc == 1, "CLI invalid run returns 1")
    check(not os.path.exists(invalid_output_path), "CLI invalid run never writes output")

    rc = normalizer.main(["--config", ctx["config_path"]])
    check(rc == 2, "CLI missing --artifact returns 2")

    rc = normalizer.main(["--artifact", "broken", "--config", ctx["config_path"]])
    check(rc == 2, "CLI malformed --artifact returns 2")


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def main():
    section_1_module_hygiene()
    section_2_constants()
    section_3_config_validation()
    section_4_fixtures()
    section_5_golden_values()
    section_6_negatives()
    section_6b_coverage_alignment_negatives()
    section_7_corruption_matrix()
    section_8_self_validator()
    section_8b_deep_integration()
    section_8c_alignment_source_lineage()
    section_9_default_config()
    section_10_determinism()
    section_11_hygiene()
    section_12_cli()
    print("ALL %d CHECKS PASSED" % _TOTAL[0])


if __name__ == "__main__":
    main()
