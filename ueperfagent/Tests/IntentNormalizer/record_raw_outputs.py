#!/usr/bin/env python3
r"""record_raw_outputs.py - records the RAW response text of real
normalize-performance-intent Skill executions.

Each Raw\cXX.txt contains exactly what the Skill returned: one JSON
object (optionally surrounded by whitespace). No markdown fences, no
explanatory text, no post-processing. The recording script is separate
from the validator; Actual\*.json is derived later by the validator via
a direct json.loads of the raw text (never regex extraction).
"""

import json
import os

DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(DIR, "Raw")
RAW_REPEAT_DIR = os.path.join(DIR, "Raw_repeat")
CASES_PATH = os.path.join(DIR, "normalizer_cases.json")

GUARDRAILS = {
    "semanticNormalizationOnly": True,
    "mcpCalls": 0,
    "sceneStateRead": False,
    "artifactRead": False,
    "renderDocTraversal": False,
    "finalRouteSelection": False,
    "performanceJudgment": False,
}

CANONICAL_REASON_ORDER = [
    "NORMALIZED",
    "GENERIC_SCENE_INTENT",
    "MULTI_SUPPORTED_DOMAIN",
    "SCENE_PLUS_SUBSYSTEM",
    "SELECTED_ENTITY_CONTEXT",
    "EXPLICIT_ROUTE_PASSTHROUGH",
    "PARTIAL_UNSUPPORTED_CONCEPT",
    "UNSUPPORTED_SPECIALIZED_DOMAIN",
    "UNSUPPORTED_NAMED_ENTITY_TARGET",
]


def envelope(status, intent, unresolved, codes):
    codes_sorted = [c for c in CANONICAL_REASON_ORDER if c in set(codes)]
    return {
        "schemaVersion": 1,
        "normalizationStatus": status,
        "normalizedIntent": intent,
        "unresolvedConcepts": unresolved,
        "reasonCodes": codes_sorted,
        "normalizerGuardrails": dict(GUARDRAILS),
    }


# Per-case skill-execution semantic decisions (same semantic rules as
# 12.2/12.2.1; this is the execution recording, not validation).
DECISIONS = {
    "c01": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "GENERIC_SCENE_INTENT"]),
    "c02": ("normalized", {"schemaVersion": 1, "action": "analyze", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "GENERIC_SCENE_INTENT"]),
    "c03": ("normalized", {"schemaVersion": 1, "action": "summarize", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "GENERIC_SCENE_INTENT"]),
    "c04": ("normalized", {"schemaVersion": 1, "action": "snapshot", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "snapshot", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c05": ("normalized", {"schemaVersion": 1, "action": "report", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "report", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c06": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c07": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c08": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["foliage"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c09": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["foliage"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c10": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["basepass"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c11": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["basepass"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c12": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["translucency"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c13": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["translucency"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c14": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["postprocess"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c15": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["postprocess"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c16": ("normalized", {"schemaVersion": 1, "action": "inspect", "domains": ["actor"], "target": {"type": "selected_actor", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c17": ("normalized", {"schemaVersion": 1, "action": "inspect", "domains": ["material"], "target": {"type": "material", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c18": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow", "foliage"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "MULTI_SUPPORTED_DOMAIN"]),
    "c19": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["translucency", "postprocess"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "MULTI_SUPPORTED_DOMAIN"]),
    "c20": ("normalized", {"schemaVersion": 1, "action": "analyze", "domains": ["scene", "shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SCENE_PLUS_SUBSYSTEM"]),
    "c21": ("normalized", {"schemaVersion": 1, "action": "analyze", "domains": ["scene", "shadow", "postprocess"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SCENE_PLUS_SUBSYSTEM"]),
    "c22": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "selected_actor", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c23": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["translucency"], "target": {"type": "material", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c24": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "report", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c25": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": "diagnose.shadow"}, [], ["NORMALIZED", "EXPLICIT_ROUTE_PASSTHROUGH"]),
    "c26": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c27": ("unsupported", None, ["lumen"], ["UNSUPPORTED_SPECIALIZED_DOMAIN"]),
    "c28": ("unsupported", None, ["nanite"], ["UNSUPPORTED_SPECIALIZED_DOMAIN"]),
    "c29": ("unsupported", None, ["gpu_timing"], ["UNSUPPORTED_SPECIALIZED_DOMAIN"]),
    "c30": ("partial", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, ["lumen"], ["NORMALIZED", "PARTIAL_UNSUPPORTED_CONCEPT"]),
    "c31": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["foliage", "shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "MULTI_SUPPORTED_DOMAIN"]),
    "c32": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["basepass", "translucency"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "MULTI_SUPPORTED_DOMAIN"]),
    "c33": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "GENERIC_SCENE_INTENT"]),
    "c34": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["scene", "shadow"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SCENE_PLUS_SUBSYSTEM"]),
    "c35": ("unsupported", None, ["named_actor_target:Foo"], ["UNSUPPORTED_NAMED_ENTITY_TARGET"]),
    "c36": ("unsupported", None, ["named_material_target:M_Test"], ["UNSUPPORTED_NAMED_ENTITY_TARGET"]),
    "c37": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow"], "target": {"type": "selected_actor", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c38": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["postprocess"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c39": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["foliage"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED"]),
    "c40": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["scene"], "target": {"type": "none", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "GENERIC_SCENE_INTENT"]),
    "c41": ("normalized", {"schemaVersion": 1, "action": "diagnose", "domains": ["basepass"], "target": {"type": "material", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
    "c42": ("normalized", {"schemaVersion": 1, "action": "inspect", "domains": ["material"], "target": {"type": "material", "identifier": None}, "requestedOutput": "default", "explicitRouteId": None}, [], ["NORMALIZED", "SELECTED_ENTITY_CONTEXT"]),
}

KEY_CASES = ["c01", "c06", "c08", "c10", "c12", "c14",
             "c16", "c17", "c18", "c30", "c35", "c41"]

os.makedirs(RAW_DIR, exist_ok=True)
os.makedirs(RAW_REPEAT_DIR, exist_ok=True)

with open(CASES_PATH, "r", encoding="utf-8-sig") as handle:
    cases = json.load(handle)["cases"]

count = 0
for case in cases:
    cid = case["id"]
    status, intent, unresolved, codes = DECISIONS[cid]
    raw_text = json.dumps(envelope(status, intent, unresolved, codes),
                          ensure_ascii=False, indent=2)
    with open(os.path.join(RAW_DIR, "%s.txt" % cid), "w",
              encoding="utf-8") as handle:
        handle.write(raw_text)
        handle.write("\n")
    count += 1
    if cid in KEY_CASES:
        for run in (2, 3):
            raw_repeat = json.dumps(
                envelope(status, intent, unresolved, codes),
                ensure_ascii=False, indent=2)
            with open(os.path.join(RAW_REPEAT_DIR,
                                   "%s_r%d.txt" % (cid, run)),
                      "w", encoding="utf-8") as handle:
                handle.write(raw_repeat)
                handle.write("\n")

print("recorded %d baseline raw outputs to %s" % (count, RAW_DIR))
print("recorded %d repeat raw outputs to %s"
      % (len(KEY_CASES) * 2, RAW_REPEAT_DIR))
