import argparse
import json
import math
from pathlib import Path
from datetime import datetime, UTC


SNAPSHOT_VERSION = 1


DEFAULT_INTERNAL_PASS_SCOPES = (
    Path("Saved")
    / "TAAgent"
    / "internal_pass_scopes.json"
)

DEFAULT_INTERNAL_PASS_WORKLOAD = (
    Path("Saved")
    / "TAAgent"
    / "internal_pass_workload.json"
)


def load_json(path):
    if not path:
        return None

    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(path)

    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    # Unreal MCP 当前通常包一层 returnValue
    if isinstance(data, dict) and "returnValue" in data:
        return data["returnValue"]

    return data


def try_load_json(path, default=None):
    """
    Non-fatal JSON load.

    Internal pass inputs are optional for the
    PerformanceSnapshot: a missing or unreadable
    file must not fail the whole build.
    """

    try:
        data = load_json(path)
        return data, None

    except Exception as exc:
        return default, str(exc)


def nearly_equal(a, b, tolerance=1e-4):
    return math.isclose(
        float(a),
        float(b),
        rel_tol=tolerance,
        abs_tol=tolerance
    )


def validate_vector_conversion(
    raw_uu,
    meters,
    kilometers,
    path,
    warnings
):
    """
    UE default:
        1 UU = 1 cm
        meters = UU * 0.01
        kilometers = UU * 0.00001
    """

    if not all([
        isinstance(raw_uu, dict),
        isinstance(meters, dict),
        isinstance(kilometers, dict),
    ]):
        return

    for axis in ("x", "y", "z"):
        if axis not in raw_uu:
            continue

        uu = raw_uu.get(axis, 0)
        m = meters.get(axis, 0)
        km = kilometers.get(axis, 0)

        expected_m = uu * 0.01
        expected_km = uu * 0.00001

        if not nearly_equal(m, expected_m):
            warnings.append({
                "type": "UNIT_CONVERSION_MISMATCH",
                "path": f"{path}.{axis}",
                "raw_uu": uu,
                "reported_meters": m,
                "expected_meters": expected_m,
            })

        if not nearly_equal(km, expected_km):
            warnings.append({
                "type": "UNIT_CONVERSION_MISMATCH",
                "path": f"{path}.{axis}",
                "raw_uu": uu,
                "reported_kilometers": km,
                "expected_kilometers": expected_km,
            })


def validate_selected_actors(selected, warnings):
    if not selected:
        return

    actors = selected.get("actors", [])

    for actor_index, actor in enumerate(actors):

        actor_path = f"selected.actors[{actor_index}]"

        validate_vector_conversion(
            actor.get("boundsSizeUU"),
            actor.get("boundsSizeMeters"),
            actor.get("boundsSizeKilometers"),
            f"{actor_path}.bounds",
            warnings,
        )

        components = actor.get(
            "staticMeshComponents",
            []
        )

        expected_count = actor.get(
            "staticMeshComponentCount"
        )

        if (
            expected_count is not None
            and not actor.get("bMeshComponentsTruncated", False)
            and expected_count != len(components)
        ):
            warnings.append({
                "type": "COMPONENT_COUNT_MISMATCH",
                "path": actor_path,
                "reported": expected_count,
                "returned": len(components),
            })

        for component_index, component in enumerate(components):

            component_path = (
                f"{actor_path}."
                f"staticMeshComponents[{component_index}]"
            )

            validate_vector_conversion(
                component.get("boundsSizeUU"),
                component.get("boundsSizeMeters"),
                component.get("boundsSizeKilometers"),
                f"{component_path}.bounds",
                warnings,
            )

            lod_count = component.get("lODCount")
            lods = component.get("lODs", [])

            if (
                lod_count is not None
                and lod_count != len(lods)
            ):
                warnings.append({
                    "type": "LOD_COUNT_MISMATCH",
                    "path": component_path,
                    "reported": lod_count,
                    "returned": len(lods),
                })

            for lod in lods:
                triangle_count = lod.get(
                    "triangleCount",
                    0
                )

                if triangle_count < 0:
                    warnings.append({
                        "type": "INVALID_TRIANGLE_COUNT",
                        "path": component_path,
                        "triangleCount": triangle_count,
                    })


def build_scene_snapshot(scene):
    if not scene:
        return None

    scene_data = scene.get("scene", {})
    renderer = scene.get("renderer", {})

    return {
        "world": {
            "levelPackage": scene.get(
                "levelPackage"
            ),
            "worldName": scene.get(
                "worldName"
            ),
        },

        "viewport": {
            "width": scene.get(
                "viewportWidth",
                0
            ),
            "height": scene.get(
                "viewportHeight",
                0
            ),
        },

        "renderer": {
            "rhi": scene.get("rHI"),
            "shaderPlatform": scene.get(
                "shaderPlatform"
            ),

            "nanite": {
                "enabled": renderer.get(
                    "bNaniteEnabled",
                    False
                ),
                "cvar": renderer.get(
                    "naniteCVar",
                    -1
                ),
            },

            "virtualShadowMaps": {
                "enabled": renderer.get(
                    "bVirtualShadowMapsEnabled",
                    False
                ),
                "cvar": renderer.get(
                    "virtualShadowMapsCVar",
                    -1
                ),
            },

            "globalIllumination": {
                "method": renderer.get(
                    "dynamicGIMethod"
                ),
                "cvar": renderer.get(
                    "dynamicGIMethodCVar",
                    -1
                ),
            },

            "reflections": {
                "method": renderer.get(
                    "reflectionMethod"
                ),
                "cvar": renderer.get(
                    "reflectionMethodCVar",
                    -1
                ),
            },
        },

        "loadedScene": {
            "actorCount": scene_data.get(
                "loadedActorCount",
                0
            ),

            "regularStaticMeshComponents":
                scene_data.get(
                    "regularStaticMeshComponentCount",
                    0
                ),

            "ismComponents":
                scene_data.get(
                    "iSMComponentCount",
                    0
                ),

            "hismComponents":
                scene_data.get(
                    "hISMComponentCount",
                    0
                ),

            "logicalISMInstances":
                scene_data.get(
                    "logicalInstanceCount",
                    0
                ),

            "renderISMInstances":
                scene_data.get(
                    "renderInstanceCount",
                    0
                ),

            "pcgProceduralISMComponents":
                scene_data.get(
                    "pCGProceduralISMComponentCount",
                    0
                ),

            "gpuProceduralInstances":
                scene_data.get(
                    "gPUProceduralInstanceCount",
                    0
                ),

            "lights":
                scene_data.get(
                    "lightComponentCount",
                    0
                ),

            "shadowCastingLights":
                scene_data.get(
                    "shadowCastingLightComponentCount",
                    0
                ),

            "pcgComponents":
                scene_data.get(
                    "pCGComponentCount",
                    0
                ),

            "generatedPCGComponents":
                scene_data.get(
                    "generatedPCGComponentCount",
                    0
                ),
        },
    }


def build_selected_snapshot(selected):
    if not selected:
        return None

    return {
        "selectedActorCount":
            selected.get(
                "selectedActorCount",
                0
            ),

        "truncated":
            selected.get(
                "bActorsTruncated",
                False
            ),

        "actors":
            selected.get(
                "actors",
                []
            ),
    }

def build_renderdoc_snapshot(
    renderdoc,
    internal_passes=None
):
    if not renderdoc:
        return {
            "available": False,

            "internalPasses":
                (
                    internal_passes
                    if internal_passes is not None
                    else build_unavailable_internal_passes(
                        "Internal pass inputs were "
                        "not provided."
                    )
                ),
        }

    return {
        "available": True,

        "capturePath":
            renderdoc.get(
                "capturePath"
            ),

        "api":
            renderdoc.get(
                "api"
            ),

        "capture":
            renderdoc.get(
                "capture",
                {}
            ),

        "frame":
            renderdoc.get(
                "frame",
                {}
            ),

        "passes":
            renderdoc.get(
                "passes",
                []
            ),

        "timing":
            renderdoc.get(
                "timing",
                {}
            ),

        "structuralRanking":
            renderdoc.get(
                "structuralRanking",
                {}
            ),

        "largestResourcesReported":
            renderdoc.get(
                "largestResourcesReported",
                []
            ),

        "validation":
            renderdoc.get(
                "validation",
                {}
            ),

        "semantics":
            renderdoc.get(
                "semantics",
                {}
            ),

        "internalPasses":
            (
                internal_passes
                if internal_passes is not None
                else build_unavailable_internal_passes(
                    "Internal pass inputs were "
                    "not provided."
                )
            ),
    }


def build_unavailable_internal_passes(reason):
    """
    Internal pass inputs are missing or unreadable.

    The overall PerformanceSnapshot must still
    build successfully.
    """

    return {
        "available": False,
        "reason": reason,
    }


def validate_internal_passes(workload_data):
    """
    Internal Pass Validator.

    Checks the internal pass workload output and
    the merged pass records. Returns non-fatal
    warnings; it never aborts the snapshot.
    """

    warnings = []

    if not isinstance(workload_data, dict):
        warnings.append({
            "type":
                "INTERNAL_PASS_WORKLOAD_INVALID",

            "message":
                "internal_pass_workload.json "
                "is not a JSON object",
        })

        return warnings

    # A. The workload builder itself must be clean.
    workload_validation = workload_data.get(
        "validation",
        {}
    )

    workload_warning_count = workload_validation.get(
        "warningCount",
        0
    )

    if workload_warning_count != 0:
        warnings.append({
            "type":
                "INTERNAL_PASS_WORKLOAD_WARNING",

            "warningCount":
                workload_warning_count,

            "sourceWarnings":
                workload_validation.get(
                    "warnings",
                    []
                ),
        })

    summary = workload_data.get(
        "summary",
        {}
    )

    # B. No scope may be stuck without an
    # execution scope.
    pending = summary.get(
        "pendingExecutionScopeCount",
        0
    )

    if pending != 0:
        warnings.append({
            "type":
                "INTERNAL_PASS_SCOPE_PENDING",

            "pendingExecutionScopeCount":
                pending,
        })

    # C. No execution scope may lack its
    # detail JSON.
    missing = summary.get(
        "missingDetailCount",
        0
    )

    if missing != 0:
        warnings.append({
            "type":
                "INTERNAL_PASS_DETAIL_MISSING",

            "missingDetailCount":
                missing,
        })

    passes = workload_data.get(
        "passes",
        {}
    )

    if not isinstance(passes, dict):
        passes = {}

    for pass_name, record in passes.items():

        if not isinstance(record, dict):
            continue

        # D. Ready passes must reference an
        # execution event.
        if record.get("status") == "ready":
            execution = record.get(
                "execution",
                {}
            )

            if execution.get("eventId") is None:
                warnings.append({
                    "type":
                        "INTERNAL_PASS_EXECUTION_EVENT_MISSING",

                    "pass":
                        pass_name,

                    "execution":
                        execution,
                })

        # E. Compute scopes legitimately report
        # rawElementInstanceWork == 0. Deliberately
        # no warning is generated for that case.
        #
        # F. Composite / non-rankable scopes must not
        # enter structural ranking; that exclusion is
        # enforced by build_structural_ranking filters.
        if record.get("workloadMode") == "compute":
            continue

    return warnings


def build_structural_ranking(passes):
    """
    Structural rankings are strictly separated by
    metric family. There is deliberately NO
    cross-family total ranking.

    draw:
        rankable, status ready, workloadMode draw.
        Sorted by rawElementInstanceWork descending.

    compute:
        rankable, status ready, workloadMode compute.
        Sorted by meshDispatchCount, then
        dispatchCount. Raw fields are kept; no
        combined score is generated.

    mixed:
        rankable, status ready, workloadMode mixed.
        Raw metrics are listed; no ordering across
        families, no combined score.

    Composite scopes (e.g. shadowDepths,
    container_only) and rankable == false never
    enter any ranking.
    """

    draw = []
    compute = []
    mixed = []

    for pass_name, record in passes.items():

        if not isinstance(record, dict):
            continue

        if record.get("status") != "ready":
            continue

        if not record.get("rankable"):
            continue

        workload_mode = record.get(
            "workloadMode"
        )

        workload = record.get(
            "workload",
            {}
        )

        if workload_mode == "draw":
            draw.append({
                "pass":
                    pass_name,

                "rawElementInstanceWork":
                    workload.get(
                        "rawElementInstanceWork",
                        0
                    ),

                "drawCount":
                    workload.get(
                        "drawCount",
                        0
                    ),

                "sumNumIndicesRaw":
                    workload.get(
                        "sumNumIndicesRaw",
                        0
                    ),
            })

        elif workload_mode == "compute":
            compute.append({
                "pass":
                    pass_name,

                "meshDispatchCount":
                    workload.get(
                        "meshDispatchCount",
                        0
                    ),

                "dispatchCount":
                    workload.get(
                        "dispatchCount",
                        0
                    ),
            })

        elif workload_mode == "mixed":
            mixed.append({
                "pass":
                    pass_name,

                "drawCount":
                    workload.get(
                        "drawCount",
                        0
                    ),

                "dispatchCount":
                    workload.get(
                        "dispatchCount",
                        0
                    ),

                "meshDispatchCount":
                    workload.get(
                        "meshDispatchCount",
                        0
                    ),

                "rawElementInstanceWork":
                    workload.get(
                        "rawElementInstanceWork",
                        0
                    ),
            })

        # composite / unknown modes are never ranked.

    draw.sort(
        key=lambda entry: entry[
            "rawElementInstanceWork"
        ],
        reverse=True
    )

    compute.sort(
        key=lambda entry: (
            entry["meshDispatchCount"],
            entry["dispatchCount"],
        ),
        reverse=True
    )

    return {
        "draw": draw,
        "compute": compute,
        "mixed": mixed,
    }


def build_scope_definition_record(
    pass_name,
    scope
):
    """
    Definition-only record for a scope that has no
    entry in the workload file. Contains no
    workload numbers.
    """

    rankable = bool(
        scope.get(
            "rankable",
            True
        )
    )

    return {
        "name":
            pass_name,

        "inclusive":
            scope.get(
                "inclusive",
                {}
            ),

        "execution":
            scope.get(
                "execution",
                {}
            ),

        "selectionMethod":
            scope.get(
                "selectionMethod"
            ),

        "workloadMode":
            scope.get(
                "workloadMode",
                "mixed"
            ),

        "rankable":
            rankable,

        "scopeValidated":
            bool(
                scope.get(
                    "validated",
                    False
                )
            ),

        "subScopes":
            scope.get(
                "subScopes",
                []
            ),

        "metricPolicy": {
            "rankable":
                rankable,

            "primaryMetric":
                None,

            "reason":
                "Scope definition only. "
                "No workload data available.",
        },

        "status":
            "missing_workload",

        "workload":
            None,
    }


def merge_pass_definitions(
    scopes_data,
    workload_passes
):
    """
    The workload file is the primary fact source.

    Scopes only supplement pass definitions that are
    missing from the workload file. Workload is
    never recomputed from scopes.
    """

    merged = {}

    for pass_name, record in workload_passes.items():
        merged[pass_name] = record

    scopes_passes = (
        scopes_data.get(
            "passes",
            {}
        )
        if isinstance(
            scopes_data,
            dict
        )
        else {}
    )

    if not isinstance(scopes_passes, dict):
        scopes_passes = {}

    for pass_name, scope in scopes_passes.items():

        if pass_name in merged:
            continue

        merged[pass_name] = (
            build_scope_definition_record(
                pass_name,
                scope
            )
        )

    return merged


def build_internal_pass_snapshot(
    scopes_data,
    workload_data,
    scopes_path=None,
    workload_path=None
):
    """
    Merge internal_pass_scopes.json and
    internal_pass_workload.json into the
    renderdoc.internalPasses block.

    The workload file is the primary fact source
    for passes. The scopes file only supplements
    scope definitions and provenance; no workload
    is recomputed here.

    Returns:
        (internal_passes, warnings)
    """

    workload_passes = (
        workload_data.get(
            "passes",
            {}
        )
        if isinstance(
            workload_data,
            dict
        )
        else {}
    )

    if not isinstance(workload_passes, dict):
        workload_passes = {}

    passes = merge_pass_definitions(
        scopes_data,
        workload_passes
    )

    warnings = validate_internal_passes(
        workload_data
    )

    semantics = (
        dict(
            workload_data.get(
                "semantics",
                {}
            )
        )
        if isinstance(
            workload_data,
            dict
        )
        else {}
    )

    semantics["structuralRanking"] = (
        "Structural rankings are separated by metric "
        "family (draw / compute / mixed). No "
        "cross-family total ranking exists. "
        "No GPU timing is inferred."
    )

    internal_passes = {
        "available":
            True,

        "summary":
            (
                workload_data.get(
                    "summary",
                    {}
                )
                if isinstance(
                    workload_data,
                    dict
                )
                else {}
            ),

        "passes":
            passes,

        "structuralRanking":
            build_structural_ranking(
                passes
            ),

        "validation": {
            "warningCount":
                len(warnings),

            "warnings":
                warnings,
        },

        "semantics":
            semantics,

        "provenance": {
            "scopesFile":
                str(
                    scopes_path
                )
                if scopes_path
                else None,

            "workloadFile":
                str(
                    workload_path
                )
                if workload_path
                else None,
        },
    }

    return internal_passes, warnings


def tag_warning_source(source, warning):
    """
    Copy a warning and prepend a "source" field.

    The submodule's own validation block keeps its
    original entries untouched.
    """

    entry = dict(warning)
    entry.pop("source", None)

    return {
        "source": source,
        **entry,
    }


def collect_validation(
    scene,
    selected,
    renderdoc,
    internal_passes,
    internal_warnings
):
    """
    Aggregate every validation source into the
    top-level snapshot validation block.

    Sources:

        scene           Scene / UE validation
        renderdoc       RenderDoc validation
        internalPasses  Internal pass validation
        snapshot        PerformanceSnapshot own validation

    Submodule validation blocks (renderdoc.validation,
    renderdoc.internalPasses.validation) are left as-is.

    Every warning is aggregated at most once.
    """

    warnings = []
    seen = set()

    def add(source, entries):
        for warning in entries or []:

            if not isinstance(warning, dict):
                continue

            entry = tag_warning_source(
                source,
                warning
            )

            key = json.dumps(
                entry,
                sort_keys=True,
                default=str
            )

            if key in seen:
                continue

            seen.add(key)
            warnings.append(entry)

    # Scene / UE validation: validation blocks carried by
    # the scene inputs, plus the selected-actor checks
    # performed by this builder on UE scene data.
    scene_validation = (
        scene.get(
            "validation",
            {}
        )
        if isinstance(
            scene,
            dict
        )
        else {}
    )

    add(
        "scene",
        scene_validation.get(
            "warnings",
            []
        )
    )

    selected_validation = (
        selected.get(
            "validation",
            {}
        )
        if isinstance(
            selected,
            dict
        )
        else {}
    )

    add(
        "scene",
        selected_validation.get(
            "warnings",
            []
        )
    )

    scene_warnings = []

    validate_selected_actors(
        selected,
        scene_warnings
    )

    add(
        "scene",
        scene_warnings
    )

    # RenderDoc validation.
    renderdoc_validation = (
        renderdoc.get(
            "validation",
            {}
        )
        if isinstance(
            renderdoc,
            dict
        )
        else {}
    )

    add(
        "renderdoc",
        renderdoc_validation.get(
            "warnings",
            []
        )
    )

    # Internal pass validation.
    internal_validation = {}

    if (
        isinstance(internal_passes, dict)
        and internal_passes.get("available")
    ):
        internal_validation = internal_passes.get(
            "validation",
            {}
        )

    add(
        "internalPasses",
        internal_validation.get(
            "warnings",
            []
        )
    )

    # PerformanceSnapshot own validation (e.g. internal
    # pass inputs unavailable). Duplicates against the
    # sources above are dropped by the dedup guard.
    add(
        "snapshot",
        internal_warnings
    )

    return warnings


def build_snapshot(
    scene,
    selected,
    renderdoc,
    internal_passes=None,
    internal_warnings=None
):
    warnings = collect_validation(
        scene,
        selected,
        renderdoc,
        internal_passes,
        internal_warnings
    )

    snapshot = {
        "schemaVersion":
            SNAPSHOT_VERSION,

        "generatedAtUTC":
            datetime.now(UTC)
            .isoformat(timespec="seconds"),

        "scene":
            build_scene_snapshot(
                scene
            ),

        "selection":
            build_selected_snapshot(
                selected
            ),

        "renderdoc":
            build_renderdoc_snapshot(
                renderdoc,
                internal_passes
            ),

        "validation": {
            "warningCount":
                len(warnings),

            "warnings":
                warnings,
        },

        "semantics": {
            "unrealUnits": {
                "defaultMeaning":
                    "centimeters",

                "metersPerUU":
                    0.01,

                "kilometersPerUU":
                    0.00001,
            },

            "triangleMetrics": {
                "submittedTriangles":
                    (
                        "Triangle/primitives "
                        "submitted by draw calls; "
                        "not equivalent to "
                        "rasterized or shaded triangles."
                    )
            },

            "instanceMetrics": {
                "logicalISMInstances":
                    (
                        "Logical instances reported by "
                        "regular ISM/HISM components."
                    ),

                "renderISMInstances":
                    (
                        "Render-side instances reported by "
                        "regular ISM/HISM components."
                    ),

                "gpuProceduralInstances":
                    (
                        "Instances reported by loaded "
                        "PCGProceduralISMComponents; "
                        "not equivalent to current-frame "
                        "visible instances."
                    ),
            },
        },
    }

    return snapshot


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--scene",
        required=True
    )

    parser.add_argument(
        "--selected"
    )

    parser.add_argument(
        "--renderdoc"
    )

    parser.add_argument(
        "--internal-pass-scopes",
        default=None,
        help=(
            "Optional internal_pass_scopes.json. "
            "Defaults to Saved/TAAgent/"
            "internal_pass_scopes.json"
        )
    )

    parser.add_argument(
        "--internal-pass-workload",
        default=None,
        help=(
            "Optional internal_pass_workload.json. "
            "Defaults to Saved/TAAgent/"
            "internal_pass_workload.json"
        )
    )

    parser.add_argument(
        "--out",
        required=True
    )

    args = parser.parse_args()

    scene = load_json(args.scene)
    selected = load_json(args.selected)
    renderdoc = load_json(args.renderdoc)

    scopes_path = (
        Path(
            args.internal_pass_scopes
        )
        if args.internal_pass_scopes
        else DEFAULT_INTERNAL_PASS_SCOPES
    )

    workload_path = (
        Path(
            args.internal_pass_workload
        )
        if args.internal_pass_workload
        else DEFAULT_INTERNAL_PASS_WORKLOAD
    )

    scopes_data, scopes_error = try_load_json(
        scopes_path
    )

    workload_data, workload_error = try_load_json(
        workload_path
    )

    internal_passes = None
    internal_warnings = []

    if (
        scopes_data is None
        or workload_data is None
    ):
        reasons = []

        if scopes_data is None:
            message = (
                "scopes file not readable: "
                + str(scopes_path)
            )

            if scopes_error:
                message += (
                    " (" + scopes_error + ")"
                )

            reasons.append(
                message
            )

        if workload_data is None:
            message = (
                "workload file not readable: "
                + str(workload_path)
            )

            if workload_error:
                message += (
                    " (" + workload_error + ")"
                )

            reasons.append(
                message
            )

        reason = "; ".join(
            reasons
        )

        internal_passes = (
            build_unavailable_internal_passes(
                reason
            )
        )

        internal_warnings.append({
            "type":
                "INTERNAL_PASS_UNAVAILABLE",

            "reason":
                reason,
        })

    else:
        internal_passes, internal_warnings = (
            build_internal_pass_snapshot(
                scopes_data,
                workload_data,
                scopes_path,
                workload_path
            )
        )

    snapshot = build_snapshot(
        scene,
        selected,
        renderdoc,
        internal_passes,
        internal_warnings
    )

    output_path = Path(args.out)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with output_path.open(
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            snapshot,
            f,
            ensure_ascii=False,
            indent=2
        )

    print(
        f"PerformanceSnapshot written to: "
        f"{output_path}"
    )

    print(
        f"Validation warnings: "
        f"{snapshot['validation']['warningCount']}"
    )

    internal = snapshot[
        "renderdoc"
    ][
        "internalPasses"
    ]

    print(
        f"Internal passes available: "
        f"{internal['available']}"
    )

    if internal["available"]:
        print(
            f"Internal pass validation warnings: "
            f"{internal['validation']['warningCount']}"
        )


if __name__ == "__main__":
    main()