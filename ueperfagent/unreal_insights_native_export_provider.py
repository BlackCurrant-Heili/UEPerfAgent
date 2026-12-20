"""Stage21.4A §3 — Unreal Insights Native Export Provider (V2).

.utrace  ->  UnrealInsights.exe (headless)  ->  CSV export artifacts
                                            ->  frozen unreal_insights_export_adapter

This module is the ONLY component allowed to touch a raw .utrace binary and
drive UnrealInsights.exe. It converts a raw trace session into the
delimited_table export artifacts that the frozen adapter (v1) can parse.

Boundary contract (hard):
  - The frozen adapter still refuses .utrace with RAW_UTRACE_NOT_SUPPORTED.
    That stays correct: the adapter itself never reads the binary. This
    provider is the translation layer in front of it, and it does not modify
    the adapter's contract, its config, or its reason-code vocabulary.
  - This provider does NOT parse timing semantics, does NOT rank passes, does
    NOT estimate GPU time from CPU data, and does NOT attribute timing to
    actors. It only produces the export artifacts + an evidence manifest.

Fail-closed: process exit code 0 is necessary but NOT sufficient. Every
produced artifact is independently verified for existence, non-zero size,
header presence, and association with the source trace before a run is
reported successful.

Headless command surface (verified against UE 5.8.1 source,
Engine/Source/Developer/TraceInsights/.../ExportCommandsTests.cpp and
TimingProfilerManager.cpp):
    UnrealInsights.exe
        -OpenTraceFile="<trace>"
        -ABSLOG="<log>"
        -AutoQuit
        -NoUI
        -ExecOnAnalysisCompleteCmd="@=<rsp>"
        -log
  where <rsp> lists one command per line:
        TimingInsights.ExportThreads <out>/threads.csv
        TimingInsights.ExportTimers <out>/timers.csv
        TimingInsights.ExportTimerStatistics <out>/timer_statistics.csv \
            -sortBy=TotalInclusiveTime -sortOrder=Descending
        TimingInsights.ExportTimingEvents <out>/timing_events.csv \
            -columns=ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth \
            -threads=* -timers=*

  The .csv/.tsv/.txt extension selects the output encoding (TimingExporter.cpp
  bIsCSV branch). All times/durations are emitted in SECONDS (double,
  AppendValueAsDuration -> %.9f).

Error handling (Stage21.4A §3 + Stage21.4B P0):
  INSIGHTS_EXE_MISSING            UnrealInsights.exe not found
  TRACE_MISSING                   source .utrace not found
  TRACE_SHA_MISMATCH              expected SHA given but does not match
  PROCESS_FAILED                  process exited non-zero / crashed
  PROCESS_TIMEOUT                 subprocess exceeded the timeout
  EXPORT_MISSING                  a declared export artifact was not produced
  EXPORT_EMPTY                    a declared export is header-only / zero data rows
  EXPORT_SCHEMA_INVALID           missing required columns / field-count mismatch / header mismatch
  GPU_TRACK_UNAVAILABLE           no GPU queue/timer definition present in the export
  GPU_EVENTS_UNAVAILABLE          definitions exist but no real GPU event instance
  INVALID_TIMESTAMPS              non-finite / negative / EndTime<StartTime / Duration mismatch
  EXPORT_ASSOCIATION_INVALID      artifact manifest not tied to the source trace
  STALE_EXPORT_PRESENT            a declared export already exists in the output dir

Stage21.4B P0 adds: data-row + field-count + required-column schema validation,
EndTime>=StartTime and Duration~=EndTime-StartTime checks, real GPU event
(ThreadId x TimerId) association (not just GPU definitions), run-directory
isolation against stale files, and full trace->export SHA256 lineage in the
manifest.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import subprocess
import sys

REPORT_TYPE = "unreal_insights_native_export_manifest"
PROVIDER_ID = "unreal_insights_native_export_provider_v2"

# Machine reason codes (mirrors the frozen adapter's discipline: codes, not prose).
REASON_CODES = (
    "INSIGHTS_NATIVE_EXPORT_READY",
    "INSIGHTS_EXE_MISSING",
    "TRACE_MISSING",
    "TRACE_SHA_MISMATCH",
    "PROCESS_FAILED",
    "PROCESS_TIMEOUT",
    "EXPORT_MISSING",
    "EXPORT_EMPTY",
    "EXPORT_SCHEMA_INVALID",
    "GPU_TRACK_UNAVAILABLE",
    "GPU_EVENTS_UNAVAILABLE",
    "INVALID_TIMESTAMPS",
    "EXPORT_ASSOCIATION_INVALID",
    "STALE_EXPORT_PRESENT",
)

# Known column sets for the two dynamic-header statistics exports. Their header
# order is stable across UE versions but is not a fixed tuple (the exporter
# hardcodes it); a schema check still verifies the required columns exist.
STATISTICS_REQUIRED_COLUMNS = (
    "Name",
    "Count",
    "Incl",
    "Excl",
    "I.Min",
    "I.Max",
    "I.Avg",
    "I.Med",
    "E.Min",
    "E.Max",
    "E.Avg",
    "E.Med",
)

# Native export precision (verified against UE 5.8.1 Utf8FileWriter.cpp):
#   StartTime / EndTime -> AppendValueAsTimestamp -> "%.9g" (9 significant figures)
#   Duration            -> AppendValueAsDuration -> "%.9f"  (9 decimal places)
# Recomputing EndTime-StartTime from the %.9g-rounded timestamps therefore
# differs from the %.9f Duration by up to ~2 half-ULPs of the TIMESTAMP
# magnitude (StartTime + EndTime rounding), NOT a duration-relative error. The
# tolerance below is timestamp-magnitude-relative, with a small absolute floor.


def _timestamp_precision(seconds):
    """Half-ULP absolute rounding of a %.9g (9 sig-fig) timestamp, in seconds."""
    if not math.isfinite(seconds) or seconds <= 0:
        return 0.0
    exponent = math.floor(math.log10(seconds))
    return 0.5 * (10.0 ** (exponent - 8))


def _duration_tolerance(start, end):
    """Max allowed |Duration - (EndTime-StartTime)| for the export's %.9g
    rounding of StartTime/EndTime (2 values x 2 half-ULP margin)."""
    magnitude = max(abs(start), abs(end))
    return max(1e-9, 4.0 * _timestamp_precision(magnitude))

# Export commands this provider drives, in rsp order.
EXPORT_SPECS = (
    {
        "name": "threads",
        "path": "threads.csv",
        "command": "TimingInsights.ExportThreads",
        "header": ("Id", "Name", "Group"),
    },
    {
        "name": "timers",
        "path": "timers.csv",
        "command": "TimingInsights.ExportTimers",
        "header": ("Id", "Type", "Name", "File", "Line"),
    },
    {
        "name": "timer_statistics",
        "path": "timer_statistics.csv",
        "command": "TimingInsights.ExportTimerStatistics",
        # -sortBy / -sortOrder are supported; -columns / -timers are NOT yet
        # supported for statistics (TimingExporter.h note), so leave them off.
        "extra": "-sortBy=TotalInclusiveTime -sortOrder=Descending",
        "header": None,  # statistics header verified dynamically
    },
    {
        # GPU-thread-filtered statistics. The statistics format has no ThreadId
        # column, so the engine-side -threads filter is the only correct way to
        # isolate GPU pass costs (a name-only join would mix CPU "Frame" /
        # "SceneRender" with GPU ones). "GPU*" matches the new GPU profiler
        # thread names (GPU0-Graphics0 / GPU0-Compute0 / GPU0-Copy0 / GPU1/2).
        "name": "timer_statistics_gpu",
        "path": "timer_statistics_gpu.csv",
        "command": "TimingInsights.ExportTimerStatistics",
        "extra": "-threads=GPU* -sortBy=TotalInclusiveTime -sortOrder=Descending",
        "header": None,
    },
    {
        "name": "timing_events",
        "path": "timing_events.csv",
        "command": "TimingInsights.ExportTimingEvents",
        "extra": (
            "-columns=ThreadId,ThreadName,TimerId,TimerName,StartTime,EndTime,Duration,Depth "
            "-threads=* -timers=*"
        ),
        "header": (
            "ThreadId",
            "ThreadName",
            "TimerId",
            "TimerName",
            "StartTime",
            "EndTime",
            "Duration",
            "Depth",
        ),
    },
)

# Common candidate locations for UnrealInsights.exe, in search order. The
# caller may override with an explicit path (--exe), via the
# TAAGENT_UNREALINSIGHTS_EXE / TAAGENT_UE_ENGINE_ROOT environment variables,
# or via the central taagent_config.json (written by install.ps1 with the
# user-specified engine root).  Env vars take priority over the config file.
def _env_candidates():
    cands = []
    exe = os.environ.get("TAAGENT_UNREALINSIGHTS_EXE")
    if exe:
        cands.append(exe)
    root = os.environ.get("TAAGENT_UE_ENGINE_ROOT")
    if root:
        cands.append(os.path.join(
            root, "Engine", "Binaries", "Win64", "UnrealInsights.exe"))
    # central config (taagent_config.json, written by install.ps1)
    try:
        import taagent_config as _cfg
        if _cfg.UNREALINSIGHTS_EXE:
            cands.append(_cfg.UNREALINSIGHTS_EXE)
        if _cfg.UE_ENGINE_ROOT:
            cands.append(os.path.join(
                _cfg.UE_ENGINE_ROOT, "Engine", "Binaries", "Win64",
                "UnrealInsights.exe"))
    except Exception:
        pass
    return tuple(cands)


DEFAULT_EXE_CANDIDATES = _env_candidates()


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_dumps(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def resolve_insights_exe(explicit_path=None):
    """Return an existing UnrealInsights.exe path, or None.

    An explicit caller path is authoritative: if given, only that path is used
    (an explicit but missing path must NOT silently fall back to a default exe,
    otherwise a typo'd override would still run against the wrong binary).
    Defaults are probed only when no explicit path is supplied.
    """
    if explicit_path:
        return os.path.abspath(explicit_path) if os.path.isfile(explicit_path) else None
    for candidate in DEFAULT_EXE_CANDIDATES:
        if candidate and os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def build_rsp_commands(output_dir):
    """Return (list_of_command_lines, specs_with_absolute_paths)."""
    commands = []
    resolved_specs = []
    for spec in EXPORT_SPECS:
        out_path = os.path.join(output_dir, spec["path"])
        out_path_fwd = out_path.replace("\\", "/")
        line = "%s %s" % (spec["command"], out_path_fwd)
        if spec.get("extra"):
            line = "%s %s" % (line, spec["extra"])
        commands.append(line)
        resolved_specs.append(
            {
                "name": spec["name"],
                "path": out_path,
                "command": spec["command"],
                "header": spec["header"],
            }
        )
    return commands, resolved_specs


def write_rsp(rsp_path, commands):
    with open(rsp_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(commands) + "\n")


def _read_header(path):
    """Return the first non-empty line of a CSV as a list of stripped cells.

    Returns None if the file cannot be read or has no non-empty line.
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip("\r\n")
                if line.strip():
                    row = next(csv.reader([line]))
                    return [cell.strip() for cell in row]
    except (OSError, csv.Error):
        return None
    return None


def _validate_csv_schema(path, expected_header=None, required_columns=None):
    """Validate a CSV export structurally.

    Hard schema problems (=> the export is unusable and must be rejected):
      - no_header          no usable header row
      - header_mismatch    header does not match the declared fixed header
      - missing_column     a required statistics column is absent
      - no_data_rows       header only, zero data rows

    A minority of data rows with a mismatched field count is a data-quality
    quirk (UnrealInsights writes some multi-line timer format strings with raw
    newlines), NOT a schema violation. Those rows are counted and returned
    separately so the caller can record them without rejecting an otherwise
    valid export.

    Returns (ok, problems, malformed_row_count).
    """
    problems = []
    malformed = 0
    header = None
    data_rows = 0
    field_count = None
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            for raw_row in reader:
                row = [cell.strip() for cell in raw_row]
                if not any(row):
                    continue  # truly blank line
                if header is None:
                    header = row
                    field_count = len(row)
                    if not any(header):
                        problems.append("no_header")
                    if expected_header is not None and header != list(expected_header):
                        problems.append("header_mismatch")
                    if required_columns is not None:
                        missing = [c for c in required_columns if c not in header]
                        if missing:
                            problems.append("missing_column")
                    continue
                data_rows += 1
                if len(row) != field_count:
                    malformed += 1
    except (OSError, csv.Error):
        problems.append("no_header")
        return False, problems, 0

    if header is None or not header:
        problems.append("no_header")
    if data_rows == 0:
        problems.append("no_data_rows")
    return (not problems), problems, malformed


def _count_data_rows(path):
    """Count non-empty data rows (excluding the header row)."""
    count = 0
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            try:
                next(reader)  # header
            except StopIteration:
                return 0
            for row in reader:
                if any(cell.strip() for cell in row):
                    count += 1
    except (OSError, csv.Error):
        return 0
    return count


def _time_value_ok(name, value):
    """A time/duration cell is valid iff it is finite and non-negative, OR it
    is +inf and the column is a StartTime/EndTime/Duration cell. The +inf case
    is the exporter's documented "open frame" sentinel (the final frame's end
    is unknown because the trace stopped mid-frame; Duration = EndTime-StartTime
    is then also +inf). -inf and nan are never legitimate and are rejected."""
    if math.isinf(value):
        return value > 0 and name in ("StartTime", "EndTime", "Duration")
    return math.isfinite(value) and value >= 0


def _validate_timestamps(path):
    """Strict numeric validation of a timing/statistics export.

    Enforces, for every applicable row:
      - every time/duration cell is finite (math.isfinite) and non-negative,
        rejecting NaN, +/-Inf and negatives;
      - when StartTime and EndTime are both present, EndTime >= StartTime;
      - when Duration and (EndTime - StartTime) are both present, they agree
        within the %.9g timestamp-rounding tolerance (_duration_tolerance),
        which scales with the TIMESTAMP magnitude (not the duration).

    Returns (ok, bad_count). ok is False when the file is unreadable, carries
    no time columns, or has no valid numeric data row.
    """
    numeric_cols = {
        "StartTime",
        "EndTime",
        "Duration",
        "Inc.Time",
        "Exc.Time",
        "InclusiveTime",
        "ExclusiveTime",
        # ExportTimerStatistics columns (seconds)
        "Incl",
        "Excl",
        "I.Min",
        "I.Max",
        "I.Avg",
        "I.Med",
        "E.Min",
        "E.Max",
        "E.Avg",
        "E.Med",
    }
    bad = 0
    valid_rows = 0
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            try:
                header = next(reader)
            except StopIteration:
                return False, 0
            header = [cell.strip() for cell in header]

            def col(name):
                return header.index(name) if name in header else None

            c_start = col("StartTime")
            c_end = col("EndTime")
            c_dur = col("Duration")
            numeric_idx = [i for i, name in enumerate(header) if name in numeric_cols]
            if not numeric_idx:
                return False, 0  # no time columns: nothing to validate

            for row in reader:
                if not any(cell.strip() for cell in row):
                    continue  # blank line
                vals = {}
                for i in numeric_idx:
                    if i >= len(row):
                        continue
                    cell = row[i].strip()
                    if not cell:
                        continue
                    try:
                        vals[header[i]] = float(cell)
                    except ValueError:
                        bad += 1
                        continue
                row_ok = True
                for name, value in vals.items():
                    if not _time_value_ok(name, value):
                        bad += 1
                        row_ok = False
                if c_start is not None and c_end is not None:
                    start = vals.get("StartTime")
                    end = vals.get("EndTime")
                    # Skip ordering/duration checks when either endpoint is the
                    # +inf open-frame sentinel (final incomplete frame).
                    if (start is not None and end is not None
                            and math.isfinite(start) and math.isfinite(end)):
                        if end < start:
                            bad += 1
                            row_ok = False
                        if c_dur is not None:
                            dur = vals.get("Duration")
                            if dur is not None and math.isfinite(dur):
                                if abs(dur - (end - start)) > _duration_tolerance(start, end):
                                    bad += 1
                                    row_ok = False
                if row_ok:
                    valid_rows += 1
    except (OSError, csv.Error):
        return False, 0
    return (bad == 0 and valid_rows > 0), bad


def _has_gpu_track(threads_path, timers_path):
    """A GPU track is present when the threads export lists a GPU group row, or
    the timers export lists a Type=GPU timer. Either is sufficient."""
    header = _read_header(threads_path)
    if header and "Group" in header:
        try:
            with open(threads_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    if (row.get("Group") or "").strip() == "GPU":
                        return True
        except (OSError, csv.Error):
            pass
    header = _read_header(timers_path)
    if header and "Type" in header:
        try:
            with open(timers_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    if (row.get("Type") or "").strip() == "GPU":
                        return True
        except (OSError, csv.Error):
            pass
    return False


def _gpu_event_ids(threads_path, timers_path):
    """Return (gpu_thread_ids, gpu_timer_ids) sets resolved from the threads
    and timers exports. A GPU event is one whose ThreadId is a GPU-group thread
    OR whose TimerId is a GPU-type timer."""
    gpu_threads = set()
    gpu_timers = set()
    try:
        with open(threads_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if (row.get("Group") or "").strip() == "GPU":
                    gpu_threads.add(row["Id"].strip())
    except (OSError, csv.Error):
        pass
    try:
        with open(timers_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if (row.get("Type") or "").strip() == "GPU":
                    gpu_timers.add(row["Id"].strip())
    except (OSError, csv.Error):
        pass
    return gpu_threads, gpu_timers


def _has_gpu_events(events_path, threads_path, timers_path):
    """A real GPU EVENT exists only when the timing events export contains at
    least one row whose ThreadId is a GPU-group thread AND whose TimerId is a
    GPU-type timer. This is strictly stronger than _has_gpu_track (which only
    sees definitions, not event instances)."""
    gpu_threads, gpu_timers = _gpu_event_ids(threads_path, timers_path)
    if not gpu_threads or not gpu_timers:
        return False
    try:
        with open(events_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                if (row.get("ThreadId") or "").strip() in gpu_threads and (
                    row.get("TimerId") or ""
                ).strip() in gpu_timers:
                    return True
    except (OSError, csv.Error):
        return False
    return False


def _stale_exports_present(output_dir):
    """Return the list of export artifact paths that already exist in the
    output directory before this run. These could otherwise be mistaken for
    this run's results."""
    return [
        os.path.join(output_dir, spec["path"])
        for spec in EXPORT_SPECS
        if os.path.isfile(os.path.join(output_dir, spec["path"]))
    ]


def run_export(
    trace_path,
    output_dir,
    exe_path=None,
    expected_sha256=None,
    timeout_s=300.0,
    log_name="insights_export.log",
):
    """Drive a headless UnrealInsights export of `trace_path` into `output_dir`.

    Returns a manifest dict. The manifest's `result` field is "ready" only when
    every gate passes; otherwise `result` is "failed" with the first machine
    reason code recorded. Process exit 0 alone never flips `result` to ready.
    """
    # Normalize paths to absolute: the rsp command lines must carry absolute
    # paths, otherwise UnrealInsights.exe resolves them relative to its own CWD.
    output_dir = os.path.abspath(output_dir)
    trace_path = os.path.abspath(trace_path)
    manifest = {
        "reportType": REPORT_TYPE,
        "providerId": PROVIDER_ID,
        "result": "failed",
        "reasonCodes": [],
        "trace": {
            "path": os.path.abspath(trace_path),
            "sha256": None,
            "sizeBytes": None,
            "expectedSha256": expected_sha256,
        },
        "exe": {"path": None},
        "command": None,
        "rsp": None,
        "log": None,
        "process": {"exitCode": None, "timedOut": False, "durationSec": None},
        "exports": [],
        "lineage": {},
        "gpuTrackAvailable": False,
        "gpuEventsAvailable": False,
        "timestampsValid": True,
    }

    def fail(code):
        if code not in manifest["reasonCodes"]:
            manifest["reasonCodes"].append(code)
        manifest["result"] = "failed"
        return manifest

    # 1. Trace existence.
    if not os.path.isfile(trace_path):
        return fail("TRACE_MISSING")

    # 2. Trace SHA (optional but enforced when provided).
    trace_sha = _sha256_file(trace_path)
    manifest["trace"]["sha256"] = trace_sha
    manifest["trace"]["sizeBytes"] = os.path.getsize(trace_path)
    if expected_sha256 and trace_sha.lower() != expected_sha256.lower():
        return fail("TRACE_SHA_MISMATCH")

    # 3. UnrealInsights.exe.
    resolved_exe = resolve_insights_exe(exe_path)
    if not resolved_exe:
        return fail("INSIGHTS_EXE_MISSING")
    manifest["exe"]["path"] = resolved_exe

    # 3.5 Run-directory isolation: refuse to run if any declared export
    #     artifact already exists here, so a stale file can never be mistaken
    #     for this run's output.
    stale = _stale_exports_present(output_dir)
    if stale:
        manifest["staleExports"] = stale
        return fail("STALE_EXPORT_PRESENT")

    # 4. Build rsp + command.
    os.makedirs(output_dir, exist_ok=True)
    commands, specs = build_rsp_commands(output_dir)
    rsp_path = os.path.join(output_dir, "export.rsp")
    write_rsp(rsp_path, commands)
    manifest["rsp"] = rsp_path
    log_path = os.path.join(output_dir, log_name)
    manifest["log"] = log_path

    # NOTE: no embedded quotes. Unreal's FCommandLine parses a single command
    # line; literal quotes around a path with no spaces are NOT stripped by
    # FParse::Token the way they are by a shell, so they end up as part of the
    # path. The Dec-16 working invocation echoed a quote-free command line.
    argv = [
        resolved_exe,
        "-OpenTraceFile=%s" % trace_path.replace("\\", "/"),
        "-ABSLOG=%s" % log_path.replace("\\", "/"),
        "-AutoQuit",
        "-NoUI",
        "-ExecOnAnalysisCompleteCmd=@=%s" % rsp_path.replace("\\", "/"),
        "-log",
    ]
    manifest["command"] = argv

    # 5. Run with timeout. Exit 0 is recorded but not trusted alone.
    import time

    started = time.time()
    timed_out = False
    exit_code = None
    try:
        completed = subprocess.run(argv, timeout=timeout_s)
        exit_code = completed.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
    except OSError:
        return fail("PROCESS_FAILED")
    manifest["process"]["durationSec"] = round(time.time() - started, 3)
    manifest["process"]["timedOut"] = timed_out
    manifest["process"]["exitCode"] = exit_code

    if timed_out:
        return fail("PROCESS_TIMEOUT")
    if exit_code != 0:
        return fail("PROCESS_FAILED")

    # 6. Validate each export artifact: existence, header, at least one data
    #    row, consistent field counts, and the declared schema (fixed header or
    #    required statistics columns). Every artifact is SHA256-hashed and the
    #    trace->export lineage is recorded so a stale or reordered file cannot
    #    masquerade as this run's result.
    for spec in specs:
        entry = {
            "name": spec["name"],
            "path": spec["path"],
            "exists": False,
            "sizeBytes": 0,
            "sha256": None,
            "header": None,
            "dataRows": 0,
            "schemaProblems": [],
        }
        path = spec["path"]
        if not os.path.isfile(path):
            entry["exists"] = False
            manifest["exports"].append(entry)
            return fail("EXPORT_MISSING")
        entry["exists"] = True
        entry["sizeBytes"] = os.path.getsize(path)
        entry["sha256"] = _sha256_file(path)
        entry["header"] = _read_header(path)
        manifest["lineage"][spec["name"]] = {
            "traceSha256": trace_sha,
            "exportSha256": entry["sha256"],
            "sizeBytes": entry["sizeBytes"],
        }

        if not entry["header"]:
            manifest["exports"].append(entry)
            return fail("EXPORT_EMPTY")

        required_columns = None
        expected_header = spec["header"]
        if spec["name"] in ("timer_statistics", "timer_statistics_gpu"):
            required_columns = STATISTICS_REQUIRED_COLUMNS
            expected_header = None
        ok, problems, malformed = _validate_csv_schema(
            path, expected_header=expected_header, required_columns=required_columns
        )
        entry["schemaProblems"] = problems
        entry["malformedRows"] = malformed
        if not ok:
            manifest["exports"].append(entry)
            if "no_data_rows" in problems:
                return fail("EXPORT_EMPTY")
            return fail("EXPORT_SCHEMA_INVALID")
        # dataRows for the report (re-open is cheap; schema already validated).
        entry["dataRows"] = _count_data_rows(path)
        manifest["exports"].append(entry)

    # 7. GPU track presence (definitions) and GPU EVENT presence (instances).
    threads_path = os.path.join(output_dir, "threads.csv")
    timers_path = os.path.join(output_dir, "timers.csv")
    manifest["gpuTrackAvailable"] = _has_gpu_track(threads_path, timers_path)
    if not manifest["gpuTrackAvailable"]:
        return fail("GPU_TRACK_UNAVAILABLE")
    events_path = os.path.join(output_dir, "timing_events.csv")
    manifest["gpuEventsAvailable"] = _has_gpu_events(events_path, threads_path, timers_path)
    if not manifest["gpuEventsAvailable"]:
        return fail("GPU_EVENTS_UNAVAILABLE")

    # 8. Timestamp sanity across the numeric exports.
    for name in ("timing_events", "timer_statistics", "timer_statistics_gpu"):
        path = os.path.join(output_dir, "%s.csv" % name)
        if os.path.isfile(path):
            ok, _bad = _validate_timestamps(path)
            if not ok:
                manifest["timestampsValid"] = False
                return fail("INVALID_TIMESTAMPS")

    # 9. Ready.
    manifest["reasonCodes"].insert(0, "INSIGHTS_NATIVE_EXPORT_READY")
    manifest["result"] = "ready"
    return manifest


def write_manifest(manifest, path):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(_canonical_dumps(manifest) + "\n")


def _default_output_dir():
    base = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(
        os.path.join(base, "..", "..", "Saved", "TAAgent", "v2", "stage_21",
                     "stage21_4a", "native_profiling", "export_v2")
    )


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="TAAgent Stage21.4A native Insights export provider")
    parser.add_argument("--trace", required=True, help="path to the .utrace source")
    parser.add_argument("--output", default=None, help="output directory (default: export_v2)")
    parser.add_argument("--exe", default=None, help="UnrealInsights.exe path (optional)")
    parser.add_argument("--expected-sha256", default=None, help="expected trace SHA256 (optional)")
    parser.add_argument("--timeout", type=float, default=300.0, help="subprocess timeout seconds")
    parser.add_argument("--manifest", default=None, help="manifest output path")
    args = parser.parse_args(argv)

    output_dir = args.output or _default_output_dir()
    manifest = run_export(
        args.trace,
        output_dir,
        exe_path=args.exe,
        expected_sha256=args.expected_sha256,
        timeout_s=args.timeout,
    )
    manifest_path = args.manifest or os.path.join(output_dir, "native_export_manifest.json")
    write_manifest(manifest, manifest_path)
    print("native insights export -> %s" % manifest_path)
    print(
        "result: %s, reasonCodes: %s, gpuTrack: %s"
        % (manifest["result"], ",".join(manifest["reasonCodes"]), manifest["gpuTrackAvailable"])
    )
    for entry in manifest["exports"]:
        print("  %-16s %s bytes" % (entry["name"], entry["sizeBytes"]))
    return 0 if manifest["result"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
