import argparse
import json
from pathlib import Path
from datetime import datetime, UTC


REPORT_SCHEMA_VERSION = 1


def load_json(path):
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(
            f"Snapshot file does not exist: {path}"
        )

    text = path.read_text(
        encoding="utf-8-sig"
    ).strip()

    if not text:
        raise ValueError(
            f"Snapshot file is empty: {path}"
        )

    try:
        data = json.loads(text)

    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON file: {path}\n{exc}"
        ) from exc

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


def safe_bool(value, default=False):
    if isinstance(value, bool):
        return value

    return default


def as_dict(value):
    if isinstance(value, dict):
        return value

    return {}


def as_list(value):
    if isinstance(value, list):
        return value

    return []


def get_pass(passes, pass_name):
    return passes.get(pass_name)


# =========================================================
# status
# =========================================================

def gpu_timing_available(snapshot):
    """
    GPU timing availability is copied strictly from
    snapshot.renderdoc.timing.available. This builder
    never judges timing availability on its own.
    """

    renderdoc = as_dict(
        snapshot.get("renderdoc")
    )

    timing = as_dict(
        renderdoc.get("timing")
    )

    return safe_bool(
        timing.get("available")
    )


def build_status(snapshot):
    renderdoc = as_dict(
        snapshot.get("renderdoc")
    )

    internal_passes = as_dict(
        renderdoc.get("internalPasses")
    )

    validation = as_dict(
        snapshot.get("validation")
    )

    return {
        "snapshotValid": (
            isinstance(snapshot, dict)
            and "schemaVersion" in snapshot
            and "scene" in snapshot
            and "renderdoc" in snapshot
        ),

        "snapshotWarningCount":
            safe_int(
                validation.get("warningCount")
            ),

        "renderdocAvailable":
            safe_bool(
                renderdoc.get("available")
            ),

        "internalPassesAvailable":
            safe_bool(
                internal_passes.get("available")
            ),

        "gpuTimingAvailable":
            gpu_timing_available(
                snapshot
            ),
    }


# =========================================================
# sceneOverview
# =========================================================

def build_scene_overview(snapshot):
    scene = as_dict(
        snapshot.get("scene")
    )

    world = as_dict(
        scene.get("world")
    )

    viewport = as_dict(
        scene.get("viewport")
    )

    renderer = as_dict(
        scene.get("renderer")
    )

    nanite = as_dict(
        renderer.get("nanite")
    )

    virtual_shadow_maps = as_dict(
        renderer.get("virtualShadowMaps")
    )

    global_illumination = as_dict(
        renderer.get("globalIllumination")
    )

    reflections = as_dict(
        renderer.get("reflections")
    )

    loaded_scene = as_dict(
        scene.get("loadedScene")
    )

    return {
        "worldName":
            world.get("worldName"),

        "levelPackage":
            world.get("levelPackage"),

        "viewport": {
            "width":
                safe_int(
                    viewport.get("width")
                ),

            "height":
                safe_int(
                    viewport.get("height")
                ),
        },

        "renderer": {
            "rhi":
                renderer.get("rhi"),

            "shaderPlatform":
                renderer.get("shaderPlatform"),

            "naniteEnabled":
                safe_bool(
                    nanite.get("enabled")
                ),

            "virtualShadowMapsEnabled":
                safe_bool(
                    virtual_shadow_maps.get("enabled")
                ),

            "globalIlluminationMethod":
                global_illumination.get("method"),

            "reflectionMethod":
                reflections.get("method"),
        },

        "scene": {
            "actorCount":
                safe_int(
                    loaded_scene.get("actorCount")
                ),

            "regularStaticMeshComponents":
                safe_int(
                    loaded_scene.get(
                        "regularStaticMeshComponents"
                    )
                ),

            "ismComponents":
                safe_int(
                    loaded_scene.get("ismComponents")
                ),

            "hismComponents":
                safe_int(
                    loaded_scene.get("hismComponents")
                ),

            "logicalISMInstances":
                safe_int(
                    loaded_scene.get(
                        "logicalISMInstances"
                    )
                ),

            "renderISMInstances":
                safe_int(
                    loaded_scene.get(
                        "renderISMInstances"
                    )
                ),

            "gpuProceduralInstances":
                safe_int(
                    loaded_scene.get(
                        "gpuProceduralInstances"
                    )
                ),

            "lights":
                safe_int(
                    loaded_scene.get("lights")
                ),

            "shadowCastingLights":
                safe_int(
                    loaded_scene.get(
                        "shadowCastingLights"
                    )
                ),

            "pcgComponents":
                safe_int(
                    loaded_scene.get("pcgComponents")
                ),

            "generatedPCGComponents":
                safe_int(
                    loaded_scene.get(
                        "generatedPCGComponents"
                    )
                ),
        },
    }


# =========================================================
# selectedActors
# =========================================================

def build_component_summary(component):
    lods = []

    for lod in as_list(
        component.get("lODs")
    ):
        lods.append({
            "lodIndex":
                lod.get("lODIndex"),

            "triangleCount":
                safe_int(
                    lod.get("triangleCount")
                ),
        })

    materials = []

    for material in as_list(
        component.get("materials")
    ):
        materials.append({
            "materialName":
                material.get("materialName"),

            "blendMode":
                material.get("blendMode"),

            "masked":
                safe_bool(
                    material.get("bMasked")
                ),

            "twoSided":
                safe_bool(
                    material.get("bTwoSided")
                ),

            "usesWorldPositionOffset":
                safe_bool(
                    material.get(
                        "bUsesWorldPositionOffset"
                    )
                ),
        })

    return {
        "componentName":
            component.get("componentName"),

        "componentType":
            component.get("componentType"),

        "meshName":
            component.get("meshName"),

        "mobility":
            component.get("mobility"),

        "visible":
            safe_bool(
                component.get("bVisible")
            ),

        "castShadow":
            safe_bool(
                component.get("bCastShadow")
            ),

        "proceduralInstanceCount":
            safe_int(
                component.get(
                    "proceduralInstanceCount"
                )
            ),

        "logicalInstanceCount":
            safe_int(
                component.get(
                    "logicalInstanceCount"
                )
            ),

        "renderInstanceCount":
            safe_int(
                component.get(
                    "renderInstanceCount"
                )
            ),

        "naniteConfigured":
            safe_bool(
                component.get("bNaniteConfigured")
            ),

        "hasValidNaniteData":
            safe_bool(
                component.get("bHasValidNaniteData")
            ),

        "lods":
            lods,

        "materials":
            materials,
    }


def build_selected_actors(snapshot):
    selection = as_dict(
        snapshot.get("selection")
    )

    actors = []

    for actor in as_list(
        selection.get("actors")
    ):
        components = []

        for component in as_list(
            actor.get("staticMeshComponents")
        ):
            components.append(
                build_component_summary(
                    component
                )
            )

        actors.append({
            "actorLabel":
                actor.get("actorLabel"),

            "actorClass":
                actor.get("actorClass"),

            "boundsSizeMeters":
                as_dict(
                    actor.get("boundsSizeMeters")
                ),

            "components":
                components,
        })

    return actors


# =========================================================
# renderOverview
# =========================================================

def build_render_overview(snapshot, status):
    renderdoc = as_dict(
        snapshot.get("renderdoc")
    )

    capture = as_dict(
        renderdoc.get("capture")
    )

    frame = as_dict(
        renderdoc.get("frame")
    )

    timing = as_dict(
        renderdoc.get("timing")
    )

    internal_passes = as_dict(
        renderdoc.get("internalPasses")
    )

    renderdoc_validation = as_dict(
        renderdoc.get("validation")
    )

    internal_validation = as_dict(
        internal_passes.get("validation")
    )

    return {
        "capture": {
            "api":
                renderdoc.get("api"),

            "totalDraws":
                safe_int(
                    capture.get("totalDraws")
                ),

            "totalEvents":
                safe_int(
                    capture.get("totalEvents")
                ),
        },

        "frame": {
            "drawCount":
                safe_int(
                    frame.get("drawCount")
                ),

            "dispatchCount":
                safe_int(
                    frame.get("dispatchCount")
                ),

            "reportedTriangleCount":
                safe_int(
                    frame.get(
                        "reportedTriangleCount"
                    )
                ),
        },

        "timing": {
            "available":
                timing.get("available"),

            "source":
                timing.get("source"),

            "note":
                timing.get("note"),
        },

        "dataQuality": {
            "renderdocWarningCount":
                safe_int(
                    renderdoc_validation.get(
                        "warningCount"
                    )
                ),

            "internalPassWarningCount":
                safe_int(
                    internal_validation.get(
                        "warningCount"
                    )
                ),

            "snapshotWarningCount":
                status.get(
                    "snapshotWarningCount",
                    0
                ),
        },
    }


# =========================================================
# structuralFindings
# =========================================================

def pass_execution_event_id(passes, pass_name):
    record = get_pass(
        passes,
        pass_name
    )

    if not isinstance(record, dict):
        return None

    execution = as_dict(
        record.get("execution")
    )

    return execution.get("eventId")


def build_draw_finding(
    entry,
    passes,
    warnings
):
    pass_name = entry.get(
        "pass"
    )

    record = get_pass(
        passes,
        pass_name
    )

    execution_event_id = None
    top_draws = []

    if isinstance(record, dict):
        execution = as_dict(
            record.get("execution")
        )

        execution_event_id = execution.get(
            "eventId"
        )

        for draw in as_list(
            record.get("topDraws")
        )[:3]:
            top_draws.append({
                "eventId":
                    draw.get("eventId"),

                "numIndicesRaw":
                    safe_int(
                        draw.get("numIndicesRaw")
                    ),

                "numInstancesRaw":
                    safe_int(
                        draw.get("numInstancesRaw")
                    ),

                "rawElementInstanceWork":
                    safe_int(
                        draw.get(
                            "rawElementInstanceWork"
                        )
                    ),
            })

    else:
        warnings.append({
            "type":
                "REPORT_PASS_DATA_MISSING",

            "pass":
                pass_name,

            "reason":
                "Pass record missing from "
                "internalPasses.passes",
        })

    return {
        "pass":
            pass_name,

        "metricFamily":
            "draw",

        "rawElementInstanceWork":
            safe_int(
                entry.get(
                    "rawElementInstanceWork"
                )
            ),

        "drawCount":
            safe_int(
                entry.get("drawCount")
            ),

        "sumNumIndicesRaw":
            safe_int(
                entry.get("sumNumIndicesRaw")
            ),

        "executionEventId":
            execution_event_id,

        "topEvidence":
            top_draws,
    }


def build_compute_finding(
    entry,
    passes,
    warnings
):
    pass_name = entry.get(
        "pass"
    )

    record = get_pass(
        passes,
        pass_name
    )

    execution_event_id = None
    substage_evidence = []

    if isinstance(record, dict):
        execution = as_dict(
            record.get("execution")
        )

        execution_event_id = execution.get(
            "eventId"
        )

        for child in as_list(
            record.get("directChildren")
        ):
            workload = as_dict(
                child.get("workload")
            )

            if safe_int(
                workload.get("dispatchCount")
            ) <= 0:
                continue

            substage_evidence.append({
                "eventId":
                    child.get("eventId"),

                "name":
                    child.get(
                        "name",
                        ""
                    ),

                "dispatchCount":
                    safe_int(
                        workload.get(
                            "dispatchCount"
                        )
                    ),

                "descendantActionCount":
                    safe_int(
                        workload.get(
                            "descendantActionCount"
                        )
                    ),
            })

            if len(substage_evidence) >= 5:
                break

    else:
        warnings.append({
            "type":
                "REPORT_PASS_DATA_MISSING",

            "pass":
                pass_name,

            "reason":
                "Pass record missing from "
                "internalPasses.passes",
        })

    return {
        "pass":
            pass_name,

        "metricFamily":
            "compute",

        "dispatchCount":
            safe_int(
                entry.get("dispatchCount")
            ),

        "meshDispatchCount":
            safe_int(
                entry.get("meshDispatchCount")
            ),

        "executionEventId":
            execution_event_id,

        "substageEvidence":
            substage_evidence,
    }


def build_mixed_finding(
    entry,
    passes,
    warnings
):
    pass_name = entry.get(
        "pass"
    )

    record = get_pass(
        passes,
        pass_name
    )

    execution_event_id = None
    sub_scopes = []

    if isinstance(record, dict):
        execution = as_dict(
            record.get("execution")
        )

        execution_event_id = execution.get(
            "eventId"
        )

        sub_scopes = as_list(
            record.get("subScopes")
        )

    else:
        warnings.append({
            "type":
                "REPORT_PASS_DATA_MISSING",

            "pass":
                pass_name,

            "reason":
                "Pass record missing from "
                "internalPasses.passes",
        })

    return {
        "pass":
            pass_name,

        "metricFamily":
            "mixed",

        "drawCount":
            safe_int(
                entry.get("drawCount")
            ),

        "dispatchCount":
            safe_int(
                entry.get("dispatchCount")
            ),

        "meshDispatchCount":
            safe_int(
                entry.get("meshDispatchCount")
            ),

        "rawElementInstanceWork":
            safe_int(
                entry.get(
                    "rawElementInstanceWork"
                )
            ),

        "executionEventId":
            execution_event_id,

        "subScopes":
            sub_scopes,
    }


def build_structural_findings(snapshot, warnings):
    renderdoc = as_dict(
        snapshot.get("renderdoc")
    )

    internal_passes = as_dict(
        renderdoc.get("internalPasses")
    )

    ranking = as_dict(
        internal_passes.get("structuralRanking")
    )

    passes = as_dict(
        internal_passes.get("passes")
    )

    draw = []
    compute = []
    mixed = []

    for entry in as_list(
        ranking.get("draw")
    ):
        draw.append(
            build_draw_finding(
                entry,
                passes,
                warnings
            )
        )

    for entry in as_list(
        ranking.get("compute")
    ):
        compute.append(
            build_compute_finding(
                entry,
                passes,
                warnings
            )
        )

    for entry in as_list(
        ranking.get("mixed")
    ):
        mixed.append(
            build_mixed_finding(
                entry,
                passes,
                warnings
            )
        )

    return {
        "draw": draw,
        "compute": compute,
        "mixed": mixed,
    }


# =========================================================
# objectEvidence
# =========================================================

def build_object_evidence(snapshot, warnings):
    """
    Deterministic object evidence extraction.

    Rule A: SingleLayerWater / OceanPlane markers.
    Rule B: selected actor material features
            (Masked / TwoSided / WPO).
    Rule C: NaniteConfigured == false.

    Only facts are recorded. No bottleneck claims.
    """

    renderdoc = as_dict(
        snapshot.get("renderdoc")
    )

    internal_passes = as_dict(
        renderdoc.get("internalPasses")
    )

    passes = as_dict(
        internal_passes.get("passes")
    )

    evidence = []

    # -----------------------------------------------------
    # Rule A: OceanPlane markers inside the canonical
    # SingleLayerWater execution scope.
    # -----------------------------------------------------

    single_layer_water = get_pass(
        passes,
        "singleLayerWater"
    )

    ocean_markers = []

    if isinstance(single_layer_water, dict):

        for child in as_list(
            single_layer_water.get("directChildren")
        ):
            name = child.get(
                "name",
                ""
            )

            if not isinstance(name, str):
                continue

            if "OceanPlane" not in name:
                continue

            workload = as_dict(
                child.get("workload")
            )

            ocean_markers.append({
                "markerEventId":
                    child.get("eventId"),

                "markerName":
                    name,

                "drawCount":
                    safe_int(
                        workload.get("drawCount")
                    ),

                "sumNumIndicesRaw":
                    safe_int(
                        workload.get(
                            "sumNumIndicesRaw"
                        )
                    ),

                "rawElementInstanceWork":
                    safe_int(
                        workload.get(
                            "rawElementInstanceWork"
                        )
                    ),
            })

    if ocean_markers:
        evidence.append({
            "type":
                "render_object_correlation",

            "pass":
                "singleLayerWater",

            "object":
                "OceanPlane",

            "statement":
                (
                    "OceanPlane markers account for "
                    "the structural draw workload inside "
                    "the canonical SingleLayerWater "
                    "execution scope."
                ),

            "evidence":
                ocean_markers,
        })

    # -----------------------------------------------------
    # Rules B + C: selected actor facts.
    # -----------------------------------------------------

    selection = as_dict(
        snapshot.get("selection")
    )

    for actor in as_list(
        selection.get("actors")
    ):
        actor_label = actor.get(
            "actorLabel"
        )

        for component in as_list(
            actor.get("staticMeshComponents")
        ):
            component_name = component.get(
                "componentName"
            )

            mesh_name = component.get(
                "meshName"
            )

            # Rule B: material capability/config facts.
            for material in as_list(
                component.get("materials")
            ):
                masked = safe_bool(
                    material.get("bMasked")
                )

                two_sided = safe_bool(
                    material.get("bTwoSided")
                )

                wpo = safe_bool(
                    material.get(
                        "bUsesWorldPositionOffset"
                    )
                )

                if not (
                    masked
                    or two_sided
                    or wpo
                ):
                    continue

                evidence.append({
                    "type":
                        "selected_actor_material_feature",

                    "actorLabel":
                        actor_label,

                    "componentName":
                        component_name,

                    "meshName":
                        mesh_name,

                    "materialName":
                        material.get(
                            "materialName"
                        ),

                    "masked":
                        masked,

                    "twoSided":
                        two_sided,

                    "usesWorldPositionOffset":
                        wpo,
                })

            # Rule C: Nanite configuration fact.
            nanite_configured = safe_bool(
                component.get("bNaniteConfigured")
            )

            if not nanite_configured:
                evidence.append({
                    "type":
                        "selected_actor_nanite_config",

                    "actorLabel":
                        actor_label,

                    "componentName":
                        component_name,

                    "meshName":
                        mesh_name,

                    "naniteConfigured":
                        False,

                    "statement":
                        (
                            "Nanite is not configured "
                            "for this mesh."
                        ),
                })

    return evidence


# =========================================================
# diagnosticCandidates
# =========================================================

def build_draw_candidates(draw_findings):
    candidates = []

    for rank, item in enumerate(
        draw_findings[:3]
    ):
        candidates.append({
            "id":
                "draw_structural_"
                + item["pass"],

            "category":
                "draw_structural_workload",

            "severityHint":
                "high"
                if rank == 0
                else "medium",

            "confidence":
                "structural",

            "facts": [{
                "rank":
                    rank + 1,

                "rawElementInstanceWork":
                    item["rawElementInstanceWork"],

                "drawCount":
                    item["drawCount"],

                "sumNumIndicesRaw":
                    item["sumNumIndicesRaw"],

                "executionEventId":
                    item["executionEventId"],
            }],

            "reason":
                (
                    "High structural workload "
                    "within the draw metric family."
                ),

            "requiresTimingValidation":
                True,
        })

    return candidates


def build_compute_candidates(compute_findings):
    candidates = []

    for item in compute_findings:
        mesh_dispatch = safe_int(
            item["meshDispatchCount"]
        )

        dispatch = safe_int(
            item["dispatchCount"]
        )

        if not (
            mesh_dispatch > 0
            or dispatch >= 50
        ):
            continue

        candidates.append({
            "id":
                "compute_structural_"
                + item["pass"],

            "category":
                "compute_structural_workload",

            "severityHint":
                "high"
                if mesh_dispatch > 0
                else "medium",

            "confidence":
                "structural",

            "facts": [{
                "dispatchCount":
                    dispatch,

                "meshDispatchCount":
                    mesh_dispatch,

                "executionEventId":
                    item["executionEventId"],
            }],

            "reason":
                (
                    "Significant compute dispatch "
                    "structural workload within the "
                    "compute metric family."
                ),

            "requiresTimingValidation":
                True,
        })

    return candidates


def build_mixed_candidates(mixed_findings):
    candidates = []

    for item in mixed_findings:
        if not (
            safe_int(item["drawCount"]) > 0
            and safe_int(item["dispatchCount"]) > 0
        ):
            continue

        candidates.append({
            "id":
                "mixed_workload_"
                + item["pass"],

            "category":
                "mixed_workload",

            "severityHint":
                "medium",

            "confidence":
                "structural",

            "facts": [{
                "drawCount":
                    item["drawCount"],

                "dispatchCount":
                    item["dispatchCount"],

                "meshDispatchCount":
                    item["meshDispatchCount"],

                "rawElementInstanceWork":
                    item["rawElementInstanceWork"],

                "executionEventId":
                    item["executionEventId"],
            }],

            "reason":
                (
                    "Mixed raster and compute "
                    "structural workload within "
                    "the same scope."
                ),

            "requiresTimingValidation":
                True,
        })

    return candidates


def build_object_candidates(object_evidence, draw_findings):
    candidates = []

    for fact in object_evidence:

        if fact.get("type") != "render_object_correlation":
            continue

        marker_names = [
            entry.get("markerName")
            for entry in as_list(
                fact.get("evidence")
            )
        ]

        draw_call_count = 0
        raw_index_workload = 0

        for entry in as_list(
            fact.get("evidence")
        ):
            draw_call_count += safe_int(
                entry.get("drawCount")
            )

            raw_index_workload += safe_int(
                entry.get(
                    "rawElementInstanceWork"
                )
            )

        top3_draw_passes = [
            item["pass"]
            for item in draw_findings[:3]
        ]

        object_name = fact.get(
            "object",
            "Unknown"
        )

        candidates.append({
            "id":
                "large_object_"
                + object_name,

            "category":
                "large_object_draw_workload",

            "severityHint":
                "high"
                if fact.get("pass") in top3_draw_passes
                else "medium",

            "confidence":
                "structural",

            "facts": [{
                "drawCallCount":
                    draw_call_count,

                "rawElementInstanceWork":
                    raw_index_workload,

                "markerCount":
                    len(marker_names),

                "markers":
                    marker_names,
            }],

            "reason":
                fact.get(
                    "statement",
                    ""
                ),

            "requiresTimingValidation":
                True,
        })

    return candidates


def build_material_candidates(object_evidence):
    candidates = []

    for fact in object_evidence:

        if fact.get("type") != "selected_actor_material_feature":
            continue

        material_name = fact.get(
            "materialName"
        )

        component_name = fact.get(
            "componentName"
        )

        key = ""

        if component_name:
            key += str(component_name)

        if material_name:
            if key:
                key += "_"

            key += str(material_name)

        for char in " /\\.":
            key = key.replace(
                char,
                "_"
            )

        candidates.append({
            "id":
                "material_feature_"
                + key,

            "category":
                "material_complexity_candidate",

            "severityHint":
                "low",

            "confidence":
                "configuration_only",

            "facts": [{
                "materialName":
                    material_name,

                "componentName":
                    component_name,

                "meshName":
                    fact.get("meshName"),

                "masked":
                    fact.get("masked"),

                "twoSided":
                    fact.get("twoSided"),

                "usesWorldPositionOffset":
                    fact.get(
                        "usesWorldPositionOffset"
                    ),
            }],

            "reason":
                (
                    "Material features (Masked / "
                    "TwoSided / WPO) are configuration "
                    "facts. This configuration alone "
                    "does not prove frame-time cost."
                ),

            "requiresTimingValidation":
                True,
        })

    return candidates


def build_diagnostic_candidates(
    structural_findings,
    object_evidence
):
    """
    Structural investigation candidates only.

    No candidate claims to be a GPU bottleneck.
    Every candidate carries requiresTimingValidation.
    """

    draw_findings = structural_findings.get(
        "draw",
        []
    )

    compute_findings = structural_findings.get(
        "compute",
        []
    )

    mixed_findings = structural_findings.get(
        "mixed",
        []
    )

    candidates = []

    candidates.extend(
        build_draw_candidates(
            draw_findings
        )
    )

    candidates.extend(
        build_compute_candidates(
            compute_findings
        )
    )

    candidates.extend(
        build_mixed_candidates(
            mixed_findings
        )
    )

    candidates.extend(
        build_object_candidates(
            object_evidence,
            draw_findings
        )
    )

    candidates.extend(
        build_material_candidates(
            object_evidence
        )
    )

    return candidates


# =========================================================
# validation
# =========================================================

def build_validation(snapshot, warnings):
    """
    Inherit snapshot.validation without modifying
    the snapshot. Append this builder's own
    non-fatal warnings.
    """

    snapshot_validation = as_dict(
        snapshot.get("validation")
    )

    inherited = []

    for warning in as_list(
        snapshot_validation.get("warnings")
    ):
        if isinstance(warning, dict):
            inherited.append(
                dict(warning)
            )

    own = []

    for warning in warnings:
        entry = dict(warning)
        entry["source"] = "report"
        own.append(entry)

    all_warnings = inherited + own

    return {
        "warningCount":
            len(all_warnings),

        "warnings":
            all_warnings,
    }


# =========================================================
# analysisConstraints
# =========================================================

def build_analysis_constraints(timing_available):
    constraints = {
        "gpuTimingAvailable":
            timing_available,

        "rules": [
            "Structural workload is not GPU time.",
            (
                "Submitted index/triangle metrics "
                "are not rasterized or shaded geometry."
            ),
            (
                "Do not compare draw and compute metric "
                "families using one numeric score."
            ),
            (
                "Do not sum nested parent and child "
                "RenderDoc scopes."
            ),
            (
                "Nanite disabled/configured false does "
                "not mean unsupported."
            ),
            (
                "Material features such as Masked, "
                "TwoSided, or WPO are configuration "
                "facts, not proof of bottleneck."
            ),
        ],
    }

    if not timing_available:
        constraints["requiredLanguage"] = [
            "candidate",
            "structural evidence",
            "suspected",
            "requires timing validation",
        ]

        constraints["forbiddenLanguage"] = [
            "confirmed GPU bottleneck",
            "GPU cost is X ms",
            "this pass is the slowest",
        ]

    return constraints


# =========================================================
# report assembly
# =========================================================

def build_report(snapshot, snapshot_path):
    warnings = []

    status = build_status(
        snapshot
    )

    structural_findings = (
        build_structural_findings(
            snapshot,
            warnings
        )
    )

    object_evidence = build_object_evidence(
        snapshot,
        warnings
    )

    report = {
        "schemaVersion":
            REPORT_SCHEMA_VERSION,

        "source": {
            "snapshotFile":
                str(snapshot_path),

            "generatedAtUTC":
                datetime.now(UTC)
                .isoformat(timespec="seconds"),
        },

        "status":
            status,

        "sceneOverview":
            build_scene_overview(
                snapshot
            ),

        "selectedActors":
            build_selected_actors(
                snapshot
            ),

        "renderOverview":
            build_render_overview(
                snapshot,
                status
            ),

        "structuralFindings":
            structural_findings,

        "objectEvidence":
            object_evidence,

        "diagnosticCandidates":
            build_diagnostic_candidates(
                structural_findings,
                object_evidence
            ),

        "validation":
            build_validation(
                snapshot,
                warnings
            ),

        "semantics": {
            "severityHint":
                (
                    "severityHint ranks investigation "
                    "priority from structural evidence; "
                    "it is not measured GPU severity."
                ),
        },

        "analysisConstraints":
            build_analysis_constraints(
                status["gpuTimingAvailable"]
            ),
    }

    return report


def build_unavailable_report(snapshot_path, reason):
    """
    Snapshot input missing or unreadable.

    The report build must still succeed and must
    report REPORT_INPUT_MISSING.
    """

    return {
        "schemaVersion":
            REPORT_SCHEMA_VERSION,

        "source": {
            "snapshotFile":
                str(snapshot_path),

            "generatedAtUTC":
                datetime.now(UTC)
                .isoformat(timespec="seconds"),
        },

        "status": {
            "snapshotValid":
                False,

            "snapshotWarningCount":
                0,

            "renderdocAvailable":
                False,

            "internalPassesAvailable":
                False,

            "gpuTimingAvailable":
                False,
        },

        "sceneOverview":
            {},

        "selectedActors":
            [],

        "renderOverview":
            {},

        "structuralFindings": {
            "draw": [],
            "compute": [],
            "mixed": [],
        },

        "objectEvidence":
            [],

        "diagnosticCandidates":
            [],

        "validation": {
            "warningCount":
                1,

            "warnings": [{
                "source":
                    "report",

                "type":
                    "REPORT_INPUT_MISSING",

                "reason":
                    reason,
            }],
        },

        "semantics": {
            "severityHint":
                (
                    "severityHint ranks investigation "
                    "priority from structural evidence; "
                    "it is not measured GPU severity."
                ),
        },

        "analysisConstraints":
            build_analysis_constraints(
                False
            ),
    }


# =========================================================
# main
# =========================================================

def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--snapshot",
        required=True,
        help="performance_snapshot.json"
    )

    parser.add_argument(
        "--out",
        required=True,
        help="Output performance_report.json"
    )

    args = parser.parse_args()

    snapshot_path = Path(
        args.snapshot
    )

    try:
        snapshot = load_json(
            snapshot_path
        )

        if not isinstance(snapshot, dict):
            raise ValueError(
                "Snapshot is not a JSON object"
            )

        report = build_report(
            snapshot,
            snapshot_path
        )

    except Exception as exc:
        report = build_unavailable_report(
            snapshot_path,
            str(exc)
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
            report,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    status = report["status"]

    validation = report["validation"]

    draw_candidates = [
        c
        for c in report["diagnosticCandidates"]
        if c["category"] == "draw_structural_workload"
    ]

    compute_candidates = [
        c
        for c in report["diagnosticCandidates"]
        if c["category"] == "compute_structural_workload"
    ]

    mixed_candidates = [
        c
        for c in report["diagnosticCandidates"]
        if c["category"] == "mixed_workload"
    ]

    print(
        f"Performance report written to: "
        f"{output_path}"
    )

    print(
        f"Snapshot warnings: "
        f"{status['snapshotWarningCount']}"
    )

    print(
        f"RenderDoc available: "
        f"{status['renderdocAvailable']}"
    )

    print(
        f"Internal passes available: "
        f"{status['internalPassesAvailable']}"
    )

    print(
        f"GPU timing available: "
        f"{status['gpuTimingAvailable']}"
    )

    print(
        f"Draw candidates: "
        f"{len(draw_candidates)}"
    )

    print(
        f"Compute candidates: "
        f"{len(compute_candidates)}"
    )

    print(
        f"Mixed candidates: "
        f"{len(mixed_candidates)}"
    )

    print(
        f"Object evidence: "
        f"{len(report['objectEvidence'])}"
    )

    print(
        f"Diagnostic candidates: "
        f"{len(report['diagnosticCandidates'])}"
    )

    print(
        f"Validation warnings: "
        f"{validation['warningCount']}"
    )


if __name__ == "__main__":
    main()