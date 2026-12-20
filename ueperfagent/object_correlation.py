"""Stage22 — GPU cost <-> UE object correlation (CANDIDATE_OBJECT level).

Combines the read-only structural mapping (TAObjectAttributionToolset:
Component -> Actor -> Mesh -> Material) with the measured GPU pass costs to
produce CANDIDATE_OBJECT associations via a pass->material semantic hint.

Hard boundary (never crossed):
  - A material/pass semantic match is a CANDIDATE, NOT a VERIFIED draw->actor
    mapping. VERIFIED_OBJECT_MAPPING still requires draw-name tagging (renderer
    change, engine core, not implemented).
  - Instancing / shared mesh/material / Nanite / indirect draws are many-to-many;
    a single pass/material match does not imply a single-actor attribution.
"""
from __future__ import annotations

# Pass family -> material-name hints (lowercase substrings). A material whose
# path contains a hint is a CANDIDATE object for that pass (semantic only).
PASS_MATERIAL_HINTS = {
    "SingleLayerWater": ("ocean", "water", "水", "sea"),
    "VolumetricCloud": ("cloud", "volumetric", "fog"),
    "Substrate": ("substrate",),
    "Nanite": ("nanite",),
}


def correlate(pass_analysis, object_mapping):
    """Return CANDIDATE_OBJECT associations: {passFamily, actor, component,
    mesh, materials, classification}. Only semantic material matches."""
    families = (pass_analysis or {}).get("keyPassFamilies") or []
    entries = (object_mapping or {}).get("entries") or []
    candidates = []
    for fam in families:
        hints = PASS_MATERIAL_HINTS.get(fam.get("family"))
        if not hints:
            continue
        cost = fam.get("peakPerFrameInclMs")
        for e in entries:
            matched = [m for m in (e.get("materialPaths") or [])
                       if any(h in m.lower() for h in hints)]
            if matched:
                candidates.append({
                    "classification": "CANDIDATE_OBJECT",
                    "passFamily": fam.get("family"),
                    "measuredCostMs": cost,
                    "actor": e.get("actorName"),
                    "component": e.get("componentName"),
                    "mesh": e.get("meshPath"),
                    "materials": matched,
                    "note": "semantic material match; NOT a verified draw->actor mapping",
                })
    return candidates


def build_object_report(pass_analysis, object_mapping):
    """Build the object-attribution section of the diagnostic report."""
    return {
        "reportType": "taagent_object_attribution",
        "structuralMapping": {
            "primitiveComponentCount": (object_mapping or {}).get("primitiveComponentCount"),
            "worldPackageName": (object_mapping or {}).get("worldPackageName"),
        },
        "candidateObjects": correlate(pass_analysis, object_mapping),
        "verifiedObjectMapping": [],  # requires draw-name tagging (engine core)
        "note": (
            "candidateObjects are semantic material matches (CANDIDATE_OBJECT), "
            "NOT verified draw->actor mappings. VERIFIED_OBJECT_MAPPING is UNKNOWN "
            "without draw-name instrumentation."),
    }


if __name__ == "__main__":
    import argparse
    import json
    import sys
    p = argparse.ArgumentParser()
    p.add_argument("--pass-analysis", required=True)
    p.add_argument("--object-mapping", required=True)
    args = p.parse_args()
    with open(args.pass_analysis, encoding="utf-8") as f:
        pa = json.load(f)
    with open(args.object_mapping, encoding="utf-8") as f:
        om = json.load(f)
    print(json.dumps(build_object_report(pa, om), ensure_ascii=False, indent=2))
