import argparse
import json
from pathlib import Path
from datetime import datetime, UTC


SCHEMA_VERSION = 1


# =========================================================
# JSON helpers
# =========================================================

def load_json(path):
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(
            f"JSON file does not exist: {path}"
        )

    text = path.read_text(
        encoding="utf-8-sig"
    ).strip()

    if not text:
        raise ValueError(
            f"JSON file is empty: {path}"
        )

    try:
        data = json.loads(text)

    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON file: {path}\n{exc}"
        ) from exc

    # Allow raw MCP wrapper format.
    if (
        isinstance(data, dict)
        and "returnValue" in data
    ):
        return data["returnValue"]

    return data


def safe_int(value, default=0):
    if isinstance(value, bool):
        return int(value)

    if isinstance(value, (int, float)):
        return int(value)

    return default


# =========================================================
# Build index of subtree JSON files
# =========================================================

def build_detail_index(detail_dir):
    """
    Scan all *.json files in internal_pass_detail.

    Index them by:
        root.eventId

    This deliberately avoids hardcoding filenames.

    Example:
        basepass_parallel_subtree.json
        prepass_execution_2668.json

    As long as:
        root.eventId == desired executionEventId

    the builder can use it.
    """

    detail_dir = Path(detail_dir)

    if not detail_dir.exists():
        raise FileNotFoundError(
            f"Detail directory does not exist: {detail_dir}"
        )

    index = {}
    warnings = []

    for path in sorted(
        detail_dir.glob("*.json")
    ):
        try:
            data = load_json(path)

        except Exception as exc:
            warnings.append({
                "type": "DETAIL_FILE_READ_FAILED",
                "file": str(path),
                "message": str(exc),
            })
            continue

        if not isinstance(data, dict):
            warnings.append({
                "type": "DETAIL_FILE_NOT_OBJECT",
                "file": str(path),
            })
            continue

        root = data.get("root", {})

        event_id = root.get("eventId")

        if not isinstance(event_id, int):
            warnings.append({
                "type": "DETAIL_FILE_MISSING_ROOT_EVENT_ID",
                "file": str(path),
            })
            continue

        if event_id in index:
            # Keep latest modified file.
            old_path = index[event_id]["_sourcePath"]

            old_mtime = Path(
                old_path
            ).stat().st_mtime

            new_mtime = path.stat().st_mtime

            if new_mtime <= old_mtime:
                warnings.append({
                    "type": "DUPLICATE_EVENT_DETAIL",
                    "eventId": event_id,
                    "kept": old_path,
                    "ignored": str(path),
                })
                continue

            warnings.append({
                "type": "DUPLICATE_EVENT_DETAIL",
                "eventId": event_id,
                "kept": str(path),
                "replaced": old_path,
            })

        data["_sourcePath"] = str(path)

        index[event_id] = data

    return index, warnings


# =========================================================
# Workload extraction
# =========================================================

def normalize_workload(detail):
    workload = detail.get(
        "workload",
        {}
    )

    return {
        "drawCount":
            safe_int(
                workload.get(
                    "drawCount"
                )
            ),

        "dispatchCount":
            safe_int(
                workload.get(
                    "dispatchCount"
                )
            ),

        "meshDispatchCount":
            safe_int(
                workload.get(
                    "meshDispatchCount"
                )
            ),

        "rayDispatchCount":
            safe_int(
                workload.get(
                    "rayDispatchCount"
                )
            ),

        "clearCount":
            safe_int(
                workload.get(
                    "clearCount"
                )
            ),

        "copyCount":
            safe_int(
                workload.get(
                    "copyCount"
                )
            ),

        "resolveCount":
            safe_int(
                workload.get(
                    "resolveCount"
                )
            ),

        "markerCount":
            safe_int(
                workload.get(
                    "markerCount"
                )
            ),

        "sumNumIndicesRaw":
            safe_int(
                workload.get(
                    "sumNumIndicesRaw"
                )
            ),

        "sumNumInstancesRaw":
            safe_int(
                workload.get(
                    "sumNumInstancesRaw"
                )
            ),

        "rawElementInstanceWork":
            safe_int(
                workload.get(
                    "rawElementInstanceWork"
                )
            ),
    }


def normalize_structure(detail):
    structure = detail.get(
        "structure",
        {}
    )

    return {
        "directChildCount":
            safe_int(
                structure.get(
                    "directChildCount"
                )
            ),

        "descendantActionCount":
            safe_int(
                structure.get(
                    "descendantActionCount"
                )
            ),

        "maxDepth":
            safe_int(
                structure.get(
                    "maxDepth"
                )
            ),
    }


def normalize_event_range(detail):
    event_range = detail.get(
        "eventRange",
        {}
    )

    return {
        "firstEventId":
            event_range.get(
                "firstEventId"
            ),

        "lastEventId":
            event_range.get(
                "lastEventId"
            ),

        "isExactSubtreeRange":
            bool(
                event_range.get(
                    "isExactSubtreeRange",
                    False
                )
            ),
    }


def normalize_top_draws(detail):
    result = []

    for draw in detail.get(
        "topDraws",
        []
    )[:10]:

        result.append({
            "eventId":
                draw.get(
                    "eventId"
                ),

            "name":
                draw.get(
                    "name",
                    ""
                ),

            "numIndicesRaw":
                safe_int(
                    draw.get(
                        "numIndices"
                    )
                ),

            "numInstancesRaw":
                safe_int(
                    draw.get(
                        "numInstances"
                    )
                ),

            "rawElementInstanceWork":
                safe_int(
                    draw.get(
                        "rawElementInstanceWork"
                    )
                ),
        })

    return result


def normalize_direct_children(detail):
    result = []

    for child in detail.get(
        "directChildren",
        []
    ):

        subtree = child.get(
            "subtree",
            {}
        )

        result.append({
            "eventId":
                child.get(
                    "eventId"
                ),

            "name":
                child.get(
                    "name",
                    ""
                ),

            "flags":
                child.get(
                    "flags",
                    ""
                ),

            "workload": {
                "drawCount":
                    safe_int(
                        subtree.get(
                            "drawCount"
                        )
                    ),

                "dispatchCount":
                    safe_int(
                        subtree.get(
                            "dispatchCount"
                        )
                    ),

                "clearCount":
                    safe_int(
                        subtree.get(
                            "clearCount"
                        )
                    ),

                "copyCount":
                    safe_int(
                        subtree.get(
                            "copyCount"
                        )
                    ),

                "resolveCount":
                    safe_int(
                        subtree.get(
                            "resolveCount"
                        )
                    ),

                "sumNumIndicesRaw":
                    safe_int(
                        subtree.get(
                            "sumNumIndicesRaw"
                        )
                    ),

                "sumNumInstancesRaw":
                    safe_int(
                        subtree.get(
                            "sumNumInstancesRaw"
                        )
                    ),

                "rawElementInstanceWork":
                    safe_int(
                        subtree.get(
                            "rawElementInstanceWork"
                        )
                    ),

                "descendantActionCount":
                    safe_int(
                        subtree.get(
                            "descendantActionCount"
                        )
                    ),
            },
        })

    return result


# =========================================================
# Validation
# =========================================================

def validate_detail(
    pass_name,
    expected_event_id,
    expected_name,
    detail
):
    warnings = []

    root = detail.get(
        "root",
        {}
    )

    actual_event_id = root.get(
        "eventId"
    )

    actual_name = root.get(
        "name"
    )

    if actual_event_id != expected_event_id:
        warnings.append({
            "type":
                "EXECUTION_EVENT_ID_MISMATCH",

            "pass":
                pass_name,

            "expected":
                expected_event_id,

            "actual":
                actual_event_id,
        })

    if (
        expected_name
        and actual_name
        and actual_name != expected_name
    ):
        warnings.append({
            "type":
                "EXECUTION_NAME_MISMATCH",

            "pass":
                pass_name,

            "expected":
                expected_name,

            "actual":
                actual_name,
        })

    event_range = detail.get(
        "eventRange",
        {}
    )

    if not event_range.get(
        "isExactSubtreeRange",
        False
    ):
        warnings.append({
            "type":
                "SUBTREE_RANGE_NOT_EXACT",

            "pass":
                pass_name,

            "eventId":
                expected_event_id,
        })

    return warnings


# =========================================================
# Ranking / interpretation metadata
# =========================================================

def build_metric_policy(
    workload_mode,
    rankable
):
    """
    Do NOT collapse all passes into one universal number.

    draw:
        geometry structural metrics are useful.

    compute:
        dispatch metrics matter; raw indices may be zero.

    mixed:
        show draw and dispatch independently.

    composite:
        parent is structural container only.
    """

    if not rankable:
        return {
            "rankable": False,
            "primaryMetric": None,
            "reason":
                "Container/composite semantic scope. "
                "Do not rank together with nested child passes.",
        }

    if workload_mode == "draw":
        return {
            "rankable": True,

            "primaryMetric":
                "rawElementInstanceWork",

            "secondaryMetrics": [
                "drawCount",
                "sumNumIndicesRaw",
            ],

            "reason":
                "Draw-heavy scope. Geometry structural "
                "workload is meaningful evidence.",
        }

    if workload_mode == "compute":
        return {
            "rankable": True,

            "primaryMetric":
                "dispatchCount",

            "secondaryMetrics": [
                "meshDispatchCount",
                "rayDispatchCount",
            ],

            "reason":
                "Compute-heavy scope. Raw index workload "
                "may legitimately be zero.",
        }

    if workload_mode == "mixed":
        return {
            "rankable": True,

            "primaryMetric":
                "multiMetric",

            "secondaryMetrics": [
                "drawCount",
                "dispatchCount",
                "meshDispatchCount",
                "rawElementInstanceWork",
            ],

            "reason":
                "Mixed raster/compute scope. Metrics must "
                "remain separate.",
        }

    if workload_mode == "composite":
        return {
            "rankable": False,

            "primaryMetric":
                None,

            "reason":
                "Composite semantic container. Nested "
                "workloads must not be summed with parent.",
        }

    return {
        "rankable":
            bool(rankable),

        "primaryMetric":
            None,

        "reason":
            "Unknown workload mode.",
    }


# =========================================================
# Build a pass record
# =========================================================

def build_pass_record(
    pass_name,
    scope,
    detail_index,
    warnings
):
    inclusive = scope.get(
        "inclusive",
        {}
    )

    execution = scope.get(
        "execution",
        {}
    )

    workload_mode = scope.get(
        "workloadMode",
        "mixed"
    )

    rankable = bool(
        scope.get(
            "rankable",
            True
        )
    )

    validated = bool(
        scope.get(
            "validated",
            False
        )
    )

    execution_event_id = (
        execution.get(
            "eventId"
        )
    )

    record = {
        "name":
            pass_name,

        "inclusive": {
            "eventId":
                inclusive.get(
                    "eventId"
                ),

            "name":
                inclusive.get(
                    "name"
                ),
        },

        "execution": {
            "eventId":
                execution_event_id,

            "name":
                execution.get(
                    "name"
                ),
        },

        "selectionMethod":
            scope.get(
                "selectionMethod"
            ),

        "workloadMode":
            workload_mode,

        "rankable":
            rankable,

        "scopeValidated":
            validated,

        "subScopes":
            scope.get(
                "subScopes",
                []
            ),

        "metricPolicy":
            build_metric_policy(
                workload_mode,
                rankable
            ),
    }


    # -----------------------------------------------------
    # Container-only pass:
    # no canonical execution workload.
    # -----------------------------------------------------

    if execution_event_id is None:

        record["status"] = (
            "container_only"
            if not rankable
            else "pending_execution_scope"
        )

        record["detailAvailable"] = False

        record["workload"] = None

        if rankable:
            warnings.append({
                "type":
                    "EXECUTION_SCOPE_PENDING",

                "pass":
                    pass_name,

                "inclusiveEventId":
                    inclusive.get(
                        "eventId"
                    ),
            })

        return record


    # -----------------------------------------------------
    # Find matching subtree JSON
    # -----------------------------------------------------

    detail = detail_index.get(
        execution_event_id
    )

    if detail is None:

        record["status"] = (
            "missing_detail"
        )

        record["detailAvailable"] = False

        record["workload"] = None

        warnings.append({
            "type":
                "EXECUTION_DETAIL_MISSING",

            "pass":
                pass_name,

            "executionEventId":
                execution_event_id,
        })

        return record


    # -----------------------------------------------------
    # Validate event/root match
    # -----------------------------------------------------

    local_warnings = validate_detail(
        pass_name,
        execution_event_id,
        execution.get(
            "name"
        ),
        detail
    )

    warnings.extend(
        local_warnings
    )


    # -----------------------------------------------------
    # Build normalized workload
    # -----------------------------------------------------

    record["status"] = "ready"

    record["detailAvailable"] = True

    record["sourceFile"] = (
        detail.get(
            "_sourcePath"
        )
    )

    record["eventRange"] = (
        normalize_event_range(
            detail
        )
    )

    record["structure"] = (
        normalize_structure(
            detail
        )
    )

    record["workload"] = (
        normalize_workload(
            detail
        )
    )

    record["topDraws"] = (
        normalize_top_draws(
            detail
        )
    )

    record["directChildren"] = (
        normalize_direct_children(
            detail
        )
    )

    return record


# =========================================================
# Summary
# =========================================================

def build_summary(pass_records):
    ready = 0
    pending = 0
    containers = 0
    missing = 0

    for record in pass_records.values():

        status = record.get(
            "status"
        )

        if status == "ready":
            ready += 1

        elif status == "pending_execution_scope":
            pending += 1

        elif status == "container_only":
            containers += 1

        elif status == "missing_detail":
            missing += 1

    return {
        "totalPassCount":
            len(pass_records),

        "readyPassCount":
            ready,

        "pendingExecutionScopeCount":
            pending,

        "containerOnlyCount":
            containers,

        "missingDetailCount":
            missing,
    }


# =========================================================
# Main
# =========================================================

def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--scopes",
        required=True,
        help="internal_pass_scopes.json"
    )

    parser.add_argument(
        "--detail-dir",
        required=True,
        help="Directory containing subtree JSON files"
    )

    parser.add_argument(
        "--out",
        required=True,
        help="Output internal_pass_workload.json"
    )

    args = parser.parse_args()


    scopes = load_json(
        args.scopes
    )

    passes = scopes.get(
        "passes",
        {}
    )

    if not isinstance(
        passes,
        dict
    ):
        raise ValueError(
            "'passes' must be an object "
            "in internal_pass_scopes.json"
        )


    detail_index, index_warnings = (
        build_detail_index(
            args.detail_dir
        )
    )

    warnings = list(
        index_warnings
    )

    pass_records = {}


    for pass_name, scope in passes.items():

        pass_records[
            pass_name
        ] = build_pass_record(
            pass_name,
            scope,
            detail_index,
            warnings
        )


    output = {
        "schemaVersion":
            SCHEMA_VERSION,

        "generatedAtUTC":
            datetime.now(UTC)
            .isoformat(
                timespec="seconds"
            ),

        "source": {
            "scopeFile":
                str(
                    Path(
                        args.scopes
                    )
                ),

            "detailDirectory":
                str(
                    Path(
                        args.detail_dir
                    )
                ),

            "indexedDetailCount":
                len(
                    detail_index
                ),
        },

        "summary":
            build_summary(
                pass_records
            ),

        "passes":
            pass_records,

        "validation": {
            "warningCount":
                len(
                    warnings
                ),

            "warnings":
                warnings,
        },

        "semantics": {

            "rawElementInstanceWork":
                (
                    "Derived structural metric: "
                    "numIndices * max(numInstances, 1). "
                    "Not GPU time and not rasterized, "
                    "visible, or shaded triangle count."
                ),

            "sumNumIndicesRaw":
                (
                    "Raw RenderDoc numIndices summed "
                    "across draw actions. "
                    "Not equivalent to triangle count."
                ),

            "dispatchCount":
                (
                    "Number of compute dispatch actions "
                    "inside the canonical execution subtree. "
                    "Not GPU timing."
                ),

            "meshDispatchCount":
                (
                    "Number of mesh-dispatch actions "
                    "inside the canonical execution subtree. "
                    "Not equivalent to traditional DrawCall count."
                ),

            "rankable":
                (
                    "Rankable means the pass may participate "
                    "in workload comparison within its metric "
                    "family. It does NOT imply different metric "
                    "families may be compared numerically."
                ),

            "nestedScopes":
                (
                    "Parent and nested child scopes must not "
                    "be summed together because their workloads "
                    "overlap."
                ),

            "timing":
                (
                    "No GPU timing is produced by this builder."
                ),
        },
    }


    output_path = Path(
        args.out
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output_path.write_text(
        json.dumps(
            output,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )


    print(
        "Internal pass workload written to:",
        output_path
    )

    summary = output[
        "summary"
    ]

    print(
        "Passes:",
        summary[
            "totalPassCount"
        ]
    )

    print(
        "Ready:",
        summary[
            "readyPassCount"
        ]
    )

    print(
        "Pending scopes:",
        summary[
            "pendingExecutionScopeCount"
        ]
    )

    print(
        "Container only:",
        summary[
            "containerOnlyCount"
        ]
    )

    print(
        "Missing detail:",
        summary[
            "missingDetailCount"
        ]
    )

    print(
        "Validation warnings:",
        output[
            "validation"
        ][
            "warningCount"
        ]
    )


if __name__ == "__main__":
    main()