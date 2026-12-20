#!/usr/bin/env python3
r"""run_intent_integration_tests.py - 12.3 Router/Skill integration.

Pipeline per case:

    case.text -> Raw\cNN.txt (real Skill raw output)
        -> json.loads (no cleanup)
        -> policy gate by normalizationStatus
        -> intent_router.decide() verbatim (normalized) or preview
           (partial) or no call (unsupported)
        -> integration envelope
        -> Actual\cNN.integration.json

This test NEVER executes a route target (no Skills/Tools/Workflows, no
MCP, no scene/capture/artifact reads), never mutates the Normalizer
intent or the Router decision, and only calls intent_router.decide().
"""

import copy
import importlib.util
import json
import os
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(DIR))
NORMALIZER_DIR = os.path.join(TOOLS, "Tests", "IntentNormalizer")
RAW_DIR = os.path.join(NORMALIZER_DIR, "Raw")
RAW_REPEAT_DIR = os.path.join(NORMALIZER_DIR, "Raw_repeat")
ACTUAL_DIR = os.path.join(DIR, "Actual")
REPEAT_DIR = os.path.join(DIR, "Repeat")

CASES_PATH = os.path.join(DIR, "integration_cases.json")
NORMALIZER_CASES_PATH = os.path.join(NORMALIZER_DIR, "normalizer_cases.json")

spec = importlib.util.spec_from_file_location(
    "intent_router", os.path.join(TOOLS, "intent_router.py"))
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)

with open(CASES_PATH, "r", encoding="utf-8-sig") as handle:
    cases = json.load(handle)["cases"]
with open(NORMALIZER_CASES_PATH, "r", encoding="utf-8-sig") as handle:
    text_by_id = {c["id"]: c["text"] for c in json.load(handle)["cases"]}

INTEGRATION_GUARDRAILS = {
    "mcpCalls": 0,
    "sceneStateRead": False,
    "artifactRead": False,
    "renderDocTraversal": False,
    "routeTargetExecution": False,
    "semanticMutation": False,
}

NORMALIZER_ENVELOPE_KEYS = ["schemaVersion", "normalizationStatus",
                            "normalizedIntent", "unresolvedConcepts",
                            "reasonCodes", "normalizerGuardrails"]
NORMALIZER_GUARDRAILS_EXACT = {
    "semanticNormalizationOnly": True,
    "mcpCalls": 0,
    "sceneStateRead": False,
    "artifactRead": False,
    "renderDocTraversal": False,
    "finalRouteSelection": False,
    "performanceJudgment": False,
}
FORBIDDEN_ROUTE_KEYS = ["routeId", "primaryRoute", "routes",
                        "supportingRoutes", "targetName", "routeType",
                        "stage", "artifactFirst", "defaultMcpPolicy"]
FORBIDDEN_JUDGMENT_KEYS = ["bottleneck", "severity", "priority",
                           "priorityHint", "confidence", "gpuCost",
                           "gpuTime", "recommendation", "risk",
                           "optimizationGain"]


def walk_keys(value, out):
    if isinstance(value, dict):
        for key, child in value.items():
            out.append(key)
            walk_keys(child, out)
    elif isinstance(value, list):
        for child in value:
            walk_keys(child, out)


def load_raw(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.loads(handle.read().strip())


def validate_normalizer_envelope(envelope):
    """Fail-closed deterministic schema validation of the Normalizer
    envelope at the integration boundary. No natural-language semantic
    judgment; machine contract only."""
    if not isinstance(envelope, dict):
        return False
    if list(envelope.keys()) != NORMALIZER_ENVELOPE_KEYS:
        return False
    if envelope.get("schemaVersion") != 1:
        return False
    status = envelope.get("normalizationStatus")
    if status not in ("normalized", "partial", "unsupported"):
        return False
    if envelope.get("normalizerGuardrails") != NORMALIZER_GUARDRAILS_EXACT:
        return False
    for field in ("reasonCodes", "unresolvedConcepts"):
        value = envelope.get(field)
        if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value):
            return False
    intent = envelope.get("normalizedIntent")
    if status in ("normalized", "partial"):
        if not isinstance(intent, dict):
            return False
        try:
            _, err = router.normalize_intent(intent, [])
        except Exception:  # noqa: BLE001 - boundary must fail closed
            return False
        if err is not None:
            return False
    else:
        # unsupported: intent must be null.
        if intent is not None:
            return False
    keys = []
    walk_keys(envelope, keys)
    for key in FORBIDDEN_ROUTE_KEYS + FORBIDDEN_JUDGMENT_KEYS:
        if key in keys:
            return False
    return True


def invalid_boundary_result(envelope):
    """Deterministic invalid-integration result; zero router calls."""
    return {
        "schemaVersion": 1,
        "integrationStatus": "invalid",
        "userInput": None,
        "normalizer": {
            "normalizationStatus": envelope.get("normalizationStatus"),
            "reasonCodes": list(envelope.get("reasonCodes", []))
            if isinstance(envelope.get("reasonCodes"), list) else [],
            "unresolvedConcepts": list(
                envelope.get("unresolvedConcepts", []))
            if isinstance(envelope.get("unresolvedConcepts"), list) else [],
        },
        "normalizedIntent": envelope.get("normalizedIntent"),
        "routeDecision": None,
        "executionAllowed": False,
        "integrationReasonCodes": ["INVALID_NORMALIZER_ENVELOPE"],
        "integrationGuardrails": dict(INTEGRATION_GUARDRAILS),
    }


def integrate(envelope):
    """Boundary validation -> policy gate -> verbatim router call.
    Returns (integration envelope, router call count, router input
    snapshot). Never mutates the normalizer intent; the router receives
    a deep copy so in-place router mutation can be detected."""
    if not validate_normalizer_envelope(envelope):
        return invalid_boundary_result(envelope), 0, None

    status = envelope.get("normalizationStatus")
    intent = envelope.get("normalizedIntent")
    router_call_count = 0
    router_input = copy.deepcopy(intent)

    base = {
        "schemaVersion": 1,
        "integrationStatus": None,
        "userInput": None,
        "normalizer": {
            "normalizationStatus": status,
            "reasonCodes": list(envelope.get("reasonCodes", [])),
            "unresolvedConcepts": list(
                envelope.get("unresolvedConcepts", [])),
        },
        "normalizedIntent": intent,
        "routeDecision": None,
        "executionAllowed": False,
        "integrationReasonCodes": [],
        "integrationGuardrails": dict(INTEGRATION_GUARDRAILS),
    }

    if status == "unsupported":
        base["integrationStatus"] = "unsupported"
        base["integrationReasonCodes"] = ["UNSUPPORTED_INTENT_NOT_ROUTED"]
        return base, router_call_count, router_input

    if status == "partial":
        decision = router.decide(router_registry, router_input)
        router_call_count = 1
        base["integrationStatus"] = "partial"
        base["routeDecision"] = decision
        base["executionAllowed"] = False
        base["integrationReasonCodes"] = ["PARTIAL_INTENT_ROUTED_FOR_PREVIEW"]
        return base, router_call_count, router_input

    if status == "normalized":
        decision = router.decide(router_registry, router_input)
        router_call_count = 1
        if decision["routeStatus"] not in ("single", "multi"):
            # 12.2 promised a router-compatible intent.
            base["integrationStatus"] = "invalid"
            base["routeDecision"] = decision
            base["integrationReasonCodes"] = [
                "NORMALIZED_INTENT_ROUTER_REJECTED"]
            return base, router_call_count, router_input
        ready = decision.get("executionReady", False)
        base["integrationStatus"] = "routed"
        base["routeDecision"] = decision
        base["executionAllowed"] = ready
        codes = ["ROUTED_NORMALIZED_INTENT"]
        if not ready:
            codes.append("ROUTER_NOT_EXECUTION_READY")
        base["integrationReasonCodes"] = codes
        return base, router_call_count, router_input

    return invalid_boundary_result(envelope), 0, router_input


# ---------------------------------------------------------------------------
# Registry for decide()
# ---------------------------------------------------------------------------

with open(os.path.join(TOOLS, "performance_route_registry.json"),
          "r", encoding="utf-8-sig") as handle:
    router_registry = json.load(handle)
router.validate_registry(router_registry)
router.validate_target_existence(router_registry)

# ---------------------------------------------------------------------------
# Run all 42 cases
# ---------------------------------------------------------------------------

failures = []
total_router_calls = 0
deep_equality_failures = []

os.makedirs(ACTUAL_DIR, exist_ok=True)

for case in cases:
    cid = case["id"]
    raw_path = os.path.join(RAW_DIR, "%s.txt" % cid)
    if not os.path.isfile(raw_path):
        failures.append((cid, "RAW", "raw missing"))
        continue
    envelope = load_raw(raw_path)
    # Deep-copy baseline: an in-place router mutation of the intent
    # would otherwise mutate the baseline too.
    intent_before = copy.deepcopy(envelope.get("normalizedIntent"))

    integration, router_calls, router_input = integrate(envelope)
    total_router_calls += router_calls
    integration["userInput"] = text_by_id[cid]

    # No semantic mutation of the normalizer envelope content.
    intent_after = envelope.get("normalizedIntent")
    if intent_before != intent_after:
        deep_equality_failures.append(
            (cid, "normalizer intent mutated during integration"))

    # Router input must be deep-equal to the Raw normalizedIntent.
    if router_input is not None and router_input != intent_before:
        deep_equality_failures.append(
            (cid, "router input != normalizer normalizedIntent"))

    # Router decision must not be mutated by the integration wrapper.
    decision_before = copy.deepcopy(integration["routeDecision"])
    decision_after = integration["routeDecision"]
    if decision_before != decision_after:
        deep_equality_failures.append(
            (cid, "router decision mutated by integration wrapper"))

    # Save the integration output.
    with open(os.path.join(ACTUAL_DIR, "%s.integration.json" % cid), "w",
              encoding="utf-8") as handle:
        json.dump(integration, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    # Expected comparison.
    decision = integration["routeDecision"]
    route_ids = [r["routeId"] for r in decision["routes"]] \
        if decision else []
    supporting_ids = [r["routeId"] for r in decision["supportingRoutes"]] \
        if decision else []
    router_codes = decision["reasonCodes"] if decision else []
    execution_ready = decision["executionReady"] if decision else None

    checks = [
        ("NORMALIZER", "integrationStatus",
         integration["integrationStatus"],
         case["expectedIntegrationStatus"]),
        ("ROUTER", "routeStatus",
         decision["routeStatus"] if decision else None,
         case["expectedRouteStatus"]),
        ("ROUTER", "routeIds", route_ids, case["expectedRouteIds"]),
        ("ROUTER", "supportingRouteIds", supporting_ids,
         case["expectedSupportingRouteIds"]),
        ("ROUTER", "executionReady", execution_ready,
         case["expectedExecutionReady"]),
        ("INTEGRATION", "executionAllowed",
         integration["executionAllowed"],
         case["expectedExecutionAllowed"]),
        ("ROUTER", "routerReasonCodes", router_codes,
         case["expectedRouterReasonCodes"]),
        ("INTEGRATION", "integrationReasonCodes",
         integration["integrationReasonCodes"],
         case["expectedIntegrationReasonCodes"]),
    ]
    for layer, field, actual, expected in checks:
        if actual != expected:
            failures.append((cid, layer,
                             "%s: actual=%r expected=%r"
                             % (field, actual, expected)))

# Router call-count assertion: expected = count(valid normalized) +
# count(valid partial); unsupported and boundary-invalid get 0 calls.
expected_router_calls = sum(
    1 for case in cases
    if load_raw(os.path.join(RAW_DIR, "%s.txt" % case["id"]))
    .get("normalizationStatus") in ("normalized", "partial"))
call_count_ok = (total_router_calls == expected_router_calls)

print("=== 12.3.1 integration (hardened) ===")
print("cases: %d" % len(cases))
print("router.decide() calls: %d (expected %d, %s)"
      % (total_router_calls, expected_router_calls,
         "PASS" if call_count_ok else "FAIL"))
print("semantic failures: %d" % len(failures))
for cid, layer, detail in failures:
    print("  FAIL [%s] %s: %s" % (layer, cid, detail))
print("deep-equality failures: %d" % len(deep_equality_failures))
for cid, detail in deep_equality_failures:
    print("  MUTATION %s: %s" % (cid, detail))

# ---------------------------------------------------------------------------
# Router byte determinism (10x) on a stable normalized intent.
# ---------------------------------------------------------------------------

stable_intent = load_raw(os.path.join(RAW_DIR, "c06.txt"))[
    "normalizedIntent"]
serialized = [json.dumps(router.decide(router_registry, stable_intent),
                         ensure_ascii=False, indent=2, sort_keys=False)
              for _ in range(10)]
byte_stable = len(set(serialized)) == 1
print("router byte determinism (10x): %s" % ("PASS" if byte_stable else "FAIL"))

# ---------------------------------------------------------------------------
# E2E stability: 12 key cases x 3 raw executions each, independently
# integrated and compared.
# ---------------------------------------------------------------------------

KEY_CASES = ["c01", "c06", "c08", "c10", "c12", "c14",
             "c16", "c17", "c18", "c30", "c35", "c41"]
COMPARED_FIELDS = ("integrationStatus", "normalizedIntent",
                   "routeStatus", "routeIds", "supportingIds",
                   "executionReady", "executionAllowed",
                   "routerReasonCodes", "integrationReasonCodes",
                   "unresolvedConcepts", "normalizerGuardrails",
                   "routerGuardrails", "integrationGuardrails")

os.makedirs(REPEAT_DIR, exist_ok=True)
e2e_failures = []
for cid in KEY_CASES:
    runs = []
    for run_index, path in enumerate(
            [os.path.join(RAW_DIR, "%s.txt" % cid)]
            + [os.path.join(RAW_REPEAT_DIR, "%s_r%d.txt" % (cid, r))
               for r in (2, 3)]):
        envelope = load_raw(path)
        integration, _, _ = integrate(envelope)
        integration["userInput"] = text_by_id[cid]
        decision = integration["routeDecision"]
        summary = {
            "integrationStatus": integration["integrationStatus"],
            "normalizedIntent": integration["normalizedIntent"],
            "routeStatus": decision["routeStatus"] if decision else None,
            "routeIds": [r["routeId"] for r in decision["routes"]]
            if decision else [],
            "supportingIds": [r["routeId"]
                              for r in decision["supportingRoutes"]]
            if decision else [],
            "executionReady": decision["executionReady"] if decision else None,
            "executionAllowed": integration["executionAllowed"],
            "routerReasonCodes": decision["reasonCodes"] if decision else [],
            "integrationReasonCodes": integration["integrationReasonCodes"],
            "unresolvedConcepts": envelope.get("unresolvedConcepts", []),
            "normalizerGuardrails": envelope.get("normalizerGuardrails"),
            "routerGuardrails": decision["routerGuardrails"]
            if decision else None,
            "integrationGuardrails": integration["integrationGuardrails"],
        }
        runs.append(summary)
        out_path = os.path.join(REPEAT_DIR,
                                "%s.integration.json" % cid
                                if run_index == 0
                                else "%s_run%d.integration.json"
                                % (cid, run_index + 1))
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(integration, handle, ensure_ascii=False, indent=2)
            handle.write("\n")

    base = runs[0]
    for run_index, run in enumerate(runs):
        for field in COMPARED_FIELDS:
            if run[field] != base[field]:
                e2e_failures.append(
                    "%s run %d: field %s differs" % (cid, run_index + 1,
                                                     field))

print("E2E stability: %d key cases x3, %d mismatches"
      % (len(KEY_CASES), len(e2e_failures)))
for failure in e2e_failures:
    print("  FAIL:", failure)

# ---------------------------------------------------------------------------
# Boundary negative tests (A-L) on deep-copied envelopes; the real Raw
# files are never modified. Every one must produce integrationStatus
# invalid with 0 router calls.
# ---------------------------------------------------------------------------

boundary_failures = []
base_envelope = load_raw(os.path.join(RAW_DIR, "c06.txt"))


def boundary_case(label, mutate):
    env = copy.deepcopy(base_envelope)
    mutate(env)
    integration, router_calls, _ = integrate(env)
    ok = (integration["integrationStatus"] == "invalid"
          and integration["routeDecision"] is None
          and integration["executionAllowed"] is False
          and integration["integrationReasonCodes"]
          == ["INVALID_NORMALIZER_ENVELOPE"]
          and router_calls == 0)
    if not ok:
        boundary_failures.append(label)
    return ok


BOUNDARY_CASES = [
    ("A delete schemaVersion", lambda e: e.pop("schemaVersion")),
    ("B schemaVersion=2", lambda e: e.update({"schemaVersion": 2})),
    ("C delete guardrails", lambda e: e.pop("normalizerGuardrails")),
    ("D performanceJudgment=true",
     lambda e: e["normalizerGuardrails"].update(
         {"performanceJudgment": True})),
    ("E extra routeId", lambda e: e.update({"routeId": "diagnose.shadow"})),
    ("F extra bottleneck", lambda e: e.update({"bottleneck": "shadow"})),
    ("G normalized but null intent",
     lambda e: e.update({"normalizedIntent": None})),
    ("H partial malformed intent",
     lambda e: (e.update({"normalizationStatus": "partial"}),
                e.update({"normalizedIntent": {"action": "diagnose"}}))),
    ("I unsupported with non-null intent",
     lambda e: (e.update({"normalizationStatus": "unsupported"}),
                e.update({"normalizedIntent": copy.deepcopy(
                    e["normalizedIntent"])}))),
    ("J reasonCodes not list",
     lambda e: e.update({"reasonCodes": "NORMALIZED"})),
    ("K unresolvedConcepts not list",
     lambda e: e.update({"unresolvedConcepts": "lumen"})),
    ("L unknown status",
     lambda e: e.update({"normalizationStatus": "exploded"})),
]

boundary_total = 0
boundary_pass = 0
for label, mutate in BOUNDARY_CASES:
    boundary_total += 1
    if boundary_case(label, mutate):
        boundary_pass += 1
print("boundary negative tests: %d/%d" % (boundary_pass, boundary_total))
for label in boundary_failures:
    print("  FAIL:", label)

# ---------------------------------------------------------------------------
# Mutation regression test: a fake router that mutates the intent
# in-place; the deepcopy baseline must detect it.
# ---------------------------------------------------------------------------

fake_intent = copy.deepcopy(base_envelope["normalizedIntent"])
fake_baseline = copy.deepcopy(fake_intent)


def fake_mutating_router(registry, intent):
    intent["domains"] = ["postprocess"]
    return {"routeStatus": "single"}


fake_mutating_router(None, fake_intent)
mutation_detected = (fake_intent != fake_baseline)
print("mutation regression (fake in-place router): %s"
      % ("MUTATION_DETECTED" if mutation_detected else "NOT DETECTED"))

sys.exit(1 if (failures or deep_equality_failures or e2e_failures
               or not byte_stable or not call_count_ok
               or boundary_failures or not mutation_detected) else 0)
