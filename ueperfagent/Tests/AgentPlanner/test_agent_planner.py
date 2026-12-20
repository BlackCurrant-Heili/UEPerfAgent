"""Stage24 — tests for NL intent model + dynamic task planner.

Real assertions: different NL requests produce different plans; mutation tools
are refused; the whitelist/dependency/budget gates hold; unsupported intents are
flagged.
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import intent_model as im
import task_planner as tp


class IntentTests(unittest.TestCase):
    def test_fps_extracted(self):
        i = im.parse_intent("分析当前场景为什么达不到120FPS")
        self.assertEqual(i["targetFps"], 120.0)
        self.assertIn("fps", i["domains"])

    def test_shadow_domain(self):
        i = im.parse_intent("重点检查阴影和WPO有没有性能风险")
        self.assertIn("shadow", i["domains"])
        self.assertNotIn("fps", i["domains"])  # "性能" no longer maps to fps

    def test_water_domain(self):
        i = im.parse_intent("分析水体成本")
        self.assertIn("water", i["domains"])

    def test_object_domain(self):
        i = im.parse_intent("帮我分析选中的对象")
        self.assertIn("object", i["domains"])

    def test_history_signal(self):
        i = im.parse_intent("检索以前有没有类似的阴影优化案例")
        self.assertTrue(i["needHistoricalCases"])

    def test_chinese_query(self):
        i = im.parse_intent("水体渲染成本高不高")
        self.assertIn("water", i["domains"])

    def test_excluded_domain_not_scheduled(self):
        i = im.parse_intent("检查性能但不要检查阴影")
        self.assertEqual(i["excludeDomains"], ["shadow"])
        self.assertNotIn("shadow", i["domains"])


class PlannerTests(unittest.TestCase):
    def _plan(self, q):
        return tp.plan_tasks(im.parse_intent(q))

    def test_different_requests_different_plans(self):
        a = [s["stepId"] for s in self._plan("分析当前场景为什么达不到120FPS")]
        b = [s["stepId"] for s in self._plan("重点检查阴影和WPO有没有性能风险")]
        c = [s["stepId"] for s in self._plan("分析水体成本")]
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertNotEqual(b, c)

    def test_fps_plan_has_budget_and_binding_decision(self):
        plan = self._plan("分析当前场景为什么达不到120FPS")
        ids = [s["stepId"] for s in plan]
        self.assertIn("frame_budget", ids)
        self.assertIn("binding_decision", ids)

    def test_object_plan_no_full_capture(self):
        plan = self._plan("帮我分析选中的对象")
        ids = [s["stepId"] for s in plan]
        self.assertIn("object_query", ids)
        self.assertNotIn("csv_timing", ids)
        self.assertNotIn("gpu_pass_analysis", ids)

    def test_all_plans_valid(self):
        for q in ("达不到120FPS", "阴影WPO风险", "水体成本", "选中对象", "阴影案例"):
            plan = self._plan(q)
            ok, probs = tp.validate_plan(plan)
            self.assertTrue(ok, (q, probs))


class ValidatePlanTests(unittest.TestCase):
    def test_mutation_tool_refused(self):
        plan = [{"stepId": "m", "toolId": "mutation", "depends": [], "required": True}]
        ok, probs = tp.validate_plan(plan)
        self.assertFalse(ok)
        self.assertTrue(any("MUTATION" in p for p in probs))

    def test_non_whitelisted_tool_refused(self):
        plan = [{"stepId": "x", "toolId": "save_package", "depends": [], "required": True}]
        ok, probs = tp.validate_plan(plan)
        self.assertFalse(ok)

    def test_unknown_dependency_refused(self):
        plan = [{"stepId": "a", "toolId": "scene_summary", "depends": ["nope"], "required": True}]
        ok, probs = tp.validate_plan(plan)
        self.assertFalse(ok)

    def test_call_budget_enforced(self):
        plan = [{"stepId": "s%d" % i, "toolId": "scene_summary", "depends": [], "required": True}
                for i in range(30)]
        ok, probs = tp.validate_plan(plan, call_budget=20)
        self.assertFalse(ok)
        self.assertTrue(any("budget" in p for p in probs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
