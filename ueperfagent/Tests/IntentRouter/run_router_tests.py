#!/usr/bin/env python3
r"""run_router_tests.py - 12.1 Intent Router test matrix + determinism.

Runs the full spec matrix (A..AD), negative tests, and a 10x
byte-stability determinism check. Never calls MCP, never reads scene
state or artifacts — it only exercises the router itself.
"""

import importlib.util
import json
import os
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROUTER_PATH = os.path.join(TOOLS, "intent_router.py")
REGISTRY_PATH = os.path.join(TOOLS, "performance_route_registry.json")
FIXTURES_DIR = os.path.dirname(os.path.abspath(__file__))

spec = importlib.util.spec_from_file_location("intent_router", ROUTER_PATH)
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)

registry = router.load_registry(REGISTRY_PATH)
router.validate_registry(registry)
router.validate_target_existence(registry)


def run(intent):
    # Normalized intents always carry schemaVersion (missing
    # schemaVersion is an INVALID_SCHEMA_VERSION case, covered by Y).
    full = dict(intent)
    full.setdefault("schemaVersion", 1)
    return router.decide(registry, full)


def primary(decision):
    return decision["primaryRoute"]["routeId"] if decision["primaryRoute"] else None


def routes(decision):
    return [r["routeId"] for r in decision["routes"]]


def supporting(decision):
    return [r["routeId"] for r in decision["supportingRoutes"]]


def has_reason(decision, code):
    return code in decision["reasonCodes"]


# ---------------------------------------------------------------------------
# Matrix
# ---------------------------------------------------------------------------

CASES = [
    # (id, intent, expected_status, expected_routes, expected_primary,
    #  expected_supporting, expected_reasons)
    ("A", {"action": "analyze", "domains": ["scene"]},
     "single", ["scene.full_analysis"], "scene.full_analysis", [], ["SCENE_FULL_ANALYSIS"]),
    ("B", {"action": "diagnose", "domains": ["scene"]},
     "single", ["scene.full_analysis"], "scene.full_analysis", [], ["SCENE_FULL_ANALYSIS"]),
    ("C", {"action": "summarize", "domains": ["scene"]},
     "single", ["scene.render_summary"], "scene.render_summary", [], ["SCENE_RENDER_SUMMARY"]),
    ("D", {"action": "inspect", "domains": ["actor"]},
     "single", ["entity.selected_actor"], "entity.selected_actor", [], []),
    ("E", {"action": "inspect", "domains": ["material"]},
     "single", ["entity.material"], "entity.material", [], []),
    ("F", {"action": "diagnose", "domains": ["shadow"]},
     "single", ["diagnose.shadow"], "diagnose.shadow", [], ["SUBSYSTEM_DIAGNOSIS"]),
    ("G", {"action": "diagnose", "domains": ["foliage"]},
     "single", ["diagnose.foliage"], "diagnose.foliage", [], ["SUBSYSTEM_DIAGNOSIS"]),
    ("H", {"action": "diagnose", "domains": ["basepass"]},
     "single", ["diagnose.basepass"], "diagnose.basepass", [], ["SUBSYSTEM_DIAGNOSIS"]),
    ("I", {"action": "diagnose", "domains": ["translucency"]},
     "single", ["diagnose.translucency"], "diagnose.translucency", [], ["SUBSYSTEM_DIAGNOSIS"]),
    ("J", {"action": "diagnose", "domains": ["postprocess"]},
     "single", ["diagnose.postprocess"], "diagnose.postprocess", [], ["SUBSYSTEM_DIAGNOSIS"]),
    ("K", {"action": "summarize", "domains": ["postprocess"]},
     "single", ["diagnose.postprocess"], "diagnose.postprocess", [],
     ["SUBSYSTEM_SUMMARY_USES_DIAGNOSTIC_ARTIFACT"]),
    ("L", {"action": "diagnose", "domains": ["shadow", "foliage"]},
     "multi", ["diagnose.shadow", "diagnose.foliage"], None, [], ["MULTI_SUBSYSTEM"]),
    ("M", {"action": "diagnose", "domains": ["postprocess", "shadow"]},
     "multi", ["diagnose.shadow", "diagnose.postprocess"], None, [], ["MULTI_SUBSYSTEM"]),
    ("N", {"action": "diagnose", "domains": ["scene", "shadow", "postprocess"]},
     "single", ["scene.full_analysis"], "scene.full_analysis",
     ["diagnose.shadow", "diagnose.postprocess"],
     ["SCENE_FULL_ANALYSIS", "SCENE_ANALYSIS_COVERS_SUBSYSTEM_CONTEXT"]),
    ("O", {"action": "diagnose", "domains": ["shadow"],
           "target": {"type": "selected_actor", "identifier": None}},
     "single", ["diagnose.shadow"], "diagnose.shadow",
     ["entity.selected_actor"],
     ["SUBSYSTEM_DIAGNOSIS", "ENTITY_DRILLDOWN_SUPPORT_AVAILABLE"]),
    ("P", {"action": "diagnose", "domains": ["translucency"],
           "target": {"type": "material", "identifier": None}},
     "single", ["diagnose.translucency"], "diagnose.translucency",
     ["entity.material"],
     ["SUBSYSTEM_DIAGNOSIS", "ENTITY_DRILLDOWN_SUPPORT_AVAILABLE"]),
    ("Q", {"action": "snapshot", "domains": ["scene"]},
     "single", ["scene.performance_snapshot"], "scene.performance_snapshot", [],
     ["PERFORMANCE_SNAPSHOT"]),
    ("R", {"action": "snapshot", "domains": []},
     "single", ["scene.performance_snapshot"], "scene.performance_snapshot", [],
     ["PERFORMANCE_SNAPSHOT"]),
    ("S", {"action": "report", "domains": ["scene"]},
     "single", ["scene.standard_report"], "scene.standard_report", [],
     ["STANDARD_PERFORMANCE_REPORT"]),
    ("T", {"action": "report", "domains": []},
     "single", ["scene.standard_report"], "scene.standard_report", [],
     ["STANDARD_PERFORMANCE_REPORT"]),
    ("U", {"action": "snapshot", "domains": ["shadow"]},
     "invalid", [], None, [], ["INVALID_ACTION_DOMAIN_COMBINATION"]),
    ("V", {"action": "report", "domains": ["postprocess"]},
     "invalid", [], None, [], ["INVALID_ACTION_DOMAIN_COMBINATION"]),
    ("W", {"action": "diagnose", "domains": ["scene"], "explicitRouteId": "no.such.route"},
     "unsupported", [], None, [], ["UNKNOWN_EXPLICIT_ROUTE"]),
    ("X", {"action": "diagnose", "domains": ["shadow", "shadow"]},
     "single", ["diagnose.shadow"], "diagnose.shadow", [],
     ["DUPLICATE_DOMAIN_REMOVED", "SUBSYSTEM_DIAGNOSIS"]),
    ("Y", {"schemaVersion": 2, "action": "diagnose", "domains": ["scene"]},
     "invalid", [], None, [], ["INVALID_SCHEMA_VERSION"]),
    ("Z", {"action": "explode", "domains": ["scene"]},
     "invalid", [], None, [], ["INVALID_ACTION"]),
    ("AA", {"action": "diagnose", "domains": ["nanite"]},
     "invalid", [], None, [], ["INVALID_DOMAIN"]),
    ("AB", {"action": "analyze", "domains": []},
     "invalid", [], None, [], ["INVALID_ACTION_DOMAIN_COMBINATION"]),
    ("AC", {"action": "inspect", "domains": []},
     "invalid", [], None, [], ["INVALID_ACTION_DOMAIN_COMBINATION"]),
    # AD: entity.material with a null identifier. The actual
    # GetMaterialRenderInfo tool has NO parameters (reads editor
    # selection), so no identifier requirement exists and
    # executionReady stays true. This documents the real tool schema.
    ("AD", {"action": "inspect", "domains": ["material"],
            "target": {"type": "material", "identifier": None}},
     "single", ["entity.material"], "entity.material", [], []),
]

failures = []
for case_id, intent, exp_status, exp_routes, exp_primary, exp_supporting, exp_reasons in CASES:
    decision = run(intent)
    ok = True
    checks = []
    if decision["routeStatus"] != exp_status:
        ok = False
        checks.append("status=%s exp=%s" % (decision["routeStatus"], exp_status))
    if routes(decision) != exp_routes:
        ok = False
        checks.append("routes=%s exp=%s" % (routes(decision), exp_routes))
    if primary(decision) != exp_primary:
        ok = False
        checks.append("primary=%s exp=%s" % (primary(decision), exp_primary))
    if supporting(decision) != exp_supporting:
        ok = False
        checks.append("supporting=%s exp=%s" % (supporting(decision), exp_supporting))
    for code in exp_reasons:
        if not has_reason(decision, code):
            ok = False
            checks.append("missing reason %s" % code)
    if not ok:
        failures.append((case_id, checks))
    print("%-4s %-8s %s" % (case_id, decision["routeStatus"],
                            "PASS" if ok else "FAIL " + "; ".join(checks)))

print()
print("matrix: %d cases, %d failures" % (len(CASES), len(failures)))

# ---------------------------------------------------------------------------
# Readiness synthetic tests (temporary registries; the real registry
# is never modified)
# ---------------------------------------------------------------------------

import copy

readiness_failures = []


def temp_registry(route_id, required_inputs):
    reg = copy.deepcopy(registry)
    for route in reg["routes"]:
        if route["routeId"] == route_id:
            route["requiredInputs"] = list(required_inputs)
    return reg


# A. material route requires target.identifier; identifier null -> not ready
reg = temp_registry("entity.material", ["target.identifier"])
d = router.decide(reg, {"schemaVersion": 1, "action": "inspect",
                        "domains": ["material"],
                        "target": {"type": "material", "identifier": None}})
ok = (d["routeStatus"] == "single"
      and d["executionReady"] is False
      and d["missingInputs"] == ["target.identifier"]
      and "MISSING_REQUIRED_INPUT" in d["reasonCodes"])
readiness_failures.append("A" if not ok else None)
print("readiness A (null identifier not ready): %s" % ("PASS" if ok else "FAIL"))

# B. same with a non-empty identifier -> ready
d = router.decide(reg, {"schemaVersion": 1, "action": "inspect",
                        "domains": ["material"],
                        "target": {"type": "material",
                                   "identifier": "/Game/Test/M"}})
ok = (d["executionReady"] is True and d["missingInputs"] == [])
readiness_failures.append("B" if not ok else None)
print("readiness B (identifier present ready): %s" % ("PASS" if ok else "FAIL"))

# C. explicit route also honors requiredInputs
d = router.decide(reg, {"schemaVersion": 1, "action": "diagnose",
                        "domains": ["scene"],
                        "explicitRouteId": "entity.material",
                        "target": {"type": "material", "identifier": None}})
ok = (d["routeStatus"] == "single"
      and d["primaryRoute"]["routeId"] == "entity.material"
      and d["executionReady"] is False
      and d["missingInputs"] == ["target.identifier"])
readiness_failures.append("C" if not ok else None)
print("readiness C (explicit route readiness): %s" % ("PASS" if ok else "FAIL"))

# D. multi with one route requiring the identifier; both routes kept
reg = temp_registry("diagnose.postprocess", ["target.identifier"])
d = router.decide(reg, {"schemaVersion": 1, "action": "diagnose",
                        "domains": ["shadow", "postprocess"],
                        "target": {"type": "none", "identifier": None}})
ok = (d["routeStatus"] == "multi"
      and [r["routeId"] for r in d["routes"]]
      == ["diagnose.shadow", "diagnose.postprocess"]
      and d["executionReady"] is False
      and d["missingInputs"] == ["target.identifier"])
readiness_failures.append("D" if not ok else None)
print("readiness D (multi partial readiness): %s" % ("PASS" if ok else "FAIL"))

# E. supporting route requirement does not block the primary
reg = temp_registry("entity.material", ["target.identifier"])
d = router.decide(reg, {"schemaVersion": 1, "action": "diagnose",
                        "domains": ["translucency"],
                        "target": {"type": "material", "identifier": None}})
ok = (d["routeStatus"] == "single"
      and d["executionReady"] is True
      and d["missingInputs"] == []
      and any(r["routeId"] == "entity.material"
              for r in d["supportingRoutes"]))
readiness_failures.append("E" if not ok else None)
print("readiness E (supporting does not block): %s" % ("PASS" if ok else "FAIL"))

readiness_failures = [f for f in readiness_failures if f]
print("readiness: 5 checks, %d failures" % len(readiness_failures))

# ---------------------------------------------------------------------------
# Intent robustness tests (no crash, canonical invalid shape)
# ---------------------------------------------------------------------------

robustness_failures = []
for label, root in (("list", []), ("string", "hello"), ("null", None)):
    d = router.decide(registry, root)
    ok = (d["routeStatus"] == "invalid"
          and "INVALID_INTENT_ROOT" in d["reasonCodes"]
          and d["normalizedIntent"]["schemaVersion"] is None
          and d["executionReady"] is False)
    if not ok:
        robustness_failures.append(label)
    print("robustness root=%s: %s" % (label, "PASS" if ok else "FAIL"))

# CLI-level: malformed JSON file and missing file (via load_intent_file)
import tempfile
bad_path = os.path.join(tempfile.gettempdir(), "bad_intent.json")
with open(bad_path, "w", encoding="utf-8") as handle:
    handle.write('{"schemaVersion":')
intent, err = router.load_intent_file(bad_path)
ok = intent is None and err == "INVALID_INTENT_JSON"
robustness_failures.append("malformed" if not ok else None)
print("robustness malformed json: %s" % ("PASS" if ok else "FAIL"))
os.remove(bad_path)

intent, err = router.load_intent_file(
    os.path.join(tempfile.gettempdir(), "no_such_intent_12345.json"))
ok = intent is None and err == "INVALID_INTENT_INPUT"
robustness_failures.append("missing" if not ok else None)
print("robustness missing file: %s" % ("PASS" if ok else "FAIL"))

robustness_failures = [f for f in robustness_failures if f]
print("robustness: 5 checks, %d failures" % len(robustness_failures))

# ---------------------------------------------------------------------------
# Registry completeness / compatibility negative tests (fatal expected)
# ---------------------------------------------------------------------------

registry_neg_failures = []


def expect_fatal(label, mutator):
    reg = copy.deepcopy(registry)
    mutator(reg)
    try:
        router.validate_registry(reg)
        return False
    except SystemExit:
        return True


ok = expect_fatal("remove core route",
                  lambda r: r["routes"].remove(
                      next(x for x in r["routes"]
                           if x["routeId"] == "diagnose.shadow")))
registry_neg_failures.append("A" if not ok else None)
print("registry neg A (missing core route fatal): %s" % ("PASS" if ok else "FAIL"))

ok = expect_fatal("disable core route",
                  lambda r: next(x for x in r["routes"]
                                 if x["routeId"] == "diagnose.shadow")
                  .update({"enabled": False}))
registry_neg_failures.append("B" if not ok else None)
print("registry neg B (disabled core route fatal): %s" % ("PASS" if ok else "FAIL"))

ok = expect_fatal("action mismatch",
                  lambda r: next(x for x in r["routes"]
                                 if x["routeId"] == "diagnose.shadow")
                  .update({"supportedActions": ["summarize"]}))
registry_neg_failures.append("C" if not ok else None)
print("registry neg C (action mismatch fatal): %s" % ("PASS" if ok else "FAIL"))

ok = expect_fatal("unknown requiredInput path",
                  lambda r: next(x for x in r["routes"]
                                 if x["routeId"] == "entity.material")
                  .update({"requiredInputs": ["unknown.path"]}))
registry_neg_failures.append("D" if not ok else None)
print("registry neg D (unknown requiredInput fatal): %s" % ("PASS" if ok else "FAIL"))

ok = expect_fatal("duplicate requiredInputs",
                  lambda r: next(x for x in r["routes"]
                                 if x["routeId"] == "entity.material")
                  .update({"requiredInputs": ["target.identifier",
                                              "target.identifier"]}))
registry_neg_failures.append("E" if not ok else None)
print("registry neg E (duplicate requiredInput fatal): %s" % ("PASS" if ok else "FAIL"))

registry_neg_failures = [f for f in registry_neg_failures if f]
print("registry negatives: 5 checks, %d failures" % len(registry_neg_failures))

# ---------------------------------------------------------------------------
# Negative tests (guardrail contract)
# ---------------------------------------------------------------------------

sample = run({"action": "diagnose", "domains": ["shadow"]})
negative_checks = {
    "guardrails.decisionOnly": sample["routerGuardrails"]["decisionOnly"] is True,
    "guardrails.mcpCalls == 0": sample["routerGuardrails"]["mcpCalls"] == 0,
    "guardrails.renderDocTraversal false": sample["routerGuardrails"]["renderDocTraversal"] is False,
    "guardrails.ueRescan false": sample["routerGuardrails"]["ueRescan"] is False,
    "guardrails.sceneStateRead false": sample["routerGuardrails"]["sceneStateRead"] is False,
    "guardrails.artifactRead false": sample["routerGuardrails"]["artifactRead"] is False,
    "guardrails.llmRouteSelection false": sample["routerGuardrails"]["llmRouteSelection"] is False,
    "guardrails.futureStageRoutingDisabled true": sample["routerGuardrails"]["futureStageRoutingDisabled"] is True,
    "all route stages <= 11": all(r["stage"] <= 11 for r in sample["routes"] + sample["supportingRoutes"]),
}
forbidden_keys = ("severity", "performancePriority", "candidatePriority",
                  "confidence", "bottleneck", "gpuTime", "gpuCost",
                  "recommendation", "risk", "optimizationGain",
                  "priorityHint", "timestamp", "uuid")
serialized = json.dumps(sample, ensure_ascii=False).lower()
negative_checks["no forbidden output keys"] = all(
    key not in serialized for key in forbidden_keys)

neg_fail = [k for k, v in negative_checks.items() if not v]
print("negative tests: %d checks, %d failures"
      % (len(negative_checks), len(neg_fail)))
for key in neg_fail:
    print("  FAIL:", key)

# ---------------------------------------------------------------------------
# Determinism: 10x byte-stability
# ---------------------------------------------------------------------------

determinism_cases = [
    {"schemaVersion": 1, "action": "analyze", "domains": ["scene"]},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["translucency"]},
    {"schemaVersion": 1, "action": "summarize", "domains": ["postprocess"]},
    {"schemaVersion": 1, "action": "inspect", "domains": ["material"]},
    {"schemaVersion": 1, "action": "report", "domains": []},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["shadow", "foliage"]},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["postprocess", "shadow"],
     "target": {"type": "selected_actor", "identifier": None}},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["scene", "postprocess"]},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["nanite"]},
    {"schemaVersion": 1, "action": "snapshot", "domains": ["foliage"]},
    {"schemaVersion": 1, "action": "diagnose", "domains": ["scene"],
     "explicitRouteId": "no.such.route"},
    # Required-input readiness cases (temporary registry).
    {"_registry": temp_registry("entity.material", ["target.identifier"]),
     "schemaVersion": 1, "action": "inspect", "domains": ["material"],
     "target": {"type": "material", "identifier": None}},
    {"_registry": temp_registry("diagnose.postprocess", ["target.identifier"]),
     "schemaVersion": 1, "action": "diagnose", "domains": ["shadow", "postprocess"],
     "target": {"type": "none", "identifier": None}},
    # Invalid-root cases.
    {"_intent": []},
    {"_intent": "hello"},
]
determinism_failures = []
for index, case in enumerate(determinism_cases):
    if "_intent" in case:
        raw = case["_intent"]
        outputs = [json.dumps(router.decide(registry, raw),
                              ensure_ascii=False, indent=2, sort_keys=False)
                   for _ in range(10)]
    elif "_registry" in case:
        reg = case["_registry"]
        intent = {k: v for k, v in case.items() if k != "_registry"}
        outputs = [json.dumps(router.decide(reg, intent),
                              ensure_ascii=False, indent=2, sort_keys=False)
                   for _ in range(10)]
    else:
        outputs = [json.dumps(run(case), ensure_ascii=False, indent=2,
                              sort_keys=False)
                   for _ in range(10)]
    if len(set(outputs)) != 1:
        determinism_failures.append(index)
    print("determinism case %d: %s" % (index, "PASS" if len(set(outputs)) == 1 else "FAIL"))
print("determinism: %d cases x10, %d failures"
      % (len(determinism_cases), len(determinism_failures)))

# ---------------------------------------------------------------------------
# Fixtures written for future 12.2 / 12.3 consumption
# ---------------------------------------------------------------------------

os.makedirs(FIXTURES_DIR, exist_ok=True)
for case_id, intent, *_ in CASES:
    path = os.path.join(FIXTURES_DIR, "intent_%s.json" % case_id)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(intent, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

print("fixtures written to %s" % FIXTURES_DIR)

sys.exit(1 if (failures or neg_fail or determinism_failures) else 0)
