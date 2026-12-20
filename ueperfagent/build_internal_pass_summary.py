import argparse
import json
from pathlib import Path
from datetime import datetime, UTC


SCHEMA_VERSION = 1

FILES = {
    "prepass": "prepass.json",
    "basepass": "basepass.json",
    "velocity": "velocity.json",
    "shadow": "shadow.json",
    "nanite": "nanite.json",
    "lumen": "lumen.json",
    "singleLayerWater": "single_layer_water.json",
    "translucency": "translucency.json",
    "postProcess": "postprocess.json",
    "decal": "decal.json",
}


def load_json(path):
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(path)

    text = path.read_text(
        encoding="utf-8-sig"
    ).strip()

    if not text:
        return []

    data = json.loads(text)

    if (
        isinstance(data, dict)
        and "returnValue" in data
    ):
        data = data["returnValue"]

    if not isinstance(data, list):
        raise ValueError(
            f"{path} must contain a JSON array."
        )

    return data


def normalize_marker(marker):
    return {
        "eventId": marker.get("eventId"),
        "name": marker.get("name", ""),
        "flags": marker.get("flags"),
        "drawIndex": marker.get("drawIndex", 0),
        "numIndices": marker.get("numIndices", 0),
        "numInstances": marker.get("numInstances", 0),
    }


# ---------------------------------------------------------
# Keyword search can produce false positives.
# Keep/reject rules make classification deterministic.
# ---------------------------------------------------------

def accept_marker(category, name):
    lower = name.lower()

    if category == "prepass":
        # Exclude SingleLayerWaterDepthPrepass etc.
        return name.startswith("PrePass ")

    if category == "basepass":
        # Standard BasePass only.
        # Nanite BasePass is classified under Nanite.
        # BeforeBasePass decals are classified under Decal.
        return (
            name == "BasePass"
            or name.startswith("BasePassParallel")
        )

    if category == "velocity":
        if "novelocity" in lower:
            return False

        return (
            "scenevelocity" in lower
            or name.startswith("Velocity")
            or "Resolve/Velocity" in name
        )

    if category == "shadow":
        return True

    if category == "nanite":
        # Keyword "Nanite" also matches "Non-Nanite".
        return "non-nanite" not in lower

    if category == "lumen":
        return True

    if category == "singleLayerWater":
        return (
            "SingleLayerWater" in name
            or name.startswith("SLW::")
        )

    if category == "translucency":
        return True

    if category == "postProcess":
        # Exclude VSM's PostProcessPages.
        return (
            name == "PostProcessing"
            or "ToonPostProcess" in name
            or name.startswith(
                "Downsample(PostProcessing"
            )
        )

    if category == "decal":
        return True

    return True


def classify_subphase(category, name):
    lower = name.lower()

    if category == "shadow":
        if "processinvalidations" in lower:
            return "vsmInvalidation"

        if name == "ShadowDepths":
            return "shadowDepths"

        if "rendervirtualshadowmaps(nanite)" in lower:
            return "vsmNanite"

        if "rendervirtualshadowmaps(non-nanite)" in lower:
            return "vsmNonNanite"

        if "virtualshadowmapprojection" in lower:
            return "vsmProjection"

        if "distancefieldshadow" in lower:
            return "distanceFieldShadow"

        if "shadowprojectiononopaque" in lower:
            return "shadowProjection"

        if "shadow.virtual" in lower:
            return "vsmInfrastructure"

        return "other"

    if category == "nanite":
        if (
            "streaming" in lower
            or "readback" in lower
        ):
            return "streaming"

        if "visbuffer" in lower:
            return "visibilityBuffer"

        if "basepass" in lower:
            return "basePass"

        if "shadow" in lower:
            return "shadow"

        if "drawgeometry" in lower:
            return "drawGeometry"

        return "other"

    if category == "lumen":
        if "sceneupdate" in lower:
            return "sceneUpdate"

        if "screenprobegather" in lower:
            return "screenProbeGather"

        if "scenelighting" in lower:
            return "sceneLighting"

        if "reflections" in lower:
            return "reflections"

        if "feedback" in lower:
            return "feedback"

        return "other"

    if category == "singleLayerWater":
        if "depthprepass" in lower:
            return "depthPrepass"

        return "mainPass"

    if category == "translucency":
        if "lightingvolume" in lower:
            return "lightingVolume"

        if (
            name == "Translucency"
            or name.startswith(
                "RenderTranslucency"
            )
            or name.startswith(
                "Translucency("
            )
        ):
            return "mainTranslucency"

        return "other"

    if category == "postProcess":
        if "toonpostprocess" in lower:
            return "customToon"

        if "downsample" in lower:
            return "downsample"

        return "main"

    if category == "decal":
        if "beforebasepass" in lower:
            return "beforeBasePass"

        return "other"

    return category


# ---------------------------------------------------------
# Anchors are useful marker roots for the NEXT stage.
# They are not assumed to be exact event ranges.
# ---------------------------------------------------------

def is_anchor(category, name):
    if category == "prepass":
        return name.startswith("PrePass ")

    if category == "basepass":
        return name == "BasePass"

    if category == "velocity":
        return name == "VelocityParallel"

    if category == "shadow":
        return (
            name == "ShadowDepths"
            or name == "RenderVirtualShadowMaps(Nanite)"
            or name == "RenderVirtualShadowMaps(Non-Nanite)"
            or name == "ShadowProjectionOnOpaque"
        )

    if category == "nanite":
        return (
            name == "Nanite::VisBuffer"
            or name == "NaniteBasePass"
            or name == "Nanite::BasePass"
            or name == "RenderVirtualShadowMaps(Nanite)"
        )

    if category == "lumen":
        return (
            name == "LumenScreenProbeGather"
            or name == "LumenSceneLighting"
            or name == "LumenReflections"
            or name.startswith("LumenSceneUpdate:")
        )

    if category == "singleLayerWater":
        return (
            name == "SingleLayerWaterDepthPrepass"
            or name == "SingleLayerWater"
        )

    if category == "translucency":
        return name == "Translucency"

    if category == "postProcess":
        return name == "PostProcessing"

    if category == "decal":
        return name == "DeferredDecals BeforeBasePass"

    return False


def build_category(category, markers):
    accepted = []
    rejected = []

    for raw in markers:
        marker = normalize_marker(raw)

        if accept_marker(
            category,
            marker["name"]
        ):
            marker["subphase"] = (
                classify_subphase(
                    category,
                    marker["name"]
                )
            )

            accepted.append(marker)

        else:
            rejected.append({
                **marker,
                "reason": "keywordCollision"
            })

    accepted.sort(
        key=lambda x: (
            x["eventId"]
            if x["eventId"] is not None
            else -1
        )
    )

    event_ids = [
        x["eventId"]
        for x in accepted
        if isinstance(
            x["eventId"],
            int
        )
    ]

    anchors = [
        {
            "eventId": x["eventId"],
            "name": x["name"],
            "subphase": x["subphase"],
        }
        for x in accepted
        if is_anchor(
            category,
            x["name"]
        )
    ]

    subphases = {}

    for marker in accepted:
        subphase = marker["subphase"]

        subphases.setdefault(
            subphase,
            {
                "markerCount": 0,
                "eventIds": [],
            }
        )

        subphases[subphase][
            "markerCount"
        ] += 1

        if marker["eventId"] is not None:
            subphases[subphase][
                "eventIds"
            ].append(
                marker["eventId"]
            )

    return {
        "rawSearchCount":
            len(markers),

        "acceptedMarkerCount":
            len(accepted),

        "rejectedMarkerCount":
            len(rejected),

        # Important:
        # This is only the span of matching marker IDs.
        # It is NOT an exact render-pass boundary.
        "markerEventSpan": {
            "firstEventId":
                min(event_ids)
                if event_ids
                else None,

            "lastEventId":
                max(event_ids)
                if event_ids
                else None,

            "isExactPassRange":
                False,
        },

        "anchors":
            anchors,

        "subphases":
            subphases,

        "markers":
            accepted,

        "rejectedMarkers":
            rejected,

        "workloadMetrics": {
            "available": False,
            "reason":
                (
                    "Search results contain marker "
                    "events only. Draw/dispatch/"
                    "triangle workload inside marker "
                    "ranges has not yet been collected."
                ),
        },
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input-dir",
        required=True
    )

    parser.add_argument(
        "--out",
        required=True
    )

    args = parser.parse_args()

    input_dir = Path(
        args.input_dir
    )

    output = {
        "schemaVersion":
            SCHEMA_VERSION,

        "generatedAtUTC":
            datetime.now(UTC)
            .isoformat(
                timespec="seconds"
            ),

        "internalPasses": {},

        "semantics": {
            "markerEventSpan":
                (
                    "Min/max event IDs among accepted "
                    "marker search results. This is "
                    "NOT an exact pass boundary."
                ),

            "anchors":
                (
                    "Important marker events selected "
                    "for bounded follow-up inspection."
                ),

            "workloadMetrics":
                (
                    "Draw, dispatch and geometry "
                    "metrics are intentionally absent "
                    "until scoped child actions are "
                    "collected."
                ),
        },
    }

    for category, filename in FILES.items():

        path = (
            input_dir
            / filename
        )

        markers = load_json(path)

        output[
            "internalPasses"
        ][category] = build_category(
            category,
            markers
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
            output,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    print(
        "Internal pass marker summary written to:",
        output_path
    )

    for category, data in (
        output["internalPasses"].items()
    ):
        print(
            f"{category:18s} "
            f"raw={data['rawSearchCount']:3d} "
            f"accepted={data['acceptedMarkerCount']:3d} "
            f"rejected={data['rejectedMarkerCount']:3d} "
            f"anchors={len(data['anchors']):2d}"
        )


if __name__ == "__main__":
    main()