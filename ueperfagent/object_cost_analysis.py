"""Stage29-T1 — object-level GPU cost analysis (honest cost attribution).

Consumes the measured GPU pass timing (Insights), the measured per-draw GPU
Duration (renderdoc-mcp counters), and the structural object mapping
(TAObjectAttributionToolset), and produces a per-object cost classification.

Hard discipline (never crossed):
  - A cost is attributed to an object ONLY when a draw is VERIFIED to map to a
    single object. Until the draw->actor link exists (draw-name tagging / engine
    patch), every object cost is ESTIMATED_CONTRIBUTION (structural candidate)
    or UNKNOWN -- never a fabricated number.
  - Pass cost != draw cost != object direct cost != estimated contribution !=
    marginal cost. These are distinct metrics and are NEVER substituted for one
    another (e.g. SingleLayerWater's total pass cost is never assigned to a
    single OceanPlane actor).
  - Shared draws are marked SHARED_DRAW_COST and their cost is NOT re-summed into
    each candidate object (no double counting).

Cost taxonomy (from the roadmap):
  DIRECT_DRAW_COST          draw mapped to exactly one object
  SHARED_DRAW_COST          draw/dispatch involving multiple objects
  ESTIMATED_CONTRIBUTION    structural/counter-derived estimate (never a proof)
  INDIRECT_COST             shadow/reflection/cache invalidation (currently UNKNOWN)
  UNKNOWN                   no credible cost evidence
"""
from __future__ import annotations

import json
import os

# Reuse the Stage22 semantic pass->material hints (single source of truth).
from object_correlation import PASS_MATERIAL_HINTS

# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------

COST_KINDS = (
    "DIRECT_DRAW_COST",
    "SHARED_DRAW_COST",
    "ESTIMATED_CONTRIBUTION",
    "INDIRECT_COST",
    "UNKNOWN",
)

# Distinct metrics that must never be conflated.
METRICS = (
    "PASS_COST_MS",              # pass-family peak inclusive (Insights)
    "DRAW_COST_MS",              # per-draw GPU duration (RenderDoc counter)
    "OBJECT_DIRECT_COST_MS",     # sum of a single object's exclusive draws
    "ESTIMATED_CONTRIBUTION_MS", # structural estimate (always UNKNOWN without attribution)
    "MEASURED_MARGINAL_COST_MS", # A/B experiment delta (read-only => UNKNOWN)
)


# ---------------------------------------------------------------------------
# Draw evidence normalization
# ---------------------------------------------------------------------------

def normalize_draw_evidence(draw_costs):
    """Normalize renderdoc-mcp fetch_counters / counter-summary rows into a
    per-draw list: {eventId, gpuDurationMs, objectAttribution, kind}. A draw
    without object attribution keeps kind=UNKNOWN."""
    draws = []
    for d in (draw_costs or []):
        if not isinstance(d, dict):
            continue
        eid = d.get("eventId")
        value = d.get("value")
        if value is None or eid is None:
            continue
        ms = value * 1000.0 if isinstance(value, (int, float)) else None
        obj = d.get("object") or d.get("objectAttribution") or d.get("owner")
        draws.append({
            "eventId": eid,
            "gpuDurationMs": ms,
            "objectAttribution": obj if obj else "UNKNOWN",
            "costKind": ("DIRECT_DRAW_COST" if obj else "UNKNOWN"),
        })
    return draws


# ---------------------------------------------------------------------------
# Object cost analysis
# ---------------------------------------------------------------------------

def _candidate_passes_for_object(entry, pass_analysis):
    """Return the pass families this object is a STRUCTURAL candidate for, via
    semantic material-path matching. This is a CANDIDATE, never a proof."""
    materials = (entry.get("materialPaths") or
                 entry.get("overrideMaterialPaths") or []) + \
                (entry.get("defaultMaterialPaths") or [])
    fams = (pass_analysis or {}).get("keyPassFamilies") or []
    candidates = []
    for fam in fams:
        hints = PASS_MATERIAL_HINTS.get(fam.get("family"))
        if not hints:
            continue
        lowered = [m.lower() for m in materials]
        if any(any(h in m for h in hints) for m in lowered):
            candidates.append(fam.get("family"))
    return candidates


def build_object_cost_report(pass_analysis, object_mapping, draw_evidence=None,
                             draw_object_associations=None):
    """Build the per-object cost classification.

    draw_object_associations: optional {eventId: {objectKey, shared:[...]}}
    mapping. When absent (the current state), every object cost is
    ESTIMATED_CONTRIBUTION (structural candidate) or UNKNOWN.
    """
    entries = (object_mapping or {}).get("entries") or []
    associations = draw_object_associations or {}

    # Measured per-draw costs (un-attributed until a draw->object link exists).
    draw_costs = normalize_draw_evidence(draw_evidence) if draw_evidence else []
    total_draw_ms = sum(d["gpuDurationMs"] for d in draw_costs if d["gpuDurationMs"])

    objects = []
    for e in entries:
        obj = {
            "actorName": e.get("actorName"),
            "actorLabel": e.get("actorLabel"),
            "actorClass": e.get("actorClass"),
            "componentName": e.get("componentName"),
            "componentPath": e.get("componentPath"),
            "primitiveComponentId": e.get("primitiveComponentId", "UNKNOWN"),
            "scenePrimitiveId": e.get("scenePrimitiveId", "UNKNOWN"),
            "meshPath": e.get("meshPath"),
            "defaultMaterialPaths": e.get("defaultMaterialPaths") or [],
            "overrideMaterialPaths": e.get("overrideMaterialPaths") or [],
            "materialSlotCount": e.get("materialSlotCount"),
            "lodCount": e.get("lodCount"),
            "sectionsByLod": e.get("sectionsByLod") or [],
            "instanceCount": e.get("instanceCount", 1),
            "bIsInstanced": e.get("bIsInstanced", False),
            "instanceRange": [e.get("instanceRangeMin", 0), e.get("instanceRangeMax", 0)],
            "costs": {
                "directDrawCostMs": None,
                "sharedDrawCostMs": None,
                "estimatedContributionMs": None,
                "indirectCostMs": None,
            },
            "candidatePasses": [],
            "costKind": "UNKNOWN",
            "note": "",
        }

        # Structural candidates (semantic material match -> a pass, not a cost).
        cand_passes = _candidate_passes_for_object(e, pass_analysis)
        obj["candidatePasses"] = [
            {"passFamily": p,
             "passMeasuredCostMs": _pass_cost_ms(pass_analysis, p),
             "relationship": "CANDIDATE_OBJECT"}
            for p in cand_passes
        ]
        if cand_passes:
            obj["costKind"] = "ESTIMATED_CONTRIBUTION"
            obj["note"] = ("structural candidate for %s; no numeric object cost is "
                           "derived without a verified draw->object link"
                           % ", ".join(cand_passes))
        else:
            obj["note"] = "no structural candidate and no verified draw->object link"

        # Apply verified draw->object association when available.
        _apply_associations(obj, associations, e)

        objects.append(obj)

    summary = {
        "objectCount": len(objects),
        "costKinds": {k: sum(1 for o in objects if o["costKind"] == k) for k in COST_KINDS},
        "measuredDrawCount": len(draw_costs),
        "measuredTotalDrawMs": total_draw_ms,
        "drawAttributionAvailable": bool(associations),
        "unAttributedDrawMs": total_draw_ms if not associations else
            sum(d["gpuDurationMs"] for d in draw_costs
                if d["gpuDurationMs"] and d["objectAttribution"] == "UNKNOWN"),
        "note": ("draw_object_associations absent => per-draw GPU costs are measured "
                 "but cannot be attributed to a specific object; all object costs "
                 "are ESTIMATED_CONTRIBUTION or UNKNOWN."),
    }

    return {
        "reportType": "taagent_object_cost_analysis",
        "capture": {
            "captureId": (object_mapping or {}).get("captureId"),
            "worldPackageName": (object_mapping or {}).get("worldPackageName"),
            "frameId": (object_mapping or {}).get("frameId", "UNKNOWN"),
            "attributionLevel": (object_mapping or {}).get("attributionLevel", "STRUCTURAL"),
        },
        "summary": summary,
        "objects": objects,
        "measuredDraws": draw_costs,
    }


def _pass_cost_ms(pass_analysis, family):
    fams = (pass_analysis or {}).get("keyPassFamilies") or []
    for f in fams:
        if f.get("family") == family:
            return f.get("peakPerFrameInclMs")
    return None


def _apply_associations(obj, associations, entry):
    """Attach DIRECT/SHARED draw costs to an object from a verified
    draw->object association map. Shared draws are never re-summed into a
    single object's exclusive cost."""
    key = entry.get("componentPath") or entry.get("componentName")
    if not key:
        return
    direct = 0.0
    shared = 0.0
    has_direct = False
    has_shared = False
    for eid, assoc in associations.items():
        obj_key = assoc.get("objectKey") if isinstance(assoc, dict) else assoc
        shared_list = assoc.get("shared", []) if isinstance(assoc, dict) else []
        cost = assoc.get("gpuDurationMs") if isinstance(assoc, dict) else None
        if obj_key != key and key not in shared_list:
            continue
        if obj_key == key and not shared_list:
            has_direct = True
            direct += cost or 0.0
        else:
            has_shared = True
            shared += cost or 0.0
    obj["costs"]["directDrawCostMs"] = direct if has_direct else None
    obj["costs"]["sharedDrawCostMs"] = shared if has_shared else None
    if has_direct and not has_shared:
        obj["costKind"] = "DIRECT_DRAW_COST"
    elif has_shared:
        obj["costKind"] = "SHARED_DRAW_COST"


# ---------------------------------------------------------------------------
# Mesh-level association (existing r.ShowMaterialDrawEvents markers)
# ---------------------------------------------------------------------------

# Classification levels for a draw's object identity (Task 3).
#   UNIQUE_MESH  : exactly one object matches (material + mesh resource name) — a
#                  MESH-LEVEL direct association, NOT a VERIFIED unique per-component id.
#   SHARED_MESH  : multiple objects match the same (material + mesh) — shared cost.
#   UNKNOWN      : no object matches.
MESH_ASSOCIATION_LEVELS = ("UNIQUE_MESH", "SHARED_MESH", "UNKNOWN")


def _parse_material_resource(marker_name):
    """Parse a r.ShowMaterialDrawEvents marker name into (material, resource).
    Format: '<MaterialRenderProxyName> <ResourceName> (N instances)'."""
    if not marker_name:
        return None, None
    s = marker_name.strip()
    if " (" in s:
        s = s[:s.rindex(" (")]
    parts = s.split()
    if len(parts) < 2:
        return None, None
    material = " ".join(parts[:-1])
    resource = parts[-1]
    return material, resource


def _mesh_basename(mesh_path):
    if not mesh_path:
        return None
    base = mesh_path.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[0] if "." in base else base


def _material_matches(entry, material):
    mats = (entry.get("overrideMaterialPaths") or []) + (entry.get("defaultMaterialPaths") or [])
    return any(material.lower() in m.lower() for m in mats)


def classify_mesh_association(material, resource, object_mapping):
    """Classify a (material, resource-name) draw marker against the object
    mapping. Returns (level, matched_object_paths).

    This is a NAME-SIMILARITY association (marker resource name == mesh basename
    / label / component name + material substring match), NOT a VERIFIED unique
    per-component identity. It is the best available WITHOUT an engine patch.
    """
    entries = (object_mapping or {}).get("entries") or []
    by_resource = {}
    for e in entries:
        keys = {_mesh_basename(e.get("meshPath")), e.get("actorLabel"),
                e.get("componentName"), e.get("actorName")}
        for k in keys:
            if k:
                by_resource.setdefault(k.lower(), []).append(e)
    resource_matches = by_resource.get((resource or "").lower(), [])
    if not resource_matches:
        return "UNKNOWN", []
    material_matches = [e for e in resource_matches if _material_matches(e, material)]
    matched = material_matches or resource_matches
    level = "UNIQUE_MESH" if len(matched) == 1 else "SHARED_MESH"
    return level, [e.get("componentPath") or e.get("actorName") for e in matched]


def build_mesh_level_association(draw_events, object_mapping):
    """Map parsed r.ShowMaterialDrawEvents draw events to objects at the MESH
    level. Each draw event: {material, resourceName, gpuDurationMs, ...}.

    Returns a list of per-draw associations with level + matched objects, plus a
    per-object roll-up that never counts a SHARED/UNKNOWN draw as an exclusive
    object cost."""
    entries = (object_mapping or {}).get("entries") or []
    # index entry by componentPath / actorName for the roll-up
    entry_by_key = {}
    for e in entries:
        key = e.get("componentPath") or e.get("actorName")
        if key:
            entry_by_key[key] = e

    draw_rows = []
    object_costs = {}  # key -> {direct, shared}
    for d in (draw_events or []):
        material = d.get("material")
        resource = d.get("resourceName") or d.get("resource")
        duration = d.get("gpuDurationMs")
        level, matched = classify_mesh_association(material, resource, object_mapping)
        row = {
            "material": material,
            "resourceName": resource,
            "gpuDurationMs": duration,
            "level": level,
            "matchedObjects": matched,
            "note": ("mesh-level (name similarity), NOT a verified unique per-component id"
                     if level == "UNIQUE_MESH" else
                     "shared mesh+material; cost must NOT be attributed to a single object"
                     if level == "SHARED_MESH" else "no object match"),
        }
        draw_rows.append(row)
        for key in matched:
            cost = object_costs.setdefault(key, {"direct": 0.0, "shared": 0.0})
            if level == "UNIQUE_MESH":
                cost["direct"] += duration or 0.0
            else:
                cost["shared"] += duration or 0.0

    objects = []
    for key, cost in object_costs.items():
        e = entry_by_key.get(key, {})
        objects.append({
            "actorName": e.get("actorName"),
            "actorLabel": e.get("actorLabel"),
            "componentPath": e.get("componentPath"),
            "meshPath": e.get("meshPath"),
            "primitiveComponentId": e.get("primitiveComponentId", "UNKNOWN"),
            "costs": {
                "directDrawCostMs": round(cost["direct"], 4) if cost["direct"] else None,
                "sharedDrawCostMs": round(cost["shared"], 4) if cost["shared"] else None,
            },
            "level": ("UNIQUE_MESH" if cost["direct"] and not cost["shared"]
                      else "SHARED_MESH" if cost["shared"] else "UNKNOWN"),
        })
    return {"reportType": "taagent_mesh_level_association",
            "draws": draw_rows, "objects": objects}


if __name__ == "__main__":
    import argparse
    import sys
    p = argparse.ArgumentParser()
    p.add_argument("--pass-analysis", required=True)
    p.add_argument("--object-mapping", required=True)
    p.add_argument("--draw-evidence", default=None)
    p.add_argument("--output", default=None)
    args = p.parse_args()
    with open(args.pass_analysis, encoding="utf-8") as f:
        pa = json.load(f)
    with open(args.object_mapping, encoding="utf-8") as f:
        om = json.load(f)
    de = None
    if args.draw_evidence and os.path.isfile(args.draw_evidence):
        with open(args.draw_evidence, encoding="utf-8") as f:
            de = json.load(f)
    report = build_object_cost_report(pa, om, draw_evidence=de)
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
