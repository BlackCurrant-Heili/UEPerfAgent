"""Stage 15.2 CSV Profiler Adapter - test matrix.

Covers: contract reuse (15.1 is the only timing schema), live registry
re-validation, exact adapter-config schema, parseConfigHash / source /
config / registry provenance and stability, deterministic stdlib CSV
parsing (encoding / delimiter / quoting / BOM / CRLF / LF / empty rows /
repeated header), frame identity modes, uniqueness and ordering, strict
Decimal numeric parsing (zero / missing / malformed / NaN / Inf /
negative / units), GPU conditional availability and coverage, per-frame
sample-only metrics validated through timing_evidence.validate_metric,
fail-closed invalid artifacts, computed validation flags, negative
regressions A-X, valid fixture matrix, and 10x byte-stable determinism.

Fixtures are created by this test file itself; no real project CSV, no
capture, no Insights, no MCP, no scene, no RDC is ever touched.
"""

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile

ADAPTER_PATH = r"G:\UnrealProject\Srpg\Tools\TAAgent\csv_profiler_adapter.py"
CONFIG_PATH = r"G:\UnrealProject\Srpg\Tools\TAAgent\csv_profiler_adapter_config.json"
REGISTRY_PATH = r"G:\UnrealProject\Srpg\Tools\TAAgent\timing_source_registry.json"

checks = []
failures = []


def check(label, ok, detail=""):
    checks.append(label)
    if not ok:
        failures.append(label + (": " + detail if detail else ""))
        print("FAIL %s %s" % (label, detail))
    else:
        print("ok   %s %s" % (label, detail))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


adapter = load_module("csv_profiler_adapter_under_test", ADAPTER_PATH)
te = load_module("timing_evidence_for_recompute", REGISTRY_PATH.replace("timing_source_registry.json", "timing_evidence.py"))
REGISTRY = load_json(REGISTRY_PATH)
DEFAULT_CONFIG = load_json(CONFIG_PATH)
ADAPTER_SOURCE = read_text(ADAPTER_PATH).lower()
CONFIG_SOURCE = read_text(CONFIG_PATH)

TMP = tempfile.mkdtemp(prefix="taagent_152_")
counter = [0]


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def write_bytes(path, data):
    with open(path, "wb") as handle:
        handle.write(data)


def write_json(path, payload):
    write_text(path, canonical_dumps(payload))


def tmp_path(kind):
    counter[0] += 1
    return os.path.join(TMP, "%s_%03d" % (kind, counter[0]))


def make_config(**mutations):
    config = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in mutations.items():
        config[key] = value
    return config


def run_csv(csv_text, config=None, config_mutations=None, registry_path=REGISTRY_PATH, encoding="utf-8", as_bytes=None):
    """Run the adapter on a synthetic CSV. Returns (artifact, csv_path, config_path, config)."""
    csv_path = tmp_path("csv")
    if as_bytes is not None:
        write_bytes(csv_path, as_bytes)
    else:
        write_text(csv_path, csv_text)
    config_path = tmp_path("cfg")
    if config is None:
        config = make_config(**(config_mutations or {}))
    write_json(config_path, config)
    return adapter.run_adapter(csv_path, config_path, registry_path), csv_path, config_path, config


def artifact_strings(payload):
    strings = []
    if isinstance(payload, dict):
        for child in payload.values():
            strings.extend(artifact_strings(child))
    elif isinstance(payload, list):
        for child in payload:
            strings.extend(artifact_strings(child))
    elif isinstance(payload, str):
        strings.append(payload)
    return strings


# ---------------------------------------------------------------------------
# Section 1: hygiene and contract reuse
# ---------------------------------------------------------------------------

check("hygiene: adapter import scan clean", adapter._import_scan() is True)
check("hygiene: adapter source has no joined scene token", "oceanplane" not in ADAPTER_SOURCE)
check("hygiene: adapter source has no capture-number token", "0828" not in ADAPTER_SOURCE)
check("hygiene: adapter source has no frame-budget literal", "16.6" not in ADAPTER_SOURCE and "33.3" not in ADAPTER_SOURCE)
check("hygiene: config has no frame-budget literal", "16.6" not in CONFIG_SOURCE and "33.3" not in CONFIG_SOURCE)
check("hygiene: adapter module never imports pandas at load time", "pandas" not in sys.modules)
check(
    "contract: adapter loads timing_evidence as its contract module",
    getattr(adapter.timing_evidence, "__name__", None) == "timing_evidence",
)
check(
    "contract: canonical enums are aliases of timing_evidence (no second schema)",
    adapter.METRIC_FAMILIES is adapter.timing_evidence.METRIC_FAMILIES
    and adapter.DURATION_SEMANTICS is adapter.timing_evidence.DURATION_SEMANTICS
    and adapter.FRAME_ID_TYPES is adapter.timing_evidence.FRAME_ID_TYPES
    and adapter.MEASUREMENT_KINDS is adapter.timing_evidence.MEASUREMENT_KINDS
    and adapter.UNITS is adapter.timing_evidence.UNITS
    and adapter.TIME_UNITS is adapter.timing_evidence.TIME_UNITS
    and adapter.FAMILY_CLOCK_DOMAIN is adapter.timing_evidence.FAMILY_CLOCK_DOMAIN,
)
check(
    "contract: adapter reuses validate_registry / validate_metric / timing_snapshot_id",
    "timing_evidence.validate_registry" in ADAPTER_SOURCE
    and "timing_evidence.validate_metric" in ADAPTER_SOURCE
    and "timing_evidence.timing_snapshot_id" in ADAPTER_SOURCE,
)
check(
    "contract: adapter does not redefine the canonical metric families",
    "METRIC_FAMILIES = (" not in ADAPTER_SOURCE,
)
check(
    "contract: adapter does not redefine the clock-domain table",
    "FAMILY_CLOCK_DOMAIN = {" not in ADAPTER_SOURCE,
)
check("contract: reason codes are exactly the declared 20", len(adapter.REASON_CODES) == 20)
check("contract: validation flags are exactly the declared 37", len(adapter.VALIDATION_FLAG_NAMES) == 37)

# ---------------------------------------------------------------------------
# Section 2: valid fixture 1 - CPU + GPU (the canonical fixture)
# ---------------------------------------------------------------------------

FIXTURE_GPU_CSV = (
    "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n"
    "0,16.0,8.0,6.0,2.0,11.0\n"
    "1,17.0,9.0,6.5,2.5,12.0\n"
)

artifact, csv_path, cfg_path, cfg = run_csv(FIXTURE_GPU_CSV)
check("fixture1: artifactStatus ready", artifact["artifactStatus"] == "ready", str(artifact["reasonCodes"]))
check("fixture1: reasonCodes exactly READY", artifact["reasonCodes"] == ["CSV_TIMING_EVIDENCE_READY"])
check("fixture1: schemaVersion 1 / reportType", artifact["schemaVersion"] == 1 and artifact["reportType"] == "csv_profiler_timing_evidence")
check("fixture1: alignmentStatus unverified", artifact["alignmentStatus"] == "unverified")
check("fixture1: 2 frames", len(artifact["frames"]) == 2)
check("fixture1: 10 metrics", artifact["summary"]["metricCount"] == 10)
check("fixture1: parsedRecordCount 2 / frameCount 2", artifact["summary"]["parsedRecordCount"] == 2 and artifact["summary"]["frameCount"] == 2)
check("fixture1: measuredDurationCount 10", artifact["summary"]["measuredDurationCount"] == 10)
check("fixture1: missingDurationCount 0", artifact["summary"]["missingDurationCount"] == 0)
check("fixture1: counterCount 0 / percentageCount 0", artifact["summary"]["counterCount"] == 0 and artifact["summary"]["percentageCount"] == 0)
check("fixture1: configuredColumnCount 5 / available 5 / missingOptional 0", artifact["summary"]["configuredColumnCount"] == 5 and artifact["summary"]["availableColumnCount"] == 5 and artifact["summary"]["missingOptionalColumnCount"] == 0)
check("fixture1: gpuTimingAvailable true", artifact["summary"]["gpuTimingAvailable"] is True and artifact["availability"]["gpuTimingAvailable"] is True)
check("fixture1: gpu coverage 2 measured / 0 missing", artifact["availability"]["gpuTimingCoverage"] == {"measuredSamples": 2, "missingSamples": 0})
check("fixture1: all 37 validation flags true", all(artifact["validation"].values()) is True, str([k for k, v in artifact["validation"].items() if not v]))
check("fixture1: sourceRecordIndex follows CSV record order", [f["sourceRecordIndex"] for f in artifact["frames"]] == [1, 2])
check("fixture1: frame ids and type", [f["frameId"] for f in artifact["frames"]] == [0, 1] and all(f["frameIdType"] == "csv_frame_index" for f in artifact["frames"]))
check("fixture1: frameIdentity echoed", artifact["frameIdentity"] == cfg["frameIdentity"])
check(
    "fixture1: metric ids follow config column order",
    [m["metricId"] for m in artifact["frames"][0]["metrics"]]
    == [
        "csv.frame_time.frame.0",
        "csv.game_thread.frame.0",
        "csv.render_thread.frame.0",
        "csv.rhi_thread.frame.0",
        "csv.gpu.frame.0",
    ],
)
first_frame_time = artifact["frames"][0]["metrics"][0]
check("fixture1: ms identity conversion", first_frame_time["rawValue"] == 16.0 and first_frame_time["canonicalValueMs"] == 16.0 and first_frame_time["conversionStatus"] == "exact")
check("fixture1: frame family clock domain", first_frame_time["clockDomain"] == "frame_duration" and first_frame_time["metricFamily"] == "frame")
check("fixture1: durationSemantic frame_total", first_frame_time["durationSemantic"] == "frame_total")
check("fixture1: gpu family clock domain", artifact["frames"][0]["metrics"][4]["clockDomain"] == "gpu_duration")
check("fixture1: per-frame sample contract", all(m["aggregation"] == "sample" and m["sampleCount"] == 1 for f in artifact["frames"] for m in f["metrics"]))
check(
    "fixture1: frameRange is a single-frame window matching the frame id",
    all(
        m["frameRange"] == {"frameIdType": "csv_frame_index", "frameStart": f["frameId"], "frameEnd": f["frameId"]}
        for f in artifact["frames"]
        for m in f["metrics"]
    ),
)
check("fixture1: sourceRef bound to csv adapter", all(m["sourceRef"] == "ue_csv_profiler_v1" for f in artifact["frames"] for m in f["metrics"]))
check("fixture1: measurementLevel measured_timing", all(m["measurementLevel"] == "measured_timing" for f in artifact["frames"] for m in f["metrics"]))
check(
    "fixture1: metric key set is exactly the 15.1 schema (16 required + sourceMetricKey)",
    set(first_frame_time.keys()) == set(te.METRIC_REQUIRED_FIELDS) | {"sourceMetricKey"},
    str(sorted(set(first_frame_time.keys()) ^ (set(te.METRIC_REQUIRED_FIELDS) | {"sourceMetricKey"}))),
)
check("fixture1: sourceMetricKey from column name", first_frame_time["sourceMetricKey"] == "FrameTime")
check("fixture1: name is the column name", first_frame_time["name"] == "FrameTime")
csv_bytes = FIXTURE_GPU_CSV.encode("utf-8")
check("fixture1: sourceSha256 raw bytes", artifact["source"]["sourceSha256"] == sha256_bytes(csv_bytes))
check("fixture1: byteSize raw bytes", artifact["source"]["byteSize"] == len(csv_bytes))
check("fixture1: parseConfigHash canonical config", artifact["source"]["parseConfigHash"] == sha256_text(canonical_dumps(cfg)))
check("fixture1: source identity fields", artifact["source"]["sourceType"] == "csv_profiler" and artifact["source"]["adapterId"] == "ue_csv_profiler_v1" and artifact["source"]["adapterVersion"] == 1)
check("fixture1: sourcePath recorded", artifact["source"]["sourcePath"] == csv_path)
check("fixture1: timingRegistrySha256", artifact["timingRegistrySha256"] == sha256_text(read_text(REGISTRY_PATH)))
check(
    "fixture1: timingSnapshotId equals the 15.1 contract recomputation",
    artifact["timingSnapshotId"]
    == te.timing_snapshot_id(sha256_bytes(csv_bytes), "csv_profiler", "ue_csv_profiler_v1", 1, sha256_text(canonical_dumps(cfg))),
)
check("fixture1: timingSnapshotId is 64 hex chars", len(artifact["timingSnapshotId"]) == 64 and all(c in "0123456789abcdef" for c in artifact["timingSnapshotId"]))
check("fixture1: headerColumns recorded", artifact["csvSchema"]["headerColumns"] == ["Frame", "FrameTime", "GameThread", "RenderThread", "RHIThread", "GPU"])
check("fixture1: no unused columns", artifact["csvSchema"]["unusedColumns"] == [])
check(
    "fixture1: configuredColumns recorded with presence",
    artifact["csvSchema"]["configuredColumns"]
    == [
        {"columnName": "FrameTime", "metricKey": "frame_time", "present": True, "required": True},
        {"columnName": "GameThread", "metricKey": "game_thread", "present": True, "required": True},
        {"columnName": "RenderThread", "metricKey": "render_thread", "present": True, "required": True},
        {"columnName": "RHIThread", "metricKey": "rhi_thread", "present": True, "required": True},
        {"columnName": "GPU", "metricKey": "gpu", "present": True, "required": False},
    ],
)
check("fixture1: availability columns recorded", artifact["availability"]["columns"] == [{"columnName": c["columnName"], "present": True} for c in cfg["columns"]])
check("fixture1: output does not copy raw row text (no comma in any string)", all("," not in s for s in artifact_strings(artifact)))
check("fixture1: artifact text under 100 KB", len(canonical_dumps(artifact)) < 102400, str(len(canonical_dumps(artifact))))

# ---------------------------------------------------------------------------
# Section 3: valid fixture 2/3 - CPU-only and optional-GPU-absent
# ---------------------------------------------------------------------------

CPU_ONLY_CSV = "Frame,FrameTime,GameThread,RenderThread,RHIThread\n0,16.0,8.0,6.0,2.0\n1,17.0,9.0,6.5,2.5\n"
artifact2, _, _, _ = run_csv(CPU_ONLY_CSV)
check("fixture2: CPU-only ready", artifact2["artifactStatus"] == "ready", str(artifact2["reasonCodes"]))
check(
    "fixture2: reasonCodes READY + GPU_TIMING_COLUMN_UNAVAILABLE",
    artifact2["reasonCodes"] == ["CSV_TIMING_EVIDENCE_READY", "GPU_TIMING_COLUMN_UNAVAILABLE"],
)
check("fixture2: gpuTimingAvailable false", artifact2["availability"]["gpuTimingAvailable"] is False and artifact2["summary"]["gpuTimingAvailable"] is False)
check("fixture2: gpu coverage zero", artifact2["availability"]["gpuTimingCoverage"] == {"measuredSamples": 0, "missingSamples": 0})
check("fixture2: 8 metrics, no gpu metrics fabricated", artifact2["summary"]["metricCount"] == 8 and all(m["metricFamily"] != "gpu" for f in artifact2["frames"] for m in f["metrics"]))
check("fixture2: missingOptionalColumnCount 1 / available 4", artifact2["summary"]["missingOptionalColumnCount"] == 1 and artifact2["summary"]["availableColumnCount"] == 4)
check("fixture2: GPU column availability recorded missing", any(c["columnName"] == "GPU" and c["present"] is False for c in artifact2["availability"]["columns"]))
check("fixture2: all 37 flags true despite missing GPU", all(artifact2["validation"].values()) is True)

extra_optional_cfg = make_config()
extra_optional_cfg["columns"] = copy.deepcopy(DEFAULT_CONFIG["columns"]) + [
    {
        "columnName": "DrawCount",
        "metricKey": "draw_count",
        "metricFamily": "counter",
        "measurementKind": "counter",
        "rawUnit": "count",
        "durationSemantic": "counter",
        "required": False,
    }
]
artifact3, _, _, cfg3 = run_csv(CPU_ONLY_CSV, config=extra_optional_cfg)
check("fixture3: two absent optional columns still ready", artifact3["artifactStatus"] == "ready", str(artifact3["reasonCodes"]))
check("fixture3: missingOptionalColumnCount 2", artifact3["summary"]["missingOptionalColumnCount"] == 2)
check("fixture3: no 0 ms metrics fabricated for absent columns", all(m["rawValue"] is not None for f in artifact3["frames"] for m in f["metrics"]))

# ---------------------------------------------------------------------------
# Section 4: valid fixtures - partial missing GPU, measured zero, quoted,
# BOM, CRLF, LF, relative index, empty rows, extra kinds and units
# ---------------------------------------------------------------------------

PARTIAL_GPU_CSV = (
    "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n"
    "0,16.0,8.0,6.0,2.0,11.0\n"
    "1,17.0,9.0,6.5,2.5,\n"
)
artifact4, _, _, _ = run_csv(PARTIAL_GPU_CSV)
check("fixture4: partial GPU still ready", artifact4["artifactStatus"] == "ready", str(artifact4["reasonCodes"]))
check("fixture4: gpuTimingAvailable true (>=1 measured)", artifact4["availability"]["gpuTimingAvailable"] is True)
check("fixture4: coverage 1 measured / 1 missing", artifact4["availability"]["gpuTimingCoverage"] == {"measuredSamples": 1, "missingSamples": 1})
check("fixture4: missingDurationCount 1", artifact4["summary"]["missingDurationCount"] == 1)
gpu_missing_metric = artifact4["frames"][1]["metrics"][4]
check("fixture4: empty cell is missing, not zero", gpu_missing_metric["measurementStatus"] == "missing" and gpu_missing_metric["rawValue"] is None and gpu_missing_metric["canonicalValueMs"] is None and gpu_missing_metric["conversionStatus"] == "unsupported")
check("fixture4: other frame GPU measured", artifact4["frames"][0]["metrics"][4]["measurementStatus"] == "measured" and artifact4["frames"][0]["metrics"][4]["canonicalValueMs"] == 11.0)
check("fixture4: missingNotConvertedToZero true", artifact4["validation"]["missingNotConvertedToZero"] is True)

ALL_GPU_MISSING_CSV = (
    "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n"
    "0,16.0,8.0,6.0,2.0,\n"
    "1,17.0,9.0,6.5,2.5,\n"
)
artifact16, _, _, _ = run_csv(ALL_GPU_MISSING_CSV)
check("fixture16: all-GPU-missing still ready", artifact16["artifactStatus"] == "ready", str(artifact16["reasonCodes"]))
check(
    "fixture16: gpuTimingAvailable false / coverage 0 measured 2 missing",
    artifact16["availability"]["gpuTimingAvailable"] is False
    and artifact16["availability"]["gpuTimingCoverage"] == {"measuredSamples": 0, "missingSamples": 2},
)
check(
    "fixture16: reasonCodes READY only (GPU column present, not UNAVAILABLE)",
    artifact16["reasonCodes"] == ["CSV_TIMING_EVIDENCE_READY"],
)
check(
    "fixture16: CPU metrics intact, GPU metrics missing-not-zero",
    artifact16["summary"]["metricCount"] == 10
    and artifact16["summary"]["missingDurationCount"] == 2
    and all(
        m["rawValue"] is None
        for f in artifact16["frames"]
        for m in f["metrics"]
        if m["metricFamily"] == "gpu"
    ),
)

ZERO_CSV = "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,0,0.0,6.0,2.0,0.0\n"
artifact5, _, _, _ = run_csv(ZERO_CSV)
zero_frame_time = artifact5["frames"][0]["metrics"][0]
check("fixture5: '0' is measured zero", zero_frame_time["measurementStatus"] == "measured" and zero_frame_time["rawValue"] == 0.0 and zero_frame_time["canonicalValueMs"] == 0.0)
check("fixture5: '0.0' is measured zero", artifact5["frames"][0]["metrics"][1]["canonicalValueMs"] == 0.0 and artifact5["frames"][0]["metrics"][1]["measurementStatus"] == "measured")
check("fixture5: missingDurationCount 0", artifact5["summary"]["missingDurationCount"] == 0)
check("fixture5: ready", artifact5["artifactStatus"] == "ready")

QUOTED_CSV = (
    "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n"
    '0,"16.0","8.0","6.0","2.0","11.0"\n'
)
artifact6, _, _, _ = run_csv(QUOTED_CSV)
check("fixture6: quoted numeric parses to 16.0", artifact6["artifactStatus"] == "ready" and artifact6["frames"][0]["metrics"][0]["canonicalValueMs"] == 16.0)

BOM_BYTES = b"\xef\xbb\xbf" + FIXTURE_GPU_CSV.encode("utf-8")
artifact7, _, _, cfg7 = run_csv(None, as_bytes=BOM_BYTES, config_mutations={"encoding": "utf-8-sig"})
check("fixture7: BOM stripped by utf-8-sig (first header clean)", artifact7["artifactStatus"] == "ready" and artifact7["csvSchema"]["headerColumns"][0] == "Frame")
check("fixture7: frames parse normally", len(artifact7["frames"]) == 2 and artifact7["frames"][0]["metrics"][0]["canonicalValueMs"] == 16.0)

CRLF_CSV = FIXTURE_GPU_CSV.replace("\n", "\r\n")
artifact8, _, _, _ = run_csv(CRLF_CSV)
artifact9, _, _, _ = run_csv(FIXTURE_GPU_CSV)
check("fixture8/9: CRLF and LF both ready", artifact8["artifactStatus"] == "ready" and artifact9["artifactStatus"] == "ready")
check(
    "fixture8/9: parsed metric content identical",
    [m for f in artifact8["frames"] for m in f["metrics"]]
    == [m for f in artifact9["frames"] for m in f["metrics"]],
)
check(
    "fixture8/9: sourceSha256 differs (raw bytes differ)",
    artifact8["source"]["sourceSha256"] != artifact9["source"]["sourceSha256"],
)

RELATIVE_CFG = make_config()
RELATIVE_CFG["frameIdentity"] = {"mode": "capture_relative_row_order", "frameIdType": "capture_relative_index"}
RELATIVE_CFG["columns"] = [
    copy.deepcopy(c) for c in DEFAULT_CONFIG["columns"] if c["columnName"] in ("FrameTime", "GameThread")
]
RELATIVE_CSV = "FrameTime,GameThread\n0.5,0.25\n0.6,0.30\n"
artifact10, _, _, _ = run_csv(RELATIVE_CSV, config=RELATIVE_CFG)
check("fixture10: relative index mode ready", artifact10["artifactStatus"] == "ready", str(artifact10["reasonCodes"]))
check("fixture10: frame ids assigned 0..n-1", [f["frameId"] for f in artifact10["frames"]] == [0, 1])
check("fixture10: frameIdType capture_relative_index", all(f["frameIdType"] == "capture_relative_index" for f in artifact10["frames"]))
check("fixture10: metric frameRange uses relative type", artifact10["frames"][0]["metrics"][0]["frameRange"]["frameIdType"] == "capture_relative_index")
check("fixture10: no Frame column required", "Frame" not in artifact10["csvSchema"]["headerColumns"])

EMPTY_ROWS_CSV = "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,11.0\n\n1,17.0,9.0,6.5,2.5,12.0\n"
artifact11, _, _, _ = run_csv(EMPTY_ROWS_CSV)
check("fixture11: truly empty rows deterministically skipped", artifact11["artifactStatus"] == "ready" and artifact11["summary"]["parsedRecordCount"] == 2 and len(artifact11["frames"]) == 2)
check("fixture11: sourceRecordIndex preserves physical CSV rows", [f["sourceRecordIndex"] for f in artifact11["frames"]] == [1, 3])

COUNTER_CFG = make_config()
COUNTER_CFG["columns"] = [copy.deepcopy(DEFAULT_CONFIG["columns"][0])] + [
    {
        "columnName": "DrawCount",
        "metricKey": "draw_count",
        "metricFamily": "counter",
        "measurementKind": "counter",
        "rawUnit": "count",
        "durationSemantic": "counter",
        "required": True,
    }
]
artifact12, _, _, _ = run_csv("Frame,FrameTime,DrawCount\n0,16.0,3500\n", config=COUNTER_CFG)
counter_metric = artifact12["frames"][0]["metrics"][1]
check("fixture12: counter metric measured", artifact12["artifactStatus"] == "ready" and counter_metric["measurementStatus"] == "measured" and counter_metric["rawValue"] == 3500.0)
check("fixture12: counter conversion not_required and no ms", counter_metric["conversionStatus"] == "not_required" and counter_metric["canonicalValueMs"] is None)
check("fixture12: counter level measured_context / domain counter_sample", counter_metric["measurementLevel"] == "measured_context" and counter_metric["clockDomain"] == "counter_sample")
check("fixture12: counterCount 1", artifact12["summary"]["counterCount"] == 1)

PCT_CFG = make_config()
PCT_CFG["columns"] = [copy.deepcopy(DEFAULT_CONFIG["columns"][0])] + [
    {
        "columnName": "GpuUtil",
        "metricKey": "gpu_util",
        "metricFamily": "counter",
        "measurementKind": "percentage",
        "rawUnit": "percentage",
        "durationSemantic": "sample",
        "denominatorSemantic": "gpu_busy_over_frame_duration",
        "required": True,
    }
]
artifact13, _, _, _ = run_csv("Frame,FrameTime,GpuUtil\n0,16.0,42.5\n", config=PCT_CFG)
pct_metric = artifact13["frames"][0]["metrics"][1]
check("fixture13: percentage metric measured", artifact13["artifactStatus"] == "ready" and pct_metric["measurementStatus"] == "measured" and pct_metric["rawValue"] == 42.5)
check("fixture13: percentage denominator declared", pct_metric["denominatorSemantic"] == "gpu_busy_over_frame_duration")
check("fixture13: percentageCount 1", artifact13["summary"]["percentageCount"] == 1)

CYCLES_CFG = make_config()
CYCLES_CFG["columns"] = [copy.deepcopy(DEFAULT_CONFIG["columns"][0])] + [
    {
        "columnName": "CpuCycles",
        "metricKey": "cpu_cycles",
        "metricFamily": "game_thread",
        "measurementKind": "duration",
        "rawUnit": "cycles",
        "durationSemantic": "sample",
        "required": True,
    }
]
artifact14, _, _, _ = run_csv("Frame,FrameTime,CpuCycles\n0,16.0,3000000000\n", config=CYCLES_CFG)
cycles_metric = artifact14["frames"][0]["metrics"][1]
check("fixture14: cycles without metadata stays unconverted", artifact14["artifactStatus"] == "ready" and cycles_metric["conversionStatus"] == "missing_conversion_metadata" and cycles_metric["canonicalValueMs"] is None and cycles_metric["measurementStatus"] == "measured")

SECONDS_CFG = make_config()
SECONDS_CFG["columns"] = [
    {
        "columnName": "FrameSeconds",
        "metricKey": "frame_seconds",
        "metricFamily": "frame",
        "measurementKind": "duration",
        "rawUnit": "seconds",
        "durationSemantic": "frame_total",
        "required": True,
    },
    {
        "columnName": "Micros",
        "metricKey": "micros",
        "metricFamily": "game_thread",
        "measurementKind": "duration",
        "rawUnit": "microseconds",
        "durationSemantic": "sample",
        "required": True,
    },
]
artifact15, _, _, _ = run_csv("Frame,FrameSeconds,Micros\n0,0.016,8000\n", config=SECONDS_CFG)
check("fixture15: seconds conversion exact (0.016s -> 16.0ms)", artifact15["frames"][0]["metrics"][0]["canonicalValueMs"] == 16.0 and artifact15["frames"][0]["metrics"][0]["conversionStatus"] == "exact")
check("fixture15: microseconds conversion exact (8000us -> 8.0ms)", artifact15["frames"][0]["metrics"][1]["canonicalValueMs"] == 8.0 and artifact15["frames"][0]["metrics"][1]["conversionStatus"] == "exact")
artifact15b, _, _, _ = run_csv("Frame,FrameSeconds,Micros\n0,1e-3,1000\n", config=SECONDS_CFG)
check("fixture15: '1e-3' seconds -> 1.0ms", artifact15b["frames"][0]["metrics"][0]["canonicalValueMs"] == 1.0)
check("fixture15: validator recomputation is authoritative (metrics revalidate)", all(adapter.timing_evidence.validate_metric(m, REGISTRY)[0] for f in artifact15["frames"] for m in f["metrics"]))

# ---------------------------------------------------------------------------
# Section 5: snapshot id is path-independent (same bytes + config, new dir)
# ---------------------------------------------------------------------------

DIR_A = os.path.join(TMP, "dir_a")
DIR_B = os.path.join(TMP, "dir_b")
os.makedirs(DIR_A)
os.makedirs(DIR_B)
write_text(os.path.join(DIR_A, "same.csv"), FIXTURE_GPU_CSV)
write_text(os.path.join(DIR_B, "same.csv"), FIXTURE_GPU_CSV)
write_json(os.path.join(DIR_A, "cfg.json"), DEFAULT_CONFIG)
write_json(os.path.join(DIR_B, "cfg.json"), DEFAULT_CONFIG)
artifact_path_a = adapter.run_adapter(os.path.join(DIR_A, "same.csv"), os.path.join(DIR_A, "cfg.json"), REGISTRY_PATH)
artifact_path_b = adapter.run_adapter(os.path.join(DIR_B, "same.csv"), os.path.join(DIR_B, "cfg.json"), REGISTRY_PATH)
check("path-independence: same timingSnapshotId across directories", artifact_path_a["timingSnapshotId"] == artifact_path_b["timingSnapshotId"])
check("path-independence: sourcePath differs while snapshot matches", artifact_path_a["source"]["sourcePath"] != artifact_path_b["source"]["sourcePath"])
check("path-independence: parseConfigHash has no path", artifact_path_a["source"]["parseConfigHash"] == artifact_path_b["source"]["parseConfigHash"])

# ---------------------------------------------------------------------------
# Section 6: negative tests A-X
# ---------------------------------------------------------------------------

# A. Registry invalid
bad_registry_path = tmp_path("reg")
bad_registry = copy.deepcopy(REGISTRY)
bad_registry["guardrails"]["missingTimingMayBeZero"] = True
write_json(bad_registry_path, bad_registry)
artifact_a, _, _, _ = run_csv(FIXTURE_GPU_CSV, registry_path=bad_registry_path)
check("negative A: registry invalid fails closed", artifact_a["artifactStatus"] == "invalid" and artifact_a["reasonCodes"] == ["REGISTRY_INVALID"])
check("negative A: registryValid false, frames empty", artifact_a["validation"]["registryValid"] is False and artifact_a["frames"] == [] and artifact_a["timingSnapshotId"] is None)

# B. Config extra key (budget + bottleneck)
artifact_b1, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"performanceBudgetMs": 16.6})
check("negative B1: budget field rejected", artifact_b1["artifactStatus"] == "invalid" and artifact_b1["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_b1["validation"]["adapterConfigValid"] is False)
artifact_b2, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"bottleneck": "BasePass"})
check("negative B2: bottleneck field rejected", artifact_b2["artifactStatus"] == "invalid" and artifact_b2["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"])
artifact_b3, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"slowThreshold": 20.0})
check("negative B3: slowThreshold field rejected", artifact_b3["artifactStatus"] == "invalid" and artifact_b3["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"])
artifact_b4, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"expression": "x + 1"})
check("negative B4: executable expression field rejected", artifact_b4["artifactStatus"] == "invalid" and artifact_b4["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_b4["validation"]["noExecutableExpressions"] is False)

# C. Wrong adapter version
artifact_c, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"adapterVersion": 2})
check("negative C: wrong adapter version rejected", artifact_c["artifactStatus"] == "invalid" and artifact_c["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_c["validation"]["adapterIdentityMatchesRegistry"] is False)

# D. Duplicate source column mapping
dup_column_cfg = make_config()
dup_column_cfg["columns"] = [
    copy.deepcopy(DEFAULT_CONFIG["columns"][0]),
    {
        "columnName": "FrameTime",
        "metricKey": "frame_time_again",
        "metricFamily": "frame",
        "measurementKind": "duration",
        "rawUnit": "milliseconds",
        "durationSemantic": "sample",
        "required": True,
    },
]
artifact_d, _, _, _ = run_csv(FIXTURE_GPU_CSV, config=dup_column_cfg)
check("negative D: one source column mapped twice rejected", artifact_d["artifactStatus"] == "invalid" and artifact_d["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"])

# E. Duplicate metricKey
dup_key_cfg = make_config()
dup_key_cfg["columns"][1] = copy.deepcopy(DEFAULT_CONFIG["columns"][1])
dup_key_cfg["columns"][1]["metricKey"] = "frame_time"
artifact_e, _, _, _ = run_csv(FIXTURE_GPU_CSV, config=dup_key_cfg)
check("negative E: duplicate metricKey rejected", artifact_e["artifactStatus"] == "invalid" and artifact_e["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"])

# F. Required column absent
artifact_f, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,GPU\n0,16.0,8.0,6.0,11.0\n")
check("negative F: required column missing fails closed", artifact_f["artifactStatus"] == "invalid" and artifact_f["reasonCodes"] == ["REQUIRED_COLUMN_MISSING"] and artifact_f["validation"]["configuredColumnsValid"] is False)

# G. Duplicate CSV header
artifact_g, _, _, _ = run_csv("Frame,FrameTime,Frame\n0,16.0,1\n")
check("negative G: duplicate header column rejected", artifact_g["artifactStatus"] == "invalid" and artifact_g["reasonCodes"] == ["DUPLICATE_COLUMN"] and artifact_g["validation"]["headerValid"] is False)

# H. Malformed row width
artifact_h, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0\n")
check("negative H: malformed row width rejected", artifact_h["artifactStatus"] == "invalid" and artifact_h["reasonCodes"] == ["CSV_PARSE_INVALID"] and artifact_h["validation"]["csvStructureValid"] is False)

# I. Frame ID non-integer
artifact_i, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,11.0\nabc,17.0,9.0,6.5,2.5,12.0\n")
check("negative I: non-integer frame id rejected", artifact_i["artifactStatus"] == "invalid" and artifact_i["reasonCodes"] == ["FRAME_ID_INVALID"] and artifact_i["validation"]["frameIdentityValid"] is False)

# J. Duplicate frame ID
artifact_j, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,11.0\n0,17.0,9.0,6.5,2.5,12.0\n")
check("negative J: duplicate frame id rejected", artifact_j["artifactStatus"] == "invalid" and artifact_j["reasonCodes"] == ["FRAME_ID_DUPLICATE"] and artifact_j["validation"]["frameIdsUnique"] is False)

# K. Non-monotonic frame ID
artifact_k, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n1,16.0,8.0,6.0,2.0,11.0\n0,17.0,9.0,6.5,2.5,12.0\n")
check("negative K: non-monotonic frame id rejected", artifact_k["artifactStatus"] == "invalid" and artifact_k["reasonCodes"] == ["FRAME_ORDER_INVALID"] and artifact_k["validation"]["frameOrderValid"] is False)

# L. NaN
artifact_l, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,NaN\n")
check("negative L: NaN cell rejected", artifact_l["artifactStatus"] == "invalid" and artifact_l["reasonCodes"] == ["NUMERIC_VALUE_INVALID"] and artifact_l["validation"]["numericValuesValid"] is False)

# M. Inf / -Infinity
artifact_m1, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,Inf\n")
artifact_m2, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,-Infinity\n")
check("negative M1: Inf rejected", artifact_m1["artifactStatus"] == "invalid" and artifact_m1["reasonCodes"] == ["NUMERIC_VALUE_INVALID"])
check("negative M2: -Infinity rejected", artifact_m2["artifactStatus"] == "invalid" and artifact_m2["reasonCodes"] == ["NUMERIC_VALUE_INVALID"])

# N. Negative duration
artifact_n, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,-1.0,8.0,6.0,2.0,11.0\n")
check("negative N: negative duration rejected", artifact_n["artifactStatus"] == "invalid" and artifact_n["reasonCodes"] == ["NUMERIC_VALUE_INVALID"])

# O. "12ms"
artifact_o, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,12ms,8.0,6.0,2.0,11.0\n")
check("negative O: unit-suffixed cell rejected", artifact_o["artifactStatus"] == "invalid" and artifact_o["reasonCodes"] == ["NUMERIC_VALUE_INVALID"])

# P. CSV gpu_scope mapping
gpu_scope_cfg = make_config()
gpu_scope_cfg["columns"] = [copy.deepcopy(DEFAULT_CONFIG["columns"][0])] + [
    {
        "columnName": "GPU",
        "metricKey": "gpu_scope",
        "metricFamily": "gpu_scope",
        "measurementKind": "duration",
        "rawUnit": "milliseconds",
        "durationSemantic": "inclusive",
        "required": True,
    }
]
artifact_p, _, _, _ = run_csv("Frame,FrameTime,GPU\n0,16.0,11.0\n", config=gpu_scope_cfg)
check("negative P: csv gpu_scope mapping rejected by capability binding", artifact_p["artifactStatus"] == "invalid" and artifact_p["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_p["validation"]["sourceCapabilitiesRespected"] is False)

# Q. Unsupported source unit (mutated registry: csv loses milliseconds)
no_ms_registry = copy.deepcopy(REGISTRY)
no_ms_registry["sources"][0]["supportedUnits"] = ["seconds", "microseconds", "cycles", "count", "percentage"]
no_ms_registry_path = tmp_path("reg")
write_json(no_ms_registry_path, no_ms_registry)
artifact_q, _, _, _ = run_csv(FIXTURE_GPU_CSV, registry_path=no_ms_registry_path)
check("negative Q: unsupported unit rejected against live registry", artifact_q["artifactStatus"] == "invalid" and artifact_q["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_q["validation"]["sourceCapabilitiesRespected"] is False)

# R. Missing cell must never become 0 (behavioral flag flips under corruption)
behavior = adapter.compute_behavior_flags(["missing_converted_to_zero"], [], 1, 1, "unverified")
check("negative R: missing_converted_to_zero flips the flag", behavior["missingNotConvertedToZero"] is False)
check("negative R: real artifact keeps missing as null", gpu_missing_metric["rawValue"] is None and gpu_missing_metric["canonicalValueMs"] is None)

# S. Metric validation failure (frame + semantic unknown)
semantic_unknown_cfg = make_config()
semantic_unknown_cfg["columns"][0] = copy.deepcopy(DEFAULT_CONFIG["columns"][0])
semantic_unknown_cfg["columns"][0]["durationSemantic"] = "unknown"
artifact_s, _, _, _ = run_csv(FIXTURE_GPU_CSV, config=semantic_unknown_cfg)
check("negative S: metric validation failure fails the whole artifact", artifact_s["artifactStatus"] == "invalid" and artifact_s["reasonCodes"] == ["TIMING_METRIC_INVALID"] and artifact_s["validation"]["metricContractsValid"] is False and artifact_s["frames"] == [])

# T. Source mutation during parse
original_bytes = FIXTURE_GPU_CSV.encode("utf-8")
mutated_bytes = original_bytes + b"\n"
read_queue = [original_bytes, mutated_bytes]
original_reader = adapter._read_source_bytes
try:
    adapter._read_source_bytes = lambda path: read_queue.pop(0)
    artifact_t, _, _, _ = run_csv(FIXTURE_GPU_CSV)
finally:
    adapter._read_source_bytes = original_reader
check("negative T: source changed during parse", artifact_t["artifactStatus"] == "invalid" and artifact_t["reasonCodes"] == ["SOURCE_CHANGED_DURING_PARSE"] and artifact_t["validation"]["sourceHashStable"] is False)

# U. Config mutation during parse
mutated_config_text = canonical_dumps(make_config(encoding="utf-8"))
config_queue = [read_text(CONFIG_PATH), mutated_config_text]
original_config_reader = adapter._read_config_text
try:
    adapter._read_config_text = lambda path: config_queue.pop(0)
    artifact_u, _, _, _ = run_csv(FIXTURE_GPU_CSV)
finally:
    adapter._read_config_text = original_config_reader
check("negative U: config changed during parse", artifact_u["artifactStatus"] == "invalid" and artifact_u["reasonCodes"] == ["CONFIG_CHANGED_DURING_PARSE"] and artifact_u["validation"]["configHashStable"] is False)

# V. Registry mutation during parse
mutated_registry_text = read_text(REGISTRY_PATH).replace("15.1.1", "15.2-test-mutation")
registry_queue = [read_text(REGISTRY_PATH), mutated_registry_text]
original_registry_reader = adapter._read_registry_text
try:
    adapter._read_registry_text = lambda path: registry_queue.pop(0)
    artifact_v, _, _, _ = run_csv(FIXTURE_GPU_CSV)
finally:
    adapter._read_registry_text = original_registry_reader
check("negative V: registry changed during parse", artifact_v["artifactStatus"] == "invalid" and artifact_v["reasonCodes"] == ["REGISTRY_CHANGED_DURING_PARSE"] and artifact_v["validation"]["registryHashStable"] is False)

# W. Attempted aggregation / warm-up / outlier / selection flip flags
check("negative W1: aggregation op flips noAggregationPerformed", adapter.compute_behavior_flags(["aggregation_performed"], None, 2, 2, "unverified")["noAggregationPerformed"] is False)
check("negative W2: warm-up op flips noWarmupFiltering", adapter.compute_behavior_flags(["warmup_filtering_performed"], None, 2, 2, "unverified")["noWarmupFiltering"] is False)
check("negative W3: outlier op flips noOutlierFiltering", adapter.compute_behavior_flags(["outlier_filtering_performed"], None, 2, 2, "unverified")["noOutlierFiltering"] is False)
check("negative W4: selection op flips noFrameSelection", adapter.compute_behavior_flags(["frame_selection_performed"], None, 2, 2, "unverified")["noFrameSelection"] is False)
check("negative W5: frame_count != record_count flips noFrameSelection", adapter.compute_behavior_flags([], None, 5, 3, "unverified")["noFrameSelection"] is False)

# X. Alignment upgraded
check("negative X1: alignment op flips alignmentRemainsUnverified", adapter.compute_behavior_flags(["alignment_upgraded"], None, 2, 2, "unverified")["alignmentRemainsUnverified"] is False)
check("negative X2: verified status flips alignmentRemainsUnverified", adapter.compute_behavior_flags([], None, 2, 2, "verified_same_capture")["alignmentRemainsUnverified"] is False)
check("negative X3: real artifacts always stay unverified", artifact["alignmentStatus"] == "unverified" and artifact2["alignmentStatus"] == "unverified")

# Extra negatives: missing source, encoding, wrong delimiter, repeated header,
# BOM under utf-8, scene-token config, snapshot corruption, order helpers
artifact_missing = adapter.run_adapter(os.path.join(TMP, "does_not_exist.csv"), CONFIG_PATH, REGISTRY_PATH)
check("negative: missing source file -> SOURCE_MISSING", artifact_missing["artifactStatus"] == "invalid" and artifact_missing["reasonCodes"] == ["SOURCE_MISSING"] and artifact_missing["validation"]["sourceReadable"] is False)

artifact_enc, _, _, _ = run_csv(None, as_bytes=b"\xff\xfeFrame,FrameTime\n0,16.0\n")
check("negative: undeclared encoding bytes -> SOURCE_ENCODING_INVALID", artifact_enc["artifactStatus"] == "invalid" and artifact_enc["reasonCodes"] == ["SOURCE_ENCODING_INVALID"] and artifact_enc["validation"]["sourceReadable"] is False)

artifact_bad_delim, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"delimiter": ";"})
check("negative: wrong delimiter fails closed", artifact_bad_delim["artifactStatus"] == "invalid" and artifact_bad_delim["reasonCodes"] == ["REQUIRED_COLUMN_MISSING"])

artifact_repeat_header, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,11.0\nFrame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n")
check("negative: repeated header mid-file rejected", artifact_repeat_header["artifactStatus"] == "invalid" and artifact_repeat_header["reasonCodes"] == ["HEADER_INVALID"])

artifact_bom_utf8, _, _, _ = run_csv(None, as_bytes=BOM_BYTES, config_mutations={"encoding": "utf-8"})
check("negative: BOM under plain utf-8 fails closed", artifact_bom_utf8["artifactStatus"] == "invalid" and artifact_bom_utf8["reasonCodes"] == ["REQUIRED_COLUMN_MISSING"])

scene_cfg = make_config()
scene_cfg["columns"][0]["columnName"] = "FrameTimeOceanPlane"
artifact_scene, _, _, _ = run_csv("Frame,FrameTimeOceanPlane,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,11.0\n", config=scene_cfg)
check("negative: scene-specific config token rejected", artifact_scene["artifactStatus"] == "invalid" and artifact_scene["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"] and artifact_scene["validation"]["noSceneSpecificFacts"] is False)

original_snapshot = adapter._compute_snapshot_id
try:
    # Wrong-but-legal 64-hex: snapshotIdValid must flip false and the final
    # ready gate must fail the whole artifact closed (15.2.1 §五/§六).
    adapter._compute_snapshot_id = lambda *args: "ab" * 32
    artifact_bad_snapshot, _, _, _ = run_csv(FIXTURE_GPU_CSV)
finally:
    adapter._compute_snapshot_id = original_snapshot
check(
    "negative A: corrupted snapshot computation fails the whole artifact closed",
    artifact_bad_snapshot["artifactStatus"] == "invalid"
    and artifact_bad_snapshot["validation"]["snapshotIdValid"] is False
    and artifact_bad_snapshot["frames"] == []
    and artifact_bad_snapshot["timingSnapshotId"] is None
    and artifact_bad_snapshot["reasonCodes"] == ["ARTIFACT_VALIDATION_FAILED"],
    str(artifact_bad_snapshot["reasonCodes"]),
)
check(
    "negative A: invalid artifact carries no READY code",
    "CSV_TIMING_EVIDENCE_READY" not in artifact_bad_snapshot["reasonCodes"],
)

check("helper: check_metric_order rejects shuffled metrics", adapter.check_metric_order(list(reversed(artifact["frames"][0]["metrics"])), DEFAULT_CONFIG["columns"]) is False)
check("helper: check_metric_order accepts config order", adapter.check_metric_order(artifact["frames"][0]["metrics"], DEFAULT_CONFIG["columns"]) is True)
check("helper: check_frame_order rejects reordered frames", adapter.check_frame_order(list(reversed(artifact["frames"])), [0, 1]) is False)
check("helper: check_frame_order accepts record order", adapter.check_frame_order(artifact["frames"], [0, 1]) is True)

# ---------------------------------------------------------------------------
# Section 6b: 15.2.1 ready-gate / parser-boundary hardening
# ---------------------------------------------------------------------------

# G. Header-only CSV is not usable timing evidence.
artifact_header_only, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n")
check(
    "negative G: header-only -> NO_TIMING_SAMPLES",
    artifact_header_only["artifactStatus"] == "invalid"
    and artifact_header_only["reasonCodes"] == ["NO_TIMING_SAMPLES"]
    and artifact_header_only["frames"] == []
    and artifact_header_only["timingSnapshotId"] is None,
)

# H. Header + only truly-empty rows.
artifact_empty_rows_only, _, _, _ = run_csv("Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n\n\n")
check(
    "negative H: header + empty rows -> NO_TIMING_SAMPLES",
    artifact_empty_rows_only["artifactStatus"] == "invalid"
    and artifact_empty_rows_only["reasonCodes"] == ["NO_TIMING_SAMPLES"]
    and artifact_empty_rows_only["frames"] == [],
)

# C/D/E. Delimiter contract rejects newline / CR / quote before the parser.
for bad_delimiter, label in (("\n", "C"), ("\r", "D"), ('"', "E")):
    artifact_bad_delimiter, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"delimiter": bad_delimiter})
    check(
        "negative %s: delimiter %r -> ADAPTER_CONFIG_INVALID" % (label, bad_delimiter),
        artifact_bad_delimiter["artifactStatus"] == "invalid"
        and artifact_bad_delimiter["reasonCodes"] == ["ADAPTER_CONFIG_INVALID"],
    )

# F. Parser exception boundary: even if config validation missed a bad
#    delimiter, the stdlib csv parser failure must fail closed, not raise.
original_config_validator = adapter.validate_adapter_config
try:
    adapter.validate_adapter_config = lambda config, registry, csv_source: (True, [])
    artifact_parser_boundary, _, _, _ = run_csv(FIXTURE_GPU_CSV, config_mutations={"delimiter": "\n"})
finally:
    adapter.validate_adapter_config = original_config_validator
check(
    "negative F: parser exception -> CSV_PARSE_INVALID (no raise)",
    artifact_parser_boundary["artifactStatus"] == "invalid"
    and artifact_parser_boundary["reasonCodes"] == ["CSV_PARSE_INVALID"],
)

# B. Final ready gate: any validation-flag failure must fail the artifact.
original_gate = adapter._ready_gate_passes
try:
    adapter._ready_gate_passes = lambda flags, frame_list, metric_list: False
    artifact_gate, _, _, _ = run_csv(FIXTURE_GPU_CSV)
finally:
    adapter._ready_gate_passes = original_gate
check(
    "negative B: final gate failure -> ARTIFACT_VALIDATION_FAILED",
    artifact_gate["artifactStatus"] == "invalid"
    and artifact_gate["reasonCodes"] == ["ARTIFACT_VALIDATION_FAILED"]
    and artifact_gate["frames"] == []
    and artifact_gate["timingSnapshotId"] is None,
)

# §十六: malformed quote - the stdlib csv parser is lenient by contract, so
# the malformed cell flows into the strict numeric parser and fails closed.
artifact_malformed_quote, _, _, _ = run_csv(
    "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n0,16.0,8.0,6.0,2.0,1\"1.0\n"
)
check(
    "malformed quote: lenient stdlib csv -> strict numeric parse rejects",
    artifact_malformed_quote["artifactStatus"] == "invalid"
    and artifact_malformed_quote["reasonCodes"] == ["NUMERIC_VALUE_INVALID"],
)

# §十: reason-code / status bidirectional contract.
check(
    "reason codes: ready requires READY first",
    adapter._validate_reason_codes("ready", ["CSV_TIMING_EVIDENCE_READY"])[0] is True,
)
check(
    "reason codes: undeclared code rejected",
    adapter._validate_reason_codes("invalid", ["MADE_UP_CODE"])[0] is False,
)
check(
    "reason codes: invalid with READY rejected",
    adapter._validate_reason_codes("invalid", ["CSV_TIMING_EVIDENCE_READY", "NO_TIMING_SAMPLES"])[0] is False,
)
check("reason codes: empty list rejected", adapter._validate_reason_codes("ready", [])[0] is False)
check(
    "reason codes: unknown status rejected",
    adapter._validate_reason_codes("pending", ["NO_TIMING_SAMPLES"])[0] is False,
)

# §二十五/三十: public output self-validator on the real ready artifact.
validator_ok, validator_problems, validator_flags = adapter.validate_csv_timing_artifact(artifact, REGISTRY, cfg)
check("self-validator: ready artifact passes", validator_ok is True, str(validator_problems[:3]))
check(
    "self-validator: recomputed flags all true",
    all(value is True for value in validator_flags.values()),
    str([k for k, v in validator_flags.items() if not v]),
)
validator_invalid_ok, _, _ = adapter.validate_csv_timing_artifact(artifact_header_only, REGISTRY)
check("self-validator: well-formed invalid artifact passes", validator_invalid_ok is True)

# I. Ready reason + false validation -> output validator rejects.
tampered_ready = copy.deepcopy(artifact)
tampered_ready["validation"]["snapshotIdValid"] = False
tampered_ready_ok, _, _ = adapter.validate_csv_timing_artifact(tampered_ready, REGISTRY)
check("negative I: ready + false validation -> validator rejects", tampered_ready_ok is False)

# J. Invalid artifact carrying READY -> output validator rejects.
tampered_invalid = copy.deepcopy(artifact_header_only)
tampered_invalid["reasonCodes"] = ["CSV_TIMING_EVIDENCE_READY", "NO_TIMING_SAMPLES"]
tampered_invalid_ok, _, _ = adapter.validate_csv_timing_artifact(tampered_invalid, REGISTRY)
check("negative J: invalid artifact carrying READY -> validator rejects", tampered_invalid_ok is False)

# K. Summary arithmetic corruption -> summaryArithmeticValid false.
tampered_summary = copy.deepcopy(artifact)
tampered_summary["summary"]["metricCount"] = 999
tampered_summary_ok, _, tampered_summary_flags = adapter.validate_csv_timing_artifact(tampered_summary, REGISTRY)
check(
    "negative K: summary corruption -> summaryArithmeticValid false",
    tampered_summary_ok is False and tampered_summary_flags.get("summaryArithmeticValid") is False,
)

# L. GPU coverage arithmetic corruption -> availabilityArithmeticValid false.
tampered_coverage = copy.deepcopy(artifact)
tampered_coverage["availability"]["gpuTimingCoverage"]["measuredSamples"] = 0
tampered_coverage_ok, _, tampered_coverage_flags = adapter.validate_csv_timing_artifact(tampered_coverage, REGISTRY)
check(
    "negative L: GPU coverage corruption -> availabilityArithmeticValid false",
    tampered_coverage_ok is False and tampered_coverage_flags.get("availabilityArithmeticValid") is False,
)

# M. Post-build metric contract corruption -> artifactStructureValid false.
tampered_metric = copy.deepcopy(artifact)
tampered_metric["frames"][0]["metrics"][0]["canonicalValueMs"] = 999.0
tampered_metric_ok, _, tampered_metric_flags = adapter.validate_csv_timing_artifact(tampered_metric, REGISTRY)
check(
    "negative M: post-build metric corruption -> artifactStructureValid false",
    tampered_metric_ok is False and tampered_metric_flags.get("artifactStructureValid") is False,
)

# §二十一: zero-metric guard at the validator level.
tampered_zero_metrics = copy.deepcopy(artifact)
for frame in tampered_zero_metrics["frames"]:
    frame["metrics"] = []
tampered_zero_metrics["summary"]["metricCount"] = 0
tampered_zero_ok, _, _ = adapter.validate_csv_timing_artifact(tampered_zero_metrics, REGISTRY)
check("zero-metric guard: ready with 0 metrics -> validator rejects", tampered_zero_ok is False)

# ---------------------------------------------------------------------------
# Section 7: determinism (10x byte-stable) and CLI
# ---------------------------------------------------------------------------

DET_CSV_PATH = tmp_path("det_csv")
DET_CFG_PATH = tmp_path("det_cfg")
write_text(DET_CSV_PATH, FIXTURE_GPU_CSV)
write_json(DET_CFG_PATH, DEFAULT_CONFIG)
OUTPUT_PATH = os.path.join(TMP, "evidence_out.json")
stable_artifacts = []
for _ in range(10):
    stable_artifacts.append(canonical_dumps(adapter.run_adapter(DET_CSV_PATH, DET_CFG_PATH, REGISTRY_PATH)))
check("determinism: run_adapter ready artifact byte-stable 10x", len(set(stable_artifacts)) == 1)

exit_codes = []
output_texts = []
for _ in range(10):
    exit_codes.append(adapter.main(["--source", DET_CSV_PATH, "--config", DET_CFG_PATH, "--registry", REGISTRY_PATH, "--output", OUTPUT_PATH]))
    output_texts.append(read_text(OUTPUT_PATH))
check("determinism: CLI exits 0 (ready) 10x", all(code == 0 for code in exit_codes))
check("determinism: CLI output file byte-stable 10x", len(set(output_texts)) == 1)
check("determinism: CLI output equals run_adapter canonical text", output_texts[0] == stable_artifacts[0] + "\n")
check("determinism: CLI file is valid JSON artifact", json.loads(output_texts[0])["artifactStatus"] == "ready")
check("CLI: missing --source returns usage code 2", adapter.main([]) == 2)

# §三十九: invalid artifacts are byte-stable too.
NO_DATA_CSV_PATH = tmp_path("nodata_csv")
write_text(NO_DATA_CSV_PATH, "Frame,FrameTime,GameThread,RenderThread,RHIThread,GPU\n")
invalid_texts = []
for _ in range(10):
    invalid_texts.append(canonical_dumps(adapter.run_adapter(NO_DATA_CSV_PATH, DET_CFG_PATH, REGISTRY_PATH)))
check("determinism: invalid artifact (NO_TIMING_SAMPLES) byte-stable 10x", len(set(invalid_texts)) == 1)
check("determinism: invalid artifact stays invalid", json.loads(invalid_texts[0])["artifactStatus"] == "invalid")

# ---------------------------------------------------------------------------
# Section 8: default config against the shipped registry
# ---------------------------------------------------------------------------

cfg_ok, cfg_problems = adapter.validate_adapter_config(DEFAULT_CONFIG, REGISTRY, adapter.resolve_csv_source(REGISTRY))
check("default config: validates against the shipped registry", cfg_ok is True, str(cfg_problems[:3]))
check("default config: identity matches registry", adapter._adapter_identity_matches(DEFAULT_CONFIG, adapter.resolve_csv_source(REGISTRY)) is True)
check("default config: capabilities respected", adapter._config_capabilities_ok(DEFAULT_CONFIG, adapter.resolve_csv_source(REGISTRY)) is True)
check("default config: exact top-level schema", set(DEFAULT_CONFIG.keys()) == set(adapter.CONFIG_REQUIRED_KEYS))

# ---------------------------------------------------------------------------

shutil.rmtree(TMP, ignore_errors=True)
total = len(checks)
failed = len(failures)
print("")
print("%d/%d checks passed" % (total - failed, total))
if failures:
    print("FAILURES:")
    for failure in failures:
        print("  - %s" % failure)
    sys.exit(1)
print("ALL CHECKS PASSED")
sys.exit(0)
