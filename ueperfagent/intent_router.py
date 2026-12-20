#!/usr/bin/env python3
r"""intent_router.py - Deterministic Intent Router Core (12.1).

Maps a Normalized Intent JSON to a Route Decision using deterministic
code only. This router does NOT handle natural language (that is 12.2's
Normalizer) and does NOT make the final Skill/Tool/Workflow choice via
LLM reasoning.

Decision-only contract: this program never calls Unreal MCP, never
calls RenderDoc MCP, never executes Skills/Tools/Workflows, never reads
the UE Scene / Level / Actors / captures, and never reads any
scene-state artifact (performance_report.json, subsystem reports,
snapshots, ...). It is fully decoupled from scene state.

Usage:
  python Tools\TAAgent\intent_router.py --intent <intent.json>
  python Tools\TAAgent\intent_router.py --intent <intent.json> ^
      --registry <registry.json> --output <intent_route.json>
"""

import argparse
import json
import os
import re
import sys

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

VALID_ACTIONS = ("analyze", "diagnose", "summarize", "inspect",
                 "snapshot", "report")

# Canonical domain order. Input order never affects route output order.
DOMAIN_ORDER = [
    "scene",
    "actor",
    "material",
    "shadow",
    "foliage",
    "basepass",
    "translucency",
    "postprocess",
]

VALID_DOMAINS = set(DOMAIN_ORDER)

# Subsystem diagnostic order (a subset of DOMAIN_ORDER).
SUBSYSTEM_DOMAINS = [
    "shadow",
    "foliage",
    "basepass",
    "translucency",
    "postprocess",
]

VALID_TARGET_TYPES = ("none", "selected_actor", "actor", "material")

VALID_REQUESTED_OUTPUTS = ("default", "facts", "summary", "diagnosis",
                           "snapshot", "report")

VALID_ROUTE_TYPES = ("skill", "tool", "workflow", "artifact_workflow")

# The highest stage that is a real runtime route target today.
MAX_CURRENT_STAGE = 11

SUBSYSTEM_ROUTE_BY_DOMAIN = {
    "shadow": "diagnose.shadow",
    "foliage": "diagnose.foliage",
    "basepass": "diagnose.basepass",
    "translucency": "diagnose.translucency",
    "postprocess": "diagnose.postprocess",
}

# Core Route Matrix contract: every one of these routes must exist,
# be enabled, and support the required actions, because the hardcoded
# decision matrix depends on them. Extra registry routes are allowed.
CORE_ROUTE_IDS = [
    "scene.full_analysis",
    "scene.render_summary",
    "entity.selected_actor",
    "entity.material",
    "scene.performance_snapshot",
    "scene.standard_report",
    "diagnose.shadow",
    "diagnose.foliage",
    "diagnose.basepass",
    "diagnose.translucency",
    "diagnose.postprocess",
]

CORE_ROUTE_ACTIONS = {
    "scene.full_analysis": ("analyze", "diagnose"),
    "scene.render_summary": ("summarize",),
    "entity.selected_actor": ("inspect",),
    "entity.material": ("inspect",),
    "scene.performance_snapshot": ("snapshot",),
    "scene.standard_report": ("report",),
    "diagnose.shadow": ("analyze", "diagnose", "summarize"),
    "diagnose.foliage": ("analyze", "diagnose", "summarize"),
    "diagnose.basepass": ("analyze", "diagnose", "summarize"),
    "diagnose.translucency": ("analyze", "diagnose", "summarize"),
    "diagnose.postprocess": ("analyze", "diagnose", "summarize"),
}

# Normalized Intent field paths a registry route may require. These
# are part of the Router contract, never runtime AI inference. Future
# schema fields extend this set; unknown paths are a registry error.
ALLOWED_REQUIRED_INPUT_PATHS = (
    "target.identifier",
)

# Reason codes (enum-like, never free-form explanation strings).
REASON_CODES = (
    "EXPLICIT_ROUTE_SELECTED",
    "SCENE_FULL_ANALYSIS",
    "SCENE_RENDER_SUMMARY",
    "PERFORMANCE_SNAPSHOT",
    "STANDARD_PERFORMANCE_REPORT",
    "SUBSYSTEM_DIAGNOSIS",
    "SUBSYSTEM_SUMMARY_USES_DIAGNOSTIC_ARTIFACT",
    "MULTI_SUBSYSTEM",
    "SCENE_ANALYSIS_COVERS_SUBSYSTEM_CONTEXT",
    "ENTITY_DRILLDOWN_SUPPORT_AVAILABLE",
    "DUPLICATE_DOMAIN_REMOVED",
    "MISSING_REQUIRED_INPUT",
    "UNKNOWN_EXPLICIT_ROUTE",
    "INVALID_INTENT_ROOT",
    "INVALID_INTENT_JSON",
    "INVALID_INTENT_INPUT",
    "INVALID_SCHEMA_VERSION",
    "INVALID_ACTION",
    "INVALID_DOMAIN",
    "INVALID_TARGET_TYPE",
    "INVALID_REQUESTED_OUTPUT",
    "INVALID_ACTION_DOMAIN_COMBINATION",
    "UNSUPPORTED_ROUTE",
)

VALID_REASON_CODES = set(REASON_CODES)

ROUTER_GUARDRAILS = {
    "decisionOnly": True,
    "mcpCalls": 0,
    "renderDocTraversal": False,
    "ueRescan": False,
    "sceneStateRead": False,
    "artifactRead": False,
    "llmRouteSelection": False,
    "futureStageRoutingDisabled": True,
}

ACTION_REASON = {
    ("analyze", "scene"): ("scene.full_analysis", "SCENE_FULL_ANALYSIS"),
    ("diagnose", "scene"): ("scene.full_analysis", "SCENE_FULL_ANALYSIS"),
    ("summarize", "scene"): ("scene.render_summary", "SCENE_RENDER_SUMMARY"),
    ("inspect", "actor"): ("entity.selected_actor", None),
    ("inspect", "material"): ("entity.material", None),
    ("snapshot", "scene"): ("scene.performance_snapshot", "PERFORMANCE_SNAPSHOT"),
    ("report", "scene"): ("scene.standard_report", "STANDARD_PERFORMANCE_REPORT"),
}


# ---------------------------------------------------------------------------
# Registry loading / validation (fatal on registry corruption only)
# ---------------------------------------------------------------------------

def load_registry(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def validate_registry(registry):
    """Fatal validation of the registry itself. Intent corruption never
    crashes the router; registry corruption does."""
    routes = registry.get("routes")
    if not isinstance(routes, list) or not routes:
        print("ERROR [REGISTRY_INVALID]: registry.routes is missing or empty")
        sys.exit(1)

    seen_ids = set()
    for index, route in enumerate(routes):
        label = "registry.routes[%d]" % index

        route_id = route.get("routeId")
        if not isinstance(route_id, str) or not route_id:
            print("ERROR [REGISTRY_INVALID]: %s.routeId missing/empty" % label)
            sys.exit(1)
        if route_id in seen_ids:
            print("ERROR [REGISTRY_INVALID]: duplicate routeId %r" % route_id)
            sys.exit(1)
        seen_ids.add(route_id)

        if not isinstance(route.get("enabled"), bool):
            print("ERROR [REGISTRY_INVALID]: %s.enabled is not bool" % label)
            sys.exit(1)

        if not isinstance(route.get("targetName"), str) or not route["targetName"]:
            print("ERROR [REGISTRY_INVALID]: %s.targetName missing/empty" % label)
            sys.exit(1)

        if route.get("routeType") not in VALID_ROUTE_TYPES:
            print("ERROR [REGISTRY_INVALID]: %s.routeType illegal %r"
                  % (label, route.get("routeType")))
            sys.exit(1)

        if route.get("domain") not in VALID_DOMAINS:
            print("ERROR [REGISTRY_INVALID]: %s.domain illegal %r"
                  % (label, route.get("domain")))
            sys.exit(1)

        for action in route.get("supportedActions", []):
            if action not in VALID_ACTIONS:
                print("ERROR [REGISTRY_INVALID]: %s.supportedActions illegal %r"
                      % (label, action))
                sys.exit(1)

        stage = route.get("stage")
        if not isinstance(stage, int) or not (1 <= stage <= MAX_CURRENT_STAGE):
            print("ERROR [REGISTRY_INVALID]: %s.stage %r outside 1..%d"
                  % (label, stage, MAX_CURRENT_STAGE))
            sys.exit(1)

        # requiredInputs is Router contract: a list of unique strings,
        # each an allowed Normalized Intent field path.
        required = route.get("requiredInputs", [])
        if not isinstance(required, list):
            print("ERROR [REGISTRY_INVALID_REQUIRED_INPUT]: %s.requiredInputs "
                  "is not a list" % label)
            sys.exit(1)
        for path in required:
            if not isinstance(path, str):
                print("ERROR [REGISTRY_INVALID_REQUIRED_INPUT]: %s.requiredInputs "
                      "contains non-string %r" % (label, path))
                sys.exit(1)
            if path not in ALLOWED_REQUIRED_INPUT_PATHS:
                print("ERROR [REGISTRY_INVALID_REQUIRED_INPUT]: %s.requiredInputs "
                      "contains unknown path %r" % (label, path))
                sys.exit(1)
        if len(set(required)) != len(required):
            print("ERROR [REGISTRY_INVALID_REQUIRED_INPUT]: %s.requiredInputs "
                  "contains duplicates" % label)
            sys.exit(1)

    # Core Route Matrix contract: every core route must exist, be
    # enabled, and support its required actions. Registry drift fails
    # at startup instead of silently routing against unsupported
    # actions. Extra routes are allowed (stage constraint applies).
    by_id = {r["routeId"]: r for r in routes}
    for route_id in CORE_ROUTE_IDS:
        route = by_id.get(route_id)
        if route is None:
            print("ERROR [REGISTRY_REQUIRED_ROUTE_MISSING]: core route %r "
                  "missing from registry" % route_id)
            sys.exit(1)
        if not route.get("enabled", False):
            print("ERROR [REGISTRY_REQUIRED_ROUTE_MISSING]: core route %r "
                  "is disabled" % route_id)
            sys.exit(1)
        supported = set(route.get("supportedActions", []))
        for action in CORE_ROUTE_ACTIONS[route_id]:
            if action not in supported:
                print("ERROR [REGISTRY_ROUTE_ACTION_MISMATCH]: core route %r "
                      "missing required action %r (supportedActions=%r)"
                      % (route_id, action,
                         sorted(route.get("supportedActions", []))))
                sys.exit(1)


def validate_target_existence(registry):
    """Checks the project for each registry target. Programmatically
    verifiable checks only; when a target exists the status stays
    'verified_from_project'. Nothing is ever 'assumed'."""
    statuses = {}
    for route in registry["routes"]:
        route_id = route["routeId"]
        route_type = route["routeType"]
        target_name = route["targetName"]
        target_path = route.get("targetPath", "")
        status = "verified_from_project"
        detail = ""

        if route_type == "skill":
            if not os.path.isfile(target_path):
                status = "missing"
                detail = "SKILL.md not found at %s" % target_path
            else:
                try:
                    with open(target_path, "r", encoding="utf-8-sig") as handle:
                        content = handle.read()
                    match = re.search(
                        r"^name:\s*(.+)$", content, re.MULTILINE)
                    if not match or match.group(1).strip() != target_name:
                        status = "missing"
                        detail = ("frontmatter name %r != targetName %r"
                                  % (match.group(1).strip() if match else None,
                                     target_name))
                except OSError as exc:
                    status = "missing"
                    detail = "cannot read %s: %s" % (target_path, exc)

        elif route_type == "tool":
            if not os.path.isfile(target_path):
                status = "missing"
                detail = "header not found at %s" % target_path
            else:
                try:
                    with open(target_path, "r", encoding="utf-8-sig") as handle:
                        content = handle.read()
                    if target_name not in content:
                        status = "missing"
                        detail = ("%s not declared in %s"
                                  % (target_name, target_path))
                except OSError as exc:
                    status = "missing"
                    detail = "cannot read %s: %s" % (target_path, exc)

        elif route_type in ("workflow", "artifact_workflow"):
            if not os.path.isfile(target_path):
                status = "missing"
                detail = "script not found at %s" % target_path

        else:
            status = "manual_verified"
            detail = "route type has no programmatic existence check"

        if status == "missing":
            print("ERROR [REGISTRY_TARGET_MISSING]: %s (%s): %s"
                  % (route_id, target_name, detail))
            sys.exit(1)

        statuses[route_id] = {
            "routeId": route_id,
            "targetName": target_name,
            "targetPath": target_path,
            "targetValidationStatus": status,
        }

    return statuses


# ---------------------------------------------------------------------------
# Intent normalization / validation (never fatal)
# ---------------------------------------------------------------------------

def normalize_intent(intent, reason_codes):
    """Deterministically validates and canonicalizes the input intent.
    Returns (normalized, error_reason_code). Input corruption is never
    fatal."""
    normalized = {
        "schemaVersion": intent.get("schemaVersion"),
        "action": intent.get("action"),
        "domains": [],
        "target": {
            "type": "none",
            "identifier": None,
        },
        "requestedOutput": intent.get("requestedOutput", "default"),
        "explicitRouteId": intent.get("explicitRouteId"),
    }

    if normalized["schemaVersion"] != 1:
        return normalized, "INVALID_SCHEMA_VERSION"

    if normalized["action"] not in VALID_ACTIONS:
        return normalized, "INVALID_ACTION"

    raw_domains = intent.get("domains")
    if not isinstance(raw_domains, list) or not all(
            isinstance(d, str) for d in raw_domains):
        return normalized, "INVALID_DOMAIN"

    seen = set()
    for domain in raw_domains:
        if domain not in VALID_DOMAINS:
            return normalized, "INVALID_DOMAIN"
        if domain in seen:
            if "DUPLICATE_DOMAIN_REMOVED" not in reason_codes:
                reason_codes.append("DUPLICATE_DOMAIN_REMOVED")
            continue
        seen.add(domain)

    # Canonical order; input order never affects route output order.
    normalized["domains"] = [
        d for d in DOMAIN_ORDER if d in seen
    ]

    target = intent.get("target")
    if target is None:
        target = {}
    if not isinstance(target, dict):
        return normalized, "INVALID_TARGET_TYPE"

    target_type = target.get("type", "none")
    if target_type not in VALID_TARGET_TYPES:
        return normalized, "INVALID_TARGET_TYPE"

    identifier = target.get("identifier")
    if identifier is not None and not isinstance(identifier, str):
        return normalized, "INVALID_TARGET_TYPE"

    normalized["target"] = {
        "type": target_type,
        "identifier": identifier,
    }

    requested = intent.get("requestedOutput", "default")
    if requested not in VALID_REQUESTED_OUTPUTS:
        return normalized, "INVALID_REQUESTED_OUTPUT"
    normalized["requestedOutput"] = requested

    explicit = intent.get("explicitRouteId")
    if explicit is not None and not isinstance(explicit, str):
        return normalized, "UNKNOWN_EXPLICIT_ROUTE"
    normalized["explicitRouteId"] = explicit

    return normalized, None


# ---------------------------------------------------------------------------
# Execution readiness (requiredInputs contract)
# ---------------------------------------------------------------------------

def get_intent_value(normalized_intent, path):
    """Resolves a Normalized Intent field path. Only ALLOWED_REQUIRED_
    INPUT_PATHS are valid (registry validation enforces this)."""
    if path == "target.identifier":
        target = normalized_intent.get("target") or {}
        return target.get("identifier")
    return None


def evaluate_execution_readiness(normalized_intent, executable_routes):
    """Readiness over autoExecute==true routes only. Supporting routes
    never block execution. Missing inputs are deduplicated and kept in
    deterministic (route iteration) order."""
    missing = []
    seen = set()
    for route in executable_routes:
        for path in route.get("requiredInputs", []):
            value = get_intent_value(normalized_intent, path)
            if value is None or (isinstance(value, str) and value == ""):
                if path not in seen:
                    seen.add(path)
                    missing.append(path)
    return (len(missing) == 0, missing)


# ---------------------------------------------------------------------------
# Route decision
# ---------------------------------------------------------------------------

def canonical_empty_intent():
    return {
        "schemaVersion": None,
        "action": None,
        "domains": [],
        "target": {
            "type": "none",
            "identifier": None,
        },
        "requestedOutput": "default",
        "explicitRouteId": None,
    }


def invalid_decision(reason_code, normalized=None):
    """Canonical invalid decision shape — the invalid path never
    produces a different schema."""
    return {
        "schemaVersion": 1,
        "routeStatus": "invalid",
        "normalizedIntent": normalized if normalized is not None
        else canonical_empty_intent(),
        "primaryRoute": None,
        "routes": [],
        "supportingRoutes": [],
        "executionReady": False,
        "missingInputs": [],
        "reasonCodes": [reason_code],
        "routerGuardrails": dict(ROUTER_GUARDRAILS),
    }


def make_route_objects(registry, route_ids, auto_execute, supporting=False):
    by_id = {r["routeId"]: r for r in registry["routes"]}
    out = []
    for route_id in route_ids:
        route = by_id.get(route_id)
        if route is None:
            # Controlled fatal: registry validation already guarantees
            # core routes exist; reaching here is an internal contract
            # violation, never a Python KeyError traceback.
            print("ERROR [REGISTRY_REQUIRED_ROUTE_MISSING]: route %r missing "
                  "from registry" % route_id)
            sys.exit(1)
        out.append({
            "routeId": route_id,
            "stage": route["stage"],
            "routeType": route["routeType"],
            "targetName": route["targetName"],
            "artifactFirst": route.get("artifactFirst", False),
            "defaultMcpPolicy": route.get("defaultMcpPolicy"),
            "autoExecute": auto_execute if not supporting else False,
            "requiredInputs": list(route.get("requiredInputs", [])),
        })
    return out


def finalize_success_decision(normalized, routes, supporting, reason_codes):
    """Every successful return path funnels through this helper: routes
    plus supporting routes become the decision, and readiness is
    computed from the executable (autoExecute==true) routes only."""
    executable = [r for r in routes if r.get("autoExecute")]
    ready, missing = evaluate_execution_readiness(
        normalized, executable)
    if missing and "MISSING_REQUIRED_INPUT" not in reason_codes:
        reason_codes.append("MISSING_REQUIRED_INPUT")
    route_status = "multi" if len(routes) > 1 else "single"
    return {
        "schemaVersion": 1,
        "routeStatus": route_status,
        "normalizedIntent": normalized,
        "primaryRoute": routes[0] if len(routes) == 1 else None,
        "routes": routes,
        "supportingRoutes": supporting,
        "executionReady": ready,
        "missingInputs": missing,
        "reasonCodes": reason_codes,
        "routerGuardrails": dict(ROUTER_GUARDRAILS),
    }


def decide(registry, intent):
    """Deterministic Normalized Intent -> Route Decision."""
    # Root type guard: non-object roots never crash.
    if not isinstance(intent, dict):
        return invalid_decision("INVALID_INTENT_ROOT")

    reason_codes = []
    normalized, error_code = normalize_intent(intent, reason_codes)

    if error_code is not None:
        if error_code not in reason_codes:
            reason_codes.append(error_code)
        if error_code == "UNKNOWN_EXPLICIT_ROUTE":
            decision = invalid_decision("UNKNOWN_EXPLICIT_ROUTE", normalized)
            decision["routeStatus"] = "unsupported"
            decision["reasonCodes"] = reason_codes
            return decision
        return invalid_decision(error_code, normalized)

    by_id = {r["routeId"]: r for r in registry["routes"]}

    def get_route(route_id):
        route = by_id.get(route_id)
        if route is None or not route.get("enabled", False):
            return None
        return route

    def unsupported_decision():
        return {
            "schemaVersion": 1,
            "routeStatus": "unsupported",
            "normalizedIntent": normalized,
            "primaryRoute": None,
            "routes": [],
            "supportingRoutes": [],
            "executionReady": False,
            "missingInputs": [],
            "reasonCodes": reason_codes,
            "routerGuardrails": dict(ROUTER_GUARDRAILS),
        }

    # ------------------------------------------------
    # Explicit route: highest priority, no fuzzy match.
    # Input requirements still apply (explicit selection
    # does not bypass requiredInputs).
    # ------------------------------------------------
    explicit = normalized.get("explicitRouteId")
    if explicit is not None:
        route = get_route(explicit)
        if route is None:
            reason_codes.append("UNKNOWN_EXPLICIT_ROUTE")
            return unsupported_decision()
        reason_codes.append("EXPLICIT_ROUTE_SELECTED")
        routes = make_route_objects(registry, [explicit], True)
        return finalize_success_decision(
            normalized, routes, [], reason_codes)

    action = normalized["action"]
    domains = normalized["domains"]
    target = normalized["target"]

    # ------------------------------------------------
    # snapshot / report: scene-level only. Empty domain
    # is legal here (implicit scene-level contract of
    # the action itself, not an injected guess).
    # ------------------------------------------------
    if action in ("snapshot", "report"):
        if not (len(domains) == 0 or domains == ["scene"]):
            reason_codes.append("INVALID_ACTION_DOMAIN_COMBINATION")
            return invalid_decision(
                "INVALID_ACTION_DOMAIN_COMBINATION", normalized)

        route_id, code = ACTION_REASON[(action, "scene")]
        reason_codes.append(code)
        routes = make_route_objects(registry, [route_id], True)
        return finalize_success_decision(
            normalized, routes, [], reason_codes)

    # ------------------------------------------------
    # analyze / diagnose / summarize / inspect need
    # at least one explicit domain (no implicit scene).
    # ------------------------------------------------
    if len(domains) == 0:
        reason_codes.append("INVALID_ACTION_DOMAIN_COMBINATION")
        return invalid_decision(
            "INVALID_ACTION_DOMAIN_COMBINATION", normalized)

    # ------------------------------------------------
    # inspect: actor / material only.
    # ------------------------------------------------
    if action == "inspect":
        if domains == ["actor"]:
            route_id = "entity.selected_actor"
        elif domains == ["material"]:
            route_id = "entity.material"
        else:
            reason_codes.append("UNSUPPORTED_ROUTE")
            return unsupported_decision()
        routes = make_route_objects(registry, [route_id], True)
        return finalize_success_decision(
            normalized, routes, [], reason_codes)

    # ------------------------------------------------
    # analyze / diagnose / summarize with domain(s).
    # ------------------------------------------------
    has_scene = "scene" in domains
    subsystem_domains = [d for d in SUBSYSTEM_DOMAINS if d in domains]
    other_domains = [d for d in domains
                     if d not in SUBSYSTEM_DOMAINS and d != "scene"]

    if other_domains:
        # diagnose/analyze/summarize on actor/material has no runtime
        # route (inspect tools are not diagnostic workflows).
        reason_codes.append("UNSUPPORTED_ROUTE")
        return unsupported_decision()

    if action == "summarize" and not has_scene:
        # Subsystem summarize has no standalone summary route; it uses
        # the diagnostic artifact route.
        route_ids = [SUBSYSTEM_ROUTE_BY_DOMAIN[d] for d in subsystem_domains]
        reason_codes.append("SUBSYSTEM_SUMMARY_USES_DIAGNOSTIC_ARTIFACT")
    elif has_scene:
        # scene + subsystems: the scene route is primary; subsystem
        # routes become non-executing supporting context. summarize
        # uses the scene render summary route (matrix C).
        if action == "summarize":
            reason_codes.append("SCENE_RENDER_SUMMARY")
            primary_id = "scene.render_summary"
        else:
            reason_codes.append("SCENE_FULL_ANALYSIS")
            primary_id = "scene.full_analysis"
        supporting_route_ids = [SUBSYSTEM_ROUTE_BY_DOMAIN[d]
                                for d in subsystem_domains]
        supporting = make_route_objects(
            registry, supporting_route_ids, False, supporting=True)
        if supporting_route_ids:
            reason_codes.append(
                "SCENE_ANALYSIS_COVERS_SUBSYSTEM_CONTEXT")
        primary_routes = make_route_objects(
            registry, [primary_id], True)
        target_support = build_target_supporting(
            registry, target, reason_codes)
        return finalize_success_decision(
            normalized, primary_routes,
            supporting + target_support, reason_codes)
    else:
        # Pure subsystem diagnostic.
        route_ids = [SUBSYSTEM_ROUTE_BY_DOMAIN[d] for d in subsystem_domains]
        if len(route_ids) == 1:
            reason_codes.append("SUBSYSTEM_DIAGNOSIS")
        else:
            reason_codes.append("MULTI_SUBSYSTEM")

    routes = make_route_objects(registry, route_ids, True)
    supporting = build_target_supporting(registry, target, reason_codes)

    return finalize_success_decision(
        normalized, routes, supporting, reason_codes)


def build_target_supporting(registry, target, reason_codes):
    """Drill-down target becomes a supporting (non-executing) route. It
    never overrides the subsystem domain. target.type 'actor' has no
    matching tool (GetSelectedActorRenderInfo reads editor selection,
    not an identifier) so it produces no supporting route."""
    if target.get("type") == "selected_actor":
        reason_codes.append("ENTITY_DRILLDOWN_SUPPORT_AVAILABLE")
        return make_route_objects(
            registry, ["entity.selected_actor"], False, supporting=True)
    if target.get("type") == "material":
        reason_codes.append("ENTITY_DRILLDOWN_SUPPORT_AVAILABLE")
        return make_route_objects(
            registry, ["entity.material"], False, supporting=True)
    return []


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load_intent_file(path):
    """Non-fatal intent loading. Returns (intent, None) on success or
    (None, reason_code). Registry errors stay fatal; intent file errors
    never raise a traceback."""
    if not os.path.isfile(path):
        return None, "INVALID_INTENT_INPUT"
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return json.load(handle), None
    except (ValueError, UnicodeDecodeError, OSError):
        # ValueError covers json.JSONDecodeError (a subclass).
        return None, "INVALID_INTENT_JSON"


def default_paths():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    tools = os.path.join(root, "Tools", "TAAgent")
    saved = os.path.join(root, "Saved", "TAAgent")
    return {
        "registry": os.path.join(tools, "performance_route_registry.json"),
        "output": os.path.join(saved, "intent_route.json"),
    }


def main():
    defaults = default_paths()
    parser = argparse.ArgumentParser(
        description="Deterministic Intent Router Core: Normalized Intent "
                    "JSON -> Route Decision. Decision-only; no MCP, no "
                    "scene state, no artifacts, no LLM route selection. "
                    "Natural language is NOT accepted (that is 12.2).")
    parser.add_argument("--intent", required=True,
                        help="Path to the Normalized Intent JSON "
                             "(schemaVersion 1).")
    parser.add_argument("--registry", default=defaults["registry"],
                        help="Path to performance_route_registry.json. "
                             "Default: %s" % defaults["registry"])
    parser.add_argument("--output", default=defaults["output"],
                        help="Output path for intent_route.json. "
                             "Default: %s" % defaults["output"])
    args = parser.parse_args()

    # Registry corruption stays fatal.
    registry = load_registry(args.registry)
    validate_registry(registry)
    validate_target_existence(registry)

    # Intent input corruption never crashes.
    intent, intent_error = load_intent_file(args.intent)
    if intent_error is not None:
        decision = invalid_decision(intent_error)
    elif not isinstance(intent, dict):
        decision = invalid_decision("INVALID_INTENT_ROOT")
    else:
        decision = decide(registry, intent)

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as handle:
        # Fixed key insertion order, indent=2, ensure_ascii=False:
        # byte-stable for identical input + registry.
        json.dump(decision, handle, ensure_ascii=False, indent=2)
        handle.write("\n")

    print("routeStatus: %s" % decision["routeStatus"])
    print("routes: %s" % [r["routeId"] for r in decision["routes"]])
    print("supportingRoutes: %s"
          % [r["routeId"] for r in decision["supportingRoutes"]])
    print("reasonCodes: %s" % decision["reasonCodes"])
    print("output: %s" % args.output)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    main()
