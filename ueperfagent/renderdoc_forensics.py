"""Stage22-T3/T4 — RenderDoc deep forensics + object correlation.

Reuses the Stage13 RenderDoc strategy/budget/drilldown concepts and the
renderdoc-mcp structured evidence wire format (draw/pipeline/shader/resource),
but does NOT re-implement the Stage13 plan builders.

The evidence classification distinguishes (from the roadmap):
  STRUCTURAL_RISK / MEASURED_HIGH_COST / CANDIDATE_OBJECT /
  VERIFIED_OBJECT_MAPPING / BOTTLENECK_HYPOTHESIS / VERIFIED_ROOT_CAUSE /
  UNKNOWN.

Honest blocker (recorded, not worked around):
  The renderdoc-mcp draw list carries NO draw name and NO actor/component/
  mesh/material tag (verified 2026-12-20: 61 draws, all `name=""`; shader entry
  points are generic UE names like "Main" / "GammaAlphaOnlyMain"). Therefore a
  Draw -> UE object mapping cannot be derived from the current capture without
  adding UE-side draw-name instrumentation (a minimal C++ change requiring an
  editor rebuild/restart). Until then object-level attribution stays UNKNOWN and
  is never fabricated from name similarity / triangle count / pass total.
"""
from __future__ import annotations

import json
import os

# ---------------------------------------------------------------------------
# Evidence classification
# ---------------------------------------------------------------------------

CLASSIFICATION = (
    "STRUCTURAL_RISK",          # scene structure fact (e.g. WPO+Masked caster)
    "MEASURED_HIGH_COST",       # real GPU/Pass timing cost above budget fraction
    "CANDIDATE_OBJECT",         # a candidate for object-level investigation (not proven)
    "VERIFIED_OBJECT_MAPPING",  # draw/resource proven to map to a specific object
    "MEASURED_OBJECT_DRAW_COST",# a measured per-draw GPU cost attributed to ONE object
    "SHARED_COST",              # a draw/dispatch cost shared by MULTIPLE objects
    "BOTTLENECK_HYPOTHESIS",    # conditional bottleneck (CPU/GPU binding)
    "VERIFIED_ROOT_CAUSE",      # proven via controlled experiment (not achievable read-only)
    "UNKNOWN",                  # missing evidence
)


# ---------------------------------------------------------------------------
# RenderDoc drill-down plan (budget -> high-cost pass -> targeted investigation)
# ---------------------------------------------------------------------------

# The Stage13 operation sequence (renderdoc_operation_registry.json operationIds
# mapped to the real renderdoc-mcp tool names) used for a targeted drill-down.
DRILLDOWN_OPERATIONS = (
    "op.pass_list",        # list_passes
    "op.pass_statistics",  # get_pass_statistics
    "op.draw_list",        # list_draws
    "op.pipeline_state",   # get_pipeline_state
    "op.shader_disasm",    # get_shader
    "op.bindings",         # get_bindings
    "op.resource_list",    # list_resources
)

def build_drilldown_plan(pass_analysis, budget_config=None, max_targets=4):
    """Build a RenderDoc drill-down PLAN from the GPU pass cost ranking.

    This produces a PLAN only; it does NOT execute the RenderDoc investigation
    and must never be treated as an automatic forensics completion. Each target
    carries a budget (from config, never fabricated), the Stage13 operation
    sequence (from renderdoc_operation_registry.json), a stop condition, and an
    explicit note that object mapping is UNKNOWN without draw-name tagging.
    """
    families = (pass_analysis or {}).get("keyPassFamilies") or []
    ordered = sorted(families, key=lambda f: -(f.get("peakPerFrameInclMs") or 0))
    plan = []
    for fam in ordered[:max_targets]:
        cost = fam.get("peakPerFrameInclMs")
        if cost is None or cost <= 0:
            continue
        plan.append({
            "passFamily": fam.get("family"),
            "measuredCostMs": cost,
            "peakTimer": fam.get("peakTimer"),
            "budget": None,  # no budget config -> no fabricated threshold
            "operationSequence": DRILLDOWN_OPERATIONS,
            "stopCondition": (
                "drill only after draw-name tagging is available; until then "
                "draw-level pass mapping is UNKNOWN"),
            "objectMapping": "UNKNOWN",
        })
    return {
        "reportType": "taagent_renderdoc_drilldown_plan",
        "investigationExecuted": False,
        "note": "PLAN ONLY: RenderDoc investigation is not executed by this module; "
                "execution requires driving the renderdoc-mcp tools per the "
                "operationSequence and recording structured evidence.",
        "targets": plan,
        "budgetConfigured": bool(budget_config),
        "blocker": (
            "renderdoc-mcp draws are unnamed; pass/object mapping requires "
            "UE-side draw-name instrumentation (minimal C++ change + rebuild)"),
    }


# ---------------------------------------------------------------------------
# Structured evidence (from renderdoc-mcp wire results)
# ---------------------------------------------------------------------------

def build_structured_evidence(draw_list, pipeline_states, capture_info):
    """Normalize renderdoc-mcp results into structured Draw/Pipeline/Shader/
    Resource evidence. Names are preserved as-is (empty stays empty, never
    synthesized)."""
    draws = []
    for d in (draw_list or {}).get("draws", []) if isinstance(draw_list, dict) else (draw_list or []):
        draws.append({
            "eventId": d.get("eventId"),
            "name": d.get("name") or "",
            "flags": d.get("flags"),
            "numIndices": d.get("numIndices"),
            "numInstances": d.get("numInstances"),
            "outputs": d.get("outputs") or [],
        })
    return {
        "reportType": "taagent_renderdoc_structured_evidence",
        "capture": {
            "api": (capture_info or {}).get("api"),
            "totalEvents": (capture_info or {}).get("totalEvents"),
            "totalDraws": (capture_info or {}).get("totalDraws"),
        },
        "draws": draws,
        "pipelineStates": pipeline_states or [],
        "drawNameAvailable": any(d.get("name") for d in draws),
        "objectMapping": "UNKNOWN" if not any(d.get("name") for d in draws) else "PARTIAL",
    }


# ---------------------------------------------------------------------------
# Object correlation classification
# ---------------------------------------------------------------------------

def classify_object(draw_name, object_id=None, relationship_verified=False,
                    lineage_sha256=None):
    """Classify a draw/object against the roadmap taxonomy.

    VERIFIED_OBJECT_MAPPING requires a verifiable object ID AND a verified
    draw<->object relationship AND evidence lineage (SHA). A draw name plus two
    boolean tags is NOT sufficient (it is only a weak signal, never a proof).
    Without an object ID the maximum is CANDIDATE_OBJECT (or UNKNOWN when there
    is no signal at all).
    """
    if not object_id:
        return "CANDIDATE_OBJECT" if draw_name else "UNKNOWN"
    if object_id and relationship_verified and lineage_sha256:
        return "VERIFIED_OBJECT_MAPPING"
    return "CANDIDATE_OBJECT"


if __name__ == "__main__":
    import argparse
    import sys
    p = argparse.ArgumentParser()
    p.add_argument("--pass-analysis", required=True)
    p.add_argument("--output", default=None)
    args = p.parse_args()
    with open(args.pass_analysis, encoding="utf-8") as f:
        pa = json.load(f)
    plan = build_drilldown_plan(pa)
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            json.dump(plan, f, ensure_ascii=False, indent=2)
    for t in plan["targets"]:
        print("  %-24s %.3f ms -> objectMapping=%s" % (t["passFamily"], t["measuredCostMs"], t["objectMapping"]))
    print("blocker:", plan["blocker"])
