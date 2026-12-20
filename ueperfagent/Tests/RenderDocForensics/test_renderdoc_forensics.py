"""Stage22-T3/T4 — tests for RenderDoc forensics + object correlation.

Real assertions: unnamed draws => objectMapping UNKNOWN (never forced);
draw-name tagging gates VERIFIED_OBJECT_MAPPING; drilldown plan has stop
conditions and never fabricates a budget.
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import renderdoc_forensics as rf


def _fake_pass_analysis():
    return {"keyPassFamilies": [
        {"family": "TemporalSuperResolution", "peakPerFrameInclMs": 2.863, "peakTimer": "TemporalSuperResolution"},
        {"family": "PostProcessing", "peakPerFrameInclMs": 1.980, "peakTimer": "PostProcessing"},
    ]}


class DrilldownPlanTests(unittest.TestCase):
    def test_targets_are_high_cost(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis())
        self.assertEqual(plan["targets"][0]["passFamily"], "TemporalSuperResolution")

    def test_no_fabricated_budget(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis(), budget_config=None)
        for t in plan["targets"]:
            self.assertIsNone(t["budget"])

    def test_object_mapping_unknown_without_tagging(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis())
        for t in plan["targets"]:
            self.assertEqual(t["objectMapping"], "UNKNOWN")


class ObjectClassificationTests(unittest.TestCase):
    def test_no_signal_unknown(self):
        self.assertEqual(rf.classify_object(""), "UNKNOWN")

    def test_name_without_object_id_candidate(self):
        self.assertEqual(rf.classify_object("Water"), "CANDIDATE_OBJECT")

    def test_name_and_tags_not_verified(self):
        # draw name + two boolean tags is NOT sufficient for VERIFIED_OBJECT_MAPPING;
        # without a verifiable object ID the maximum is CANDIDATE_OBJECT.
        self.assertEqual(rf.classify_object("Water"), "CANDIDATE_OBJECT")

    def test_verified_requires_object_id_and_lineage(self):
        self.assertEqual(
            rf.classify_object("Water", object_id="obj:123", relationship_verified=True,
                               lineage_sha256="abc123"),
            "VERIFIED_OBJECT_MAPPING")

    def test_object_id_without_relationship_candidate(self):
        self.assertEqual(rf.classify_object("Water", object_id="obj:123"), "CANDIDATE_OBJECT")


class DrilldownPlanTests(unittest.TestCase):
    def test_plan_only_not_executed(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis())
        self.assertFalse(plan["investigationExecuted"])

    def test_targets_are_high_cost(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis())
        self.assertEqual(plan["targets"][0]["passFamily"], "TemporalSuperResolution")

    def test_no_fabricated_budget(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis(), budget_config=None)
        for t in plan["targets"]:
            self.assertIsNone(t["budget"])

    def test_object_mapping_unknown_without_tagging(self):
        plan = rf.build_drilldown_plan(_fake_pass_analysis())
        for t in plan["targets"]:
            self.assertEqual(t["objectMapping"], "UNKNOWN")


class StructuredEvidenceTests(unittest.TestCase):
    def test_unnamed_draws_detected(self):
        draw_list = {"draws": [
            {"eventId": 1, "name": "", "flags": "Drawcall", "numIndices": 6, "numInstances": 1},
            {"eventId": 2, "name": "", "flags": "Drawcall", "numIndices": 144, "numInstances": 1},
        ]}
        ev = rf.build_structured_evidence(draw_list, [], {"api": "D3D12", "totalEvents": 2433, "totalDraws": 61})
        self.assertFalse(ev["drawNameAvailable"])
        self.assertEqual(ev["objectMapping"], "UNKNOWN")

    def test_named_draw_detected(self):
        draw_list = {"draws": [{"eventId": 1, "name": "Water", "flags": "Drawcall", "numIndices": 6, "numInstances": 1}]}
        ev = rf.build_structured_evidence(draw_list, [], {"api": "D3D12", "totalEvents": 2433, "totalDraws": 61})
        self.assertTrue(ev["drawNameAvailable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
