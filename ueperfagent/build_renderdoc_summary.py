import argparse
import json
from pathlib import Path
from datetime import datetime, UTC


SCHEMA_VERSION = 1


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

    except json.JSONDecodeError as e:
        raise ValueError(
            f"Invalid JSON file: {path}\n"
            f"{e}"
        ) from e

    if (
        isinstance(data, dict)
        and "returnValue" in data
    ):
        return data["returnValue"]

    return data


def normalize_pass(pass_data):
    triangles = pass_data.get(
        "totalTriangles",
        0
    )

    return {
        "name":
            pass_data.get("name"),

        "eventId":
            pass_data.get("eventId"),

        "drawCount":
            pass_data.get(
                "drawCount",
                0
            ),

        "dispatchCount":
            pass_data.get(
                "dispatchCount",
                0
            ),

        # Important:
        # preserve RenderDoc MCP's own metric name/meaning.
        "reportedTriangleCount":
            triangles,

        "renderTarget": {
            "width":
                pass_data.get("rtWidth"),

            "height":
                pass_data.get("rtHeight"),

            "attachmentCount":
                pass_data.get(
                    "attachmentCount"
                ),
        },

        "synthetic":
            pass_data.get(
                "synthetic"
            ),
    }


def find_primary_scene_pass(passes):
    if not passes:
        return None

    # Prefer UE's SceneRender pass.
    for pass_data in passes:
        name = str(
            pass_data.get("name", "")
        )

        if "SceneRender" in name:
            return pass_data

    # Fallback:
    # choose the pass containing the most draws.
    return max(
        passes,
        key=lambda x: x.get(
            "drawCount",
            0
        )
    )


def sum_pass_field(
    passes,
    field_name
):
    total = 0

    for pass_data in passes:
        value = pass_data.get(
            field_name,
            0
        )

        if isinstance(
            value,
            (int, float)
        ):
            total += value

    return total


def aggregate_named_passes(
    per_pass
):
    result = {}

    for pass_data in per_pass:
        name = pass_data.get(
            "name",
            "Unknown"
        )

        if name not in result:
            result[name] = {
                "drawCount": 0,
                "dispatchCount": 0,
                "reportedTriangleCount": 0,
            }

        result[name]["drawCount"] += (
            pass_data.get(
                "drawCount",
                0
            )
        )

        result[name]["dispatchCount"] += (
            pass_data.get(
                "dispatchCount",
                0
            )
        )

        result[name][
            "reportedTriangleCount"
        ] += pass_data.get(
            "totalTriangles",
            0
        )

    return result


def detect_real_timing_data(
    data
):
    """
    Strictly detect explicit timing metrics.

    Structural values such as:
    - triangle count
    - index count
    - draw count

    must NOT be treated as GPU timing.
    """

    timing_keys = {
        "gpuTimeMs",
        "timeMs",
        "durationMs",
        "gpuDurationMs",
        "gpuTimeNs",
        "durationNs",
    }

    def scan(value):
        if isinstance(value, dict):

            for key, child in value.items():

                if key in timing_keys:
                    if isinstance(
                        child,
                        (int, float)
                    ):
                        return True

                if scan(child):
                    return True

        elif isinstance(value, list):

            for child in value:
                if scan(child):
                    return True

        return False

    return scan(data)


def validate(
    capture_info,
    frame_overview,
    pass_analysis,
    pass_timing
):
    warnings = []

    capture_draws = capture_info.get(
        "totalDraws"
    )

    analyzed_passes = pass_analysis.get(
        "passes",
        []
    )

    pass_draw_sum = sum_pass_field(
        analyzed_passes,
        "drawCount"
    )

    # ------------------------------------------
    # Draw count consistency
    # ------------------------------------------

    if (
        capture_draws is not None
        and capture_draws != pass_draw_sum
    ):
        warnings.append({
            "type":
                "DRAW_COUNT_MISMATCH",

            "captureInfoDrawCount":
                capture_draws,

            "passAnalysisDrawCount":
                pass_draw_sum,
        })


    # ------------------------------------------
    # Top-level pass count consistency
    # ------------------------------------------

    overview_count = frame_overview.get(
        "count"
    )

    analysis_count = pass_analysis.get(
        "count"
    )

    if (
        overview_count is not None
        and analysis_count is not None
        and overview_count != analysis_count
    ):
        warnings.append({
            "type":
                "PASS_COUNT_MISMATCH",

            "frameOverview":
                overview_count,

            "passAnalysis":
                analysis_count,
        })


    # ------------------------------------------
    # Compare pass triangle metrics
    #
    # pass_timing.json in the current MCP build
    # may contain structural statistics rather
    # than actual timing.
    # ------------------------------------------

    timing_per_pass = pass_timing.get(
        "perPass",
        []
    )

    timing_aggregated = (
        aggregate_named_passes(
            timing_per_pass
        )
    )

    for analyzed in analyzed_passes:

        name = analyzed.get("name")

        if name not in timing_aggregated:
            continue

        analyzed_triangles = (
            analyzed.get(
                "totalTriangles",
                0
            )
        )

        secondary_triangles = (
            timing_aggregated[name][
                "reportedTriangleCount"
            ]
        )

        if (
            analyzed_triangles
            != secondary_triangles
        ):
            warnings.append({
                "type":
                    "PASS_TRIANGLE_METRIC_MISMATCH",

                "pass":
                    name,

                "primarySource":
                    "analyze_render_passes",

                "primaryValue":
                    analyzed_triangles,

                "secondarySource":
                    "get_pass_timing/perPass",

                "secondaryValue":
                    secondary_triangles,

                "resolution":
                    (
                        "Use analyze_render_passes "
                        "as the primary V1 pass "
                        "triangle metric. "
                        "Do not merge the values."
                    ),
            })

    return warnings


def build_summary(
    capture_info,
    frame_overview,
    pass_analysis,
    pass_timing
):
    warnings = validate(
        capture_info,
        frame_overview,
        pass_analysis,
        pass_timing
    )

    raw_passes = pass_analysis.get(
        "passes",
        []
    )

    normalized_passes = [
        normalize_pass(p)
        for p in raw_passes
    ]

    primary_raw = (
        find_primary_scene_pass(
            raw_passes
        )
    )

    primary_pass = (
        normalize_pass(primary_raw)
        if primary_raw
        else None
    )


    # ------------------------------------------
    # Frame totals from pass analysis
    # ------------------------------------------

    total_pass_draws = sum_pass_field(
        raw_passes,
        "drawCount"
    )

    total_dispatches = sum_pass_field(
        raw_passes,
        "dispatchCount"
    )

    total_reported_triangles = (
        sum_pass_field(
            raw_passes,
            "totalTriangles"
        )
    )


    # ------------------------------------------
    # Timing capability
    # ------------------------------------------

    has_real_timing = (
        detect_real_timing_data(
            pass_timing
        )
    )


    # ------------------------------------------
    # Top draws
    # ------------------------------------------

    raw_top_draws = pass_timing.get(
        "topDraws",
        []
    )

    top_draws = []

    for draw in raw_top_draws:

        top_draws.append({
            "eventId":
                draw.get("eventId"),

            "name":
                draw.get("name"),

            # Keep this RAW.
            # Do NOT divide by 3 here:
            # topology/instancing interpretation
            # must not be guessed.
            "numIndices":
                draw.get(
                    "numIndices",
                    0
                ),
        })


    # ------------------------------------------
    # Largest resources
    # ------------------------------------------

    resources = []

    for resource in pass_timing.get(
        "largestResources",
        []
    ):

        resources.append({
            "name":
                resource.get("name"),

            "type":
                resource.get("type"),

            # Important:
            # this is the size REPORTED by MCP.
            # It is NOT automatically actual
            # committed/resident VRAM usage.
            "reportedByteSize":
                resource.get(
                    "byteSize",
                    0
                ),

            "width":
                resource.get(
                    "width",
                    0
                ),

            "height":
                resource.get(
                    "height",
                    0
                ),
        })


    return {
        "schemaVersion":
            SCHEMA_VERSION,

        "generatedAtUTC":
            datetime.now(UTC)
            .isoformat(
                timespec="seconds"
            ),


        # ======================================
        # Capture
        # ======================================

        "capturePath":
            capture_info.get("path"),

        "api":
            capture_info.get("api"),

        "capture": {
            "driverName":
                capture_info.get(
                    "driverName"
                ),

            "degraded":
                capture_info.get(
                    "degraded"
                ),

            "hasCallstacks":
                capture_info.get(
                    "hasCallstacks"
                ),

            "machineIdent":
                capture_info.get(
                    "machineIdent"
                ),

            "totalDraws":
                capture_info.get(
                    "totalDraws",
                    0
                ),

            "totalEvents":
                capture_info.get(
                    "totalEvents",
                    0
                ),
        },


        # ======================================
        # Frame
        # ======================================

        "frame": {
            "topLevelPassCount":
                len(raw_passes),

            "drawCount":
                total_pass_draws,

            "dispatchCount":
                total_dispatches,

            "reportedTriangleCount":
                total_reported_triangles,

            "primaryScenePass":
                primary_pass,
        },


        # ======================================
        # Passes
        # ======================================

        "passes":
            normalized_passes,


        # ======================================
        # Timing capability
        # ======================================

        "timing": {
            "available":
                has_real_timing,

            "source":
                (
                    "explicit_timing_metrics"
                    if has_real_timing
                    else "none"
                ),

            "note":
                (
                    "Explicit GPU timing fields "
                    "were detected."
                    if has_real_timing
                    else
                    "No explicit GPU timing "
                    "fields were returned. "
                    "Structural rankings must "
                    "not be interpreted as "
                    "measured GPU milliseconds."
                ),
        },


        # ======================================
        # Structural ranking
        # ======================================

        "structuralRanking": {
            "available":
                len(top_draws) > 0,

            "metric":
                "numIndices",

            "measuredGPUTime":
                False,

            "topDraws":
                top_draws,
        },


        # ======================================
        # Resources
        # ======================================

        "largestResourcesReported":
            resources,


        # ======================================
        # Validation
        # ======================================

        "validation": {
            "warningCount":
                len(warnings),

            "warnings":
                warnings,
        },


        # ======================================
        # Semantic guardrails
        # ======================================

        "semantics": {

            "reportedTriangleCount":
                (
                    "Triangle metric reported by "
                    "RenderDoc MCP pass analysis. "
                    "Treat as structural geometry "
                    "workload evidence. "
                    "Do not rename it to visible, "
                    "rasterized, or shaded triangles."
                ),

            "numIndices":
                (
                    "Raw index count reported for "
                    "a draw. Do not automatically "
                    "divide by three or reinterpret "
                    "as triangle count without "
                    "confirming primitive topology "
                    "and instancing semantics."
                ),

            "resourceByteSize":
                (
                    "Reported resource size from "
                    "RenderDoc MCP. It does not by "
                    "itself prove committed or "
                    "resident VRAM consumption."
                ),

            "timing":
                (
                    "Only explicit timing fields "
                    "may be described as measured "
                    "GPU timing."
                ),
        },
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--capture-info",
        required=True
    )

    parser.add_argument(
        "--frame-overview",
        required=True
    )

    parser.add_argument(
        "--passes",
        required=True
    )

    parser.add_argument(
        "--pass-timing",
        required=True
    )

    parser.add_argument(
        "--out",
        required=True
    )

    args = parser.parse_args()


    capture_info = load_json(
        args.capture_info
    )

    frame_overview = load_json(
        args.frame_overview
    )

    pass_analysis = load_json(
        args.passes
    )

    pass_timing = load_json(
        args.pass_timing
    )


    summary = build_summary(
        capture_info,
        frame_overview,
        pass_analysis,
        pass_timing
    )


    output_path = Path(
        args.out
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    output_path.write_text(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )


    print(
        "RenderDoc summary written to:",
        output_path
    )

    print(
        "Timing available:",
        summary["timing"]["available"]
    )

    print(
        "Validation warnings:",
        summary["validation"]["warningCount"]
    )


if __name__ == "__main__":
    main()