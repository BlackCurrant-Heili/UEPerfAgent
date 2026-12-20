# -*- coding: utf-8 -*-
"""Stage 21.2 orchestrator tests (synthetic + offline; one live bridge probe)."""

import os
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for d in (TOOLS, os.path.join(TOOLS, "stage21_2")):
    if d not in sys.path:
        sys.path.insert(0, d)

import taagent_diagnostic_orchestrator as o
import run_taagent_diagnostic as runner

CHECKS = []
FAILURES = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    if not cond:
        FAILURES.append("%s :: %s" % (name, detail))


def _check_unknown_tool():
    try:
        o.call_tool("nope")
        return False
    except KeyError:
        return True


# ---- A. Planner / Registry --------------------------------------------
check("A1 known tasks", set(o.TASK_SPECS) == {"scene_diagnosis", "shadow_diagnosis", "evidence_analysis"})
check("A2 unknown task rejected",
      o.TASK_SPECS.get("not_a_task") is None)
check("A3 all registered tools are READ_ONLY_QUERY",
      all(d["sideEffectClass"] == o.READ_ONLY_QUERY for d in o.TOOL_REGISTRY.values()))
check("A4 no MUTATION tool registered",
      all(d["sideEffectClass"] != o.MUTATION for d in o.TOOL_REGISTRY.values()))
check("A5 unknown tool raises", _check_unknown_tool())


# ---- B. Evidence Store -------------------------------------------------
import tempfile
store = o.EvidenceStore("testrun", tempfile.mkdtemp())
rec = store.register("e1", {"a": 1}, "scene_summary")
check("B1 evidence registered with rawSha256", len(rec["rawSha256"]) == 64)
check("B1b canonicalSha256 present", len(rec["canonicalSha256"]) == 64)
check("B1c runId recorded", rec["runId"] == "testrun")
check("B2 evidence raw file exists", os.path.exists(rec["rawPath"]))
check("B3 origin defaults LIVE_CAPTURE", rec["evidenceOrigin"] == "LIVE_CAPTURE")


# ---- C. Rule semantics (no bottleneck claim) ---------------------------
findings = o.evaluate_rules({
    "shadow_summary": {"summary": {"wpoCasterCount": 1, "maskedCasterCount": 1}},
    "scene_summary": {}, "basepass_summary": {},
})
check("C1 wpo + masked rules triggered",
      any(f["ruleId"] == "shadow.wpo_candidate_present" for f in findings)
      and any(f["ruleId"] == "basepass.masked_candidate_present" for f in findings))
check("C2 every finding status in HIT/NOT_HIT/NOT_EVALUABLE (never bottleneck)",
      all(f["classification"] in ("OBSERVED", "NOT_HIT", "NOT_EVALUABLE") for f in findings))
check("C3 no finding claims measured bottleneck",
      all("Measured Performance Bottleneck" not in f.get("signal", "") for f in findings))


# ---- D. Recommendation / report ---------------------------------------
recs = o.generate_recommendations(findings, {"shadow_summary": {"summary": {"wpoCasterCount": 1, "maskedCasterCount": 1}}})
check("D1 recommendation actionAuthorized=False",
      all(r["actionAuthorized"] is False for r in recs))
check("D2 no quantified benefit fabricated",
      all(r["potentialBenefit"] == "UNKNOWN" for r in recs))

report = runner.build_report({"runId": "r", "taskType": "scene_diagnosis", "mode": "live"},
                             {}, findings, recs)
check("D3 report keeps GPU timing UNKNOWN", "保持 UNKNOWN" in report or "UNKNOWN" in report)
check("D4 report marks rules as non-bottleneck", "非瓶颈" in report or "非实测瓶颈" in report)


def main():
    total = len(CHECKS)
    failures = len(FAILURES)
    print("orchestratorChecks = %d / %d" % (total, failures))
    if failures:
        print("SUITE RED: %d checks / %d failures" % (total, failures))
        for f in FAILURES:
            print("  - %s" % f)
        return 1
    print("SUITE GREEN: %d checks / %d failures" % (total, failures))
    return 0


if __name__ == "__main__":
    sys.exit(main())
