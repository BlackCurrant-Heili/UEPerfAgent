#!/usr/bin/env python3
r"""validate_normalizer_outputs.py - 12.2.1/12.2.2 envelope + raw
contract validator.

Evidence chain:

    Raw\cXX.txt          (real Skill raw response text, untouched)
      -> direct json.loads (NO regex / fence removal / extraction)
      -> Actual\cXX.json  (canonical serialization, derived artifact)
      -> golden deterministic validation

Phase 1 validates the raw JSON-only contract (present, single JSON
object, no markdown fences, no explanatory text). Phase 2 regenerates
Actual\ from the raw text via json.loads. Phase 3 runs the golden
validation on the derived Actual. Phase 4 checks repeat-run raw parse
and semantic stability. Contains NO semantic decisions and NEVER calls
router.decide().
"""

import importlib.util
import json
import os
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
CASES_PATH = os.path.join(DIR, "normalizer_cases.json")
RAW_DIR = os.path.join(DIR, "Raw")
RAW_REPEAT_DIR = os.path.join(DIR, "Raw_repeat")
ACTUAL_DIR = os.path.join(DIR, "Actual")

TOOLS = os.path.dirname(os.path.dirname(DIR))
spec = importlib.util.spec_from_file_location(
    "intent_router", os.path.join(TOOLS, "intent_router.py"))
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)

with open(CASES_PATH, "r", encoding="utf-8-sig") as handle:
    cases = json.load(handle)["cases"]

ENVELOPE_KEYS = ["schemaVersion", "normalizationStatus",
                 "normalizedIntent", "unresolvedConcepts",
                 "reasonCodes", "normalizerGuardrails"]
INTENT_KEYS = ["schemaVersion", "action", "domains", "target",
               "requestedOutput", "explicitRouteId"]
TARGET_KEYS = ["type", "identifier"]
GUARDRAILS_EXACT = {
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
FORBIDDEN_ROUTE_KEYS = ["routeId", "primaryRoute", "routes",
                        "supportingRoutes", "targetName", "routeType",
                        "stage", "artifactFirst", "defaultMcpPolicy"]
FORBIDDEN_JUDGMENT_KEYS = ["bottleneck", "severity", "priority",
                           "priorityHint", "confidence", "gpuCost",
                           "gpuTime", "recommendation", "risk",
                           "optimizationGain"]

stats = {"golden_semantic": [0, 0], "envelope_schema": [0, 0],
         "reasoncodes": [0, 0], "guardrails": [0, 0],
         "forbidden": [0, 0], "router_compat": [0, 0]}
failures = []


def walk_keys(value, out):
    if isinstance(value, dict):
        for key, child in value.items():
            out.append(key)
            walk_keys(child, out)
    elif isinstance(value, list):
        for child in value:
            walk_keys(child, out)


# ---------------------------------------------------------------------------
# Phase 1: Raw JSON-only contract (42 baselines)
# ---------------------------------------------------------------------------

raw_stats = {"present": [0, 0], "parse": [0, 0], "root_object": [0, 0],
             "no_fence": [0, 0]}
raw_failures = []
parsed_raw = {}

for case in cases:
    cid = case["id"]
    raw_path = os.path.join(RAW_DIR, "%s.txt" % cid)
    if not os.path.isfile(raw_path):
        raw_failures.append("%s: raw output missing" % cid)
        raw_stats["present"][1] += 1
        continue
    raw_stats["present"][0] += 1
    raw_stats["present"][1] += 1

    with open(raw_path, "r", encoding="utf-8-sig") as handle:
        raw_text = handle.read()

    # No markdown fences of any kind.
    if "```" in raw_text:
        raw_failures.append("%s: markdown fence present in raw" % cid)
        raw_stats["no_fence"][1] += 1
    else:
        raw_stats["no_fence"][0] += 1
        raw_stats["no_fence"][1] += 1

    # Trimmed must start with { and end with }.
    trimmed = raw_text.strip()
    if not (trimmed.startswith("{") and trimmed.endswith("}")):
        raw_failures.append("%s: raw is not a single JSON object"
                            % cid)
        continue

    # Direct json.loads — no regex extraction, no cleanup.
    try:
        parsed = json.loads(trimmed)
    except ValueError as exc:
        raw_failures.append("%s: raw direct json.loads failed: %s"
                            % (cid, exc))
        raw_stats["parse"][1] += 1
        continue
    raw_stats["parse"][0] += 1
    raw_stats["parse"][1] += 1

    if not isinstance(parsed, dict):
        raw_failures.append("%s: raw root is not an object" % cid)
        raw_stats["root_object"][1] += 1
        continue
    raw_stats["root_object"][0] += 1
    raw_stats["root_object"][1] += 1

    parsed_raw[cid] = parsed

    # Derive the canonical Actual artifact directly from the raw text.
    os.makedirs(ACTUAL_DIR, exist_ok=True)
    with open(os.path.join(ACTUAL_DIR, "%s.json" % cid), "w",
              encoding="utf-8") as handle:
        json.dump(parsed, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

print("=== Phase 1: raw JSON-only contract ===")
print("Raw files present: %d/%d" % tuple(raw_stats["present"]))
print("Direct json.loads: %d/%d" % tuple(raw_stats["parse"]))
print("Root object: %d/%d" % tuple(raw_stats["root_object"]))
print("No markdown fences: %d/%d" % tuple(raw_stats["no_fence"]))
for failure in raw_failures:
    print("  RAW FAIL:", failure)


def load_actual(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


router_compat_total = 0
for case in cases:
    cid = case["id"]
    actual_path = os.path.join(ACTUAL_DIR, "%s.json" % cid)
    if cid not in parsed_raw:
        failures.append("%s: no parsed raw to derive actual" % cid)
        continue
    actual = parsed_raw[cid]

    ok = True

    # Root exact keys.
    if list(actual.keys()) != ENVELOPE_KEYS:
        ok = False
        failures.append("%s: root keys %s" % (cid, list(actual.keys())))
    else:
        stats["envelope_schema"][0] += 1
    stats["envelope_schema"][1] += 1

    # Root schemaVersion.
    if actual.get("schemaVersion") != 1:
        ok = False
        failures.append("%s: root schemaVersion %r" % (cid,
                                                       actual.get("schemaVersion")))

    # Status.
    status = actual.get("normalizationStatus")
    if status != case["expectedStatus"]:
        ok = False
        failures.append("%s: status %r != %r"
                        % (cid, status, case["expectedStatus"]))

    intent = actual.get("normalizedIntent")

    if status in ("normalized", "partial"):
        # Intent must exist with exact keys incl. inner schemaVersion.
        if not isinstance(intent, dict):
            ok = False
            failures.append("%s: normalizedIntent missing for status %s"
                            % (cid, status))
        else:
            if list(intent.keys()) != INTENT_KEYS:
                ok = False
                failures.append("%s: intent keys %s"
                                % (cid, list(intent.keys())))
            if intent.get("schemaVersion") != 1:
                ok = False
                failures.append("%s: intent schemaVersion %r"
                                % (cid, intent.get("schemaVersion")))
            if sorted(intent.get("target", {}).keys()) != ["identifier",
                                                           "type"]:
                ok = False
                failures.append("%s: target keys %s"
                                % (cid, sorted(intent.get("target", {}))))
        # Router schema compatibility: verbatim, no patching.
        router_compat_total += 1
        try:
            _, err = router.normalize_intent(intent, [])
        except Exception as exc:  # noqa: BLE001 - report, never crash
            err = "exception: %r" % exc
        if err is not None:
            ok = False
            failures.append("%s: router schema reject: %s" % (cid, err))
        else:
            stats["router_compat"][0] += 1
        stats["router_compat"][1] += 1
    else:
        # unsupported: intent must be null, no scene fallback.
        if intent is not None:
            ok = False
            failures.append("%s: unsupported but normalizedIntent=%r"
                            % (cid, intent))

    # Golden semantic comparison (full intent incl. inner schemaVersion).
    if intent != case["expectedIntent"]:
        ok = False
        failures.append("%s: intent mismatch" % cid)
    else:
        stats["golden_semantic"][0] += 1
    stats["golden_semantic"][1] += 1

    # Unresolved concepts exact.
    unresolved = actual.get("unresolvedConcepts")
    if not isinstance(unresolved, list) or not all(
            isinstance(u, str) for u in unresolved):
        ok = False
        failures.append("%s: unresolvedConcepts not array[string]: %r"
                        % (cid, unresolved))
    elif unresolved != case["expectedUnresolvedConcepts"]:
        ok = False
        failures.append("%s: unresolved %s != %s"
                        % (cid, unresolved,
                           case["expectedUnresolvedConcepts"]))

    # Reason codes: enum-only + canonical order + golden equality.
    codes = actual.get("reasonCodes")
    if not isinstance(codes, list) or not all(
            isinstance(c, str) for c in codes):
        ok = False
        failures.append("%s: reasonCodes not array[string]" % cid)
    else:
        unknown = [c for c in codes if c not in CANONICAL_REASON_ORDER]
        if unknown:
            ok = False
            failures.append("%s: unknown reason codes %s" % (cid, unknown))
        canonical = sorted(set(codes), key=CANONICAL_REASON_ORDER.index)
        if codes != canonical:
            ok = False
            failures.append("%s: reasonCodes not canonical order: %s"
                            % (cid, codes))
        if codes != case["expectedReasonCodes"]:
            ok = False
            failures.append("%s: reasonCodes %s != %s"
                            % (cid, codes, case["expectedReasonCodes"]))
        else:
            stats["reasoncodes"][0] += 1
    stats["reasoncodes"][1] += 1

    # Guardrails exact per case.
    if actual.get("normalizerGuardrails") != GUARDRAILS_EXACT:
        ok = False
        failures.append("%s: guardrails mismatch" % cid)
    else:
        stats["guardrails"][0] += 1
    stats["guardrails"][1] += 1

    # Forbidden fields recursive scan (explicitRouteId is the only
    # allowed exception and is not in the forbidden sets).
    keys = []
    walk_keys(actual, keys)
    for key in FORBIDDEN_ROUTE_KEYS + FORBIDDEN_JUDGMENT_KEYS:
        if key in keys:
            ok = False
            failures.append("%s: forbidden field %r present" % (cid, key))
    if ok:
        stats["forbidden"][0] += 1
    stats["forbidden"][1] += 1

print("=== 12.2.1 validator statistics ===")
print("Golden semantic matches: %d/%d"
      % tuple(stats["golden_semantic"]))
print("Envelope schema: %d/%d" % tuple(stats["envelope_schema"]))
print("ReasonCodes: %d/%d" % tuple(stats["reasoncodes"]))
print("Guardrails: %d/%d" % tuple(stats["guardrails"]))
print("Forbidden-field scan: %d/%d" % tuple(stats["forbidden"]))
print("Router schema compatibility: %d/%d"
      % tuple(stats["router_compat"]))
print("failures: %d" % len(failures))
for failure in failures:
    print("  FAIL:", failure)

# ---------------------------------------------------------------------------
# Phase 4: Repeat-run raw contract + semantic stability.
# 12 key cases x 3 total executions each = 12 baselines + 24 repeats =
# 36 raw executions total.
# ---------------------------------------------------------------------------

SEMANTIC_FIELDS = ("normalizationStatus", "normalizedIntent",
                   "unresolvedConcepts", "reasonCodes",
                   "normalizerGuardrails")
KEY_CASES = ["c01", "c06", "c08", "c10", "c12", "c14",
             "c16", "c17", "c18", "c30", "c35", "c41"]

repeat_parse_total = 0
repeat_parse_ok = 0
repeat_failures = []

for cid in KEY_CASES:
    runs = [parsed_raw[cid]]
    for run_index in (2, 3):
        repeat_path = os.path.join(RAW_REPEAT_DIR,
                                   "%s_r%d.txt" % (cid, run_index))
        repeat_parse_total += 1
        if not os.path.isfile(repeat_path):
            repeat_failures.append("%s_r%d: repeat raw missing"
                                   % (cid, run_index))
            continue
        with open(repeat_path, "r", encoding="utf-8-sig") as handle:
            raw_text = handle.read()
        if "```" in raw_text:
            repeat_failures.append("%s_r%d: markdown fence in raw"
                                   % (cid, run_index))
            continue
        trimmed = raw_text.strip()
        if not (trimmed.startswith("{") and trimmed.endswith("}")):
            repeat_failures.append("%s_r%d: not a single JSON object"
                                   % (cid, run_index))
            continue
        try:
            parsed = json.loads(trimmed)
        except ValueError as exc:
            repeat_failures.append("%s_r%d: json.loads failed: %s"
                                   % (cid, run_index, exc))
            continue
        if not isinstance(parsed, dict):
            repeat_failures.append("%s_r%d: root not object"
                                   % (cid, run_index))
            continue
        repeat_parse_ok += 1
        runs.append(parsed)

    if len(runs) != 3:
        continue
    base = {field: runs[0][field] for field in SEMANTIC_FIELDS}
    for run_index, run in enumerate(runs):
        for field in SEMANTIC_FIELDS:
            if run[field] != base[field]:
                repeat_failures.append(
                    "%s run %d: field %s differs" % (cid, run_index + 1,
                                                     field))

print()
print("=== Phase 4: repeat runs ===")
print("Total raw executions: %d baselines + %d repeats = %d"
      % (len(parsed_raw), repeat_parse_total,
         len(parsed_raw) + repeat_parse_total))
print("Repeat raw direct parse: %d/%d"
      % (repeat_parse_ok, repeat_parse_total))
print("Repeat semantic stability (incl. guardrails): %d key cases x3, "
      "%d mismatches" % (len(KEY_CASES), len(repeat_failures)))
for failure in repeat_failures:
    print("  FAIL:", failure)

sys.exit(1 if (failures or raw_failures or repeat_failures) else 0)
