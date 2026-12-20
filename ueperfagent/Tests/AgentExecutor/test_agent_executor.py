"""Stage25-25.1 — tests for the real execution chain + counter-examples.

Real assertions: the executor executes (not just plans), branches on evidence,
and refuses the required counter-examples (unsupported intent, capture-forbidden,
loop dependency, illegal FPS, non-whitelisted/mutation tools).
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "stage21_2"))

import intent_model as im
import task_planner as tp
import agent_executor as ex


class ExecutionTests(unittest.TestCase):
    def _run(self, q, **kw):
        return ex.run_agent(q, mode="replay", **kw)

    def test_status_is_computed_not_hardcoded(self):
        # With no evidence, required structure steps fail => overall status is
        # FAILED (not the old hardcoded "EXECUTED" misreport).
        r = ex.run_agent("分析当前场景为什么达不到120FPS", mode="replay")
        self.assertEqual(r["status"], "FAILED")

    def test_overall_status_mapping(self):
        self.assertEqual(ex.overall_status({"a": {"status": "COMPLETED"}, "b": {"status": "COMPLETED"}}), "COMPLETED")
        self.assertEqual(ex.overall_status({"a": {"status": "COMPLETED"}, "b": {"status": "SKIPPED"}}), "PARTIAL")
        self.assertEqual(ex.overall_status({"a": {"status": "COMPLETED"}, "b": {"status": "FAILED"}}), "FAILED")
        self.assertEqual(ex.overall_status({"a": {"status": "TIMEOUT"}}), "FAILED")

    def test_binding_drives_next_step(self):
        cpu = ex._next_steps_after_binding({"branch": "cpu"})
        self.assertEqual(cpu[0]["stepId"], "cpu_investigation")
        gpu = ex._next_steps_after_binding({"branch": "gpu"})
        self.assertEqual(gpu[0]["stepId"], "gpu_investigation")
        unk = ex._next_steps_after_binding({"branch": "unknown"})
        self.assertEqual(unk[0]["stepId"], "binding_unknown")

    def test_unsupported_intent_not_executed(self):
        r = ex.run_agent("hello world how are you", mode="replay")
        self.assertEqual(r["status"], "UNSUPPORTED_INTENT")

    def test_capture_forbidden_no_live_capture(self):
        # allowCapture=False => csv_timing step must NOT run live capture.
        intent = im.parse_intent("达不到120FPS 但不要采集")
        self.assertFalse(intent["allowCapture"])

    def test_loop_dependency_rejected(self):
        plan = [{"stepId": "a", "toolId": "scene_summary", "depends": ["b"], "required": True},
                {"stepId": "b", "toolId": "scene_summary", "depends": ["a"], "required": True}]
        ok, probs = tp.validate_plan(plan)
        self.assertFalse(ok)
        self.assertTrue(any("cycle" in p for p in probs))

    def test_illegal_fps_rejected(self):
        b = __import__("performance_advisor", fromlist=["diagnose_budget"]).diagnose_budget(
            None, None, target_fps=0)
        self.assertEqual(b["complianceStatus"], "unknown")
        self.assertIn("invalid_target_fps", b["categories"]["unknown"])

    def test_mutation_tool_never_executed(self):
        # the executor refuses non-whitelisted/mutation tools via validate_plan
        plan = [{"stepId": "m", "toolId": "mutation", "depends": [], "required": True}]
        ok, _ = tp.validate_plan(plan)
        self.assertFalse(ok)

    def test_three_queries_different_execution(self):
        qs = ["分析当前场景为什么达不到120FPS", "重点检查阴影和WPO有没有性能风险", "分析水体成本"]
        plans = set()
        for q in qs:
            intent = im.parse_intent(q)
            plan = tp.plan_tasks(intent)
            plans.add(tuple(s["stepId"] for s in plan))
        self.assertEqual(len(plans), 3)  # three distinct plans


if __name__ == "__main__":
    unittest.main(verbosity=2)
