"""Stage25 — unified natural-language diagnostic entry (executes, not just plans).

    python run_agent.py --query "分析当前场景为什么达不到120FPS"

Flow: NL -> intent (intent_model) -> dynamic plan (task_planner) -> REAL
execution (agent_executor.execute_plan) -> evidence-driven branch -> case
retrieval -> report. This entry DELEGATES to agent_executor and does NOT merely
print step names.

Read-only only: no Mutation, no SavePackage, no Rollback.
"""
import argparse
import json
import os
import sys

_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _DIR)
sys.path.insert(0, os.path.join(_DIR, "stage21_2"))

import agent_executor as executor

_DEFAULT_CASES = os.path.join(_DIR, "..", "..", "Saved", "TAAgent", "v2", "stage_23", "cases")


def run(query, mode="replay", evidence_dir=None, csv_path=None,
        pass_analysis_path=None, cases_dir=_DEFAULT_CASES):
    """Execute the NL query end-to-end (delegates to agent_executor)."""
    return executor.run_agent(
        query, mode=mode, evidence_dir=evidence_dir, csv_path=csv_path,
        pass_analysis_path=pass_analysis_path, cases_dir=cases_dir)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(description="TAAgent Stage25 NL diagnostic entry (executes)")
    p.add_argument("--query", required=True)
    p.add_argument("--mode", default="replay", choices=["live", "replay"])
    p.add_argument("--evidence-dir", default=None)
    p.add_argument("--csv", default=None)
    p.add_argument("--pass-analysis", default=None)
    p.add_argument("--cases-dir", default=_DEFAULT_CASES)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    result = run(args.query, mode=args.mode, evidence_dir=args.evidence_dir,
                 csv_path=args.csv, pass_analysis_path=args.pass_analysis,
                 cases_dir=args.cases_dir)
    # Consistent exit-code mapping for BOTH JSON and normal modes.
    status = result.get("status")
    code = 0 if status == "COMPLETED" else 1 if status == "PARTIAL" else 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code

    print("查询: %s" % result.get("query"))
    print("状态: %s" % status)
    if status in ("UNSUPPORTED_INTENT", "PLAN_INVALID"):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    print("执行序列: %s" % " -> ".join(result.get("plan", [])))
    print("各步骤结果: %s" % json.dumps(result.get("results", {}), ensure_ascii=False))
    if result.get("binding"):
        print("证据分支: %s" % result["binding"])
    if result.get("caseHits"):
        print("历史案例: %s" % ", ".join(c["caseId"] for c in result["caseHits"]))
    return code


if __name__ == "__main__":
    sys.exit(main())
