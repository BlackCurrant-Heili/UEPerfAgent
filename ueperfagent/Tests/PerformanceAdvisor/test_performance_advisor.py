"""Stage21.6/21.7 — tests for the quantitative advisor + recommendations.

Real assertions: frame-scope distinction, credible-compliance gating, conditional
(CPU vs GPU) bottleneck, no hardcoded scene facts, no object-level attribution.
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import performance_advisor as pa


def _fake_pass_analysis(gpu_frame=9.295, representative=True):
    return {
        "quality": {"gpuFrameTimeMedianMs": gpu_frame, "derivedFps": 105.7,
                    "representative": representative},
        "keyPassFamilies": [
            {"family": "TemporalSuperResolution", "peakPerFrameInclMs": 2.863, "peakTimer": "TemporalSuperResolution"},
            {"family": "PostProcessing", "peakPerFrameInclMs": 1.980, "peakTimer": "PostProcessing"},
            {"family": "SingleLayerWater", "peakPerFrameInclMs": 1.595, "peakTimer": "SingleLayerWaterDepthPrepass"},
            {"family": "Lumen", "peakPerFrameInclMs": 1.162, "peakTimer": "DiffuseIndirectAndAO"},
            {"family": "Nanite", "peakPerFrameInclMs": 0.0002, "peakTimer": "Nanite::DrawGeometry"},
        ],
    }


def _fake_csv(frame=9.295, game=7.8, render=9.9, gpu=7.9):
    return {
        "FrameTime": {"count": 100, "median": frame},
        "GameThreadTime": {"count": 100, "median": game},
        "RenderThreadTime": {"count": 100, "median": render},
        "GPUTime": {"count": 100, "median": gpu},
    }


class BudgetScopeTests(unittest.TestCase):
    def test_full_frame_scope(self):
        b = pa.diagnose_budget(_fake_csv(), _fake_pass_analysis(), 60.0)
        self.assertEqual(b["frameScope"], "full_frame")
        self.assertTrue(b["complianceCredible"])
        self.assertEqual(b["complianceStatus"], "within_budget")

    def test_gpu_only_scope_compliance_unknown(self):
        # No CSV FrameTime -> full-frame compliance is UNKNOWN, only GPU budget judgeable.
        b = pa.diagnose_budget(None, _fake_pass_analysis(), 60.0)
        self.assertEqual(b["frameScope"], "gpu_only")
        self.assertFalse(b["complianceCredible"])
        self.assertEqual(b["complianceStatus"], "unknown")
        self.assertIn("full_frame_compliance_unknown_gpu_only", b["categories"]["unknown"])

    def test_missing_frametime_gpu_only(self):
        csv = _fake_csv()
        del csv["FrameTime"]
        b = pa.diagnose_budget(csv, _fake_pass_analysis(), 60.0)
        self.assertEqual(b["frameScope"], "gpu_only")
        self.assertEqual(b["complianceStatus"], "unknown")


class ComplianceValidityTests(unittest.TestCase):
    def test_csv_throttled_no_compliance(self):
        # A throttled CSV (FrameTime median >= 50ms) is NOT representative => no
        # credible full-frame compliance, even if the Insights flag is True.
        csv = _fake_csv(frame=333.0)
        b = pa.diagnose_budget(csv, _fake_pass_analysis(representative=True), 60.0)
        self.assertEqual(b["complianceStatus"], "unknown")
        self.assertIn("csv_not_representative", b["categories"]["unknown"])

    def test_missing_csv_frame_no_compliance(self):
        csv = _fake_csv(frame=9.295)
        del csv["FrameTime"]
        b = pa.diagnose_budget(csv, _fake_pass_analysis(), 60.0)
        self.assertEqual(b["complianceStatus"], "unknown")
        # no FrameTime -> gpu_only scope -> full-frame compliance unknown
        self.assertIn("full_frame_compliance_unknown_gpu_only", b["categories"]["unknown"])

    def test_insights_not_representative_flag_recorded(self):
        # Insights non-representative is recorded separately; it does NOT force
        # full-frame UNKNOWN when the CSV itself is representative.
        b = pa.diagnose_budget(_fake_csv(frame=9.295), _fake_pass_analysis(representative=False), 60.0)
        self.assertEqual(b["complianceStatus"], "within_budget")
        self.assertIn("insights_not_representative", b["categories"]["unknown"])

    def test_invalid_target_fps(self):
        # bool is a subclass of int in Python and must be rejected explicitly.
        for bad in (0, -1, float("inf"), float("nan"), None, True, False):
            b = pa.diagnose_budget(_fake_csv(), _fake_pass_analysis(), bad)
            self.assertEqual(b["complianceStatus"], "unknown", "target %r" % bad)
            self.assertIn("invalid_target_fps", b["categories"]["unknown"])

    def test_nonfinite_frame_rejected(self):
        csv = _fake_csv(frame=float("nan"))
        b = pa.diagnose_budget(csv, _fake_pass_analysis(), 60.0)
        self.assertEqual(b["complianceStatus"], "unknown")


class BottleneckTests(unittest.TestCase):
    def test_cpu_bound_no_gpu_pass_hypothesis(self):
        # Over budget but CPU (RenderThread 9.9) > GPU (5.0) => CPU-bound, no GPU pass.
        pa_ = _fake_pass_analysis(gpu_frame=5.0)
        b = pa.diagnose_budget(_fake_csv(frame=11.0, render=9.9, gpu=5.0), pa_, 120.0)
        self.assertEqual(b["complianceStatus"], "over_budget")
        self.assertEqual(b["categories"]["bottleneckHypothesis"], [])
        self.assertIn("CPU-bound", b["bottleneckReason"])

    def test_gpu_bound_tsr_hypothesis(self):
        # GPU (12.0) is the binding constraint > CPU => conditional GPU pass hypothesis.
        pa_ = _fake_pass_analysis(gpu_frame=12.0)
        b = pa.diagnose_budget(_fake_csv(frame=13.0, game=3.0, render=4.0, gpu=12.0), pa_, 120.0)
        self.assertEqual(b["categories"]["bottleneckHypothesis"][0]["family"], "TemporalSuperResolution")

    def test_verified_bottleneck_never_autofilled(self):
        b = pa.diagnose_budget(_fake_csv(), _fake_pass_analysis(gpu_frame=12.0), 120.0)
        self.assertEqual(b["categories"]["verifiedBottleneck"], [])


class BudgetSystemTests(unittest.TestCase):
    def test_no_config_all_unknown(self):
        res = pa.diagnose_budgets(None, _fake_csv(), _fake_pass_analysis())
        self.assertTrue(all(r["compliance"] == "unknown" for r in res))
        self.assertTrue(all(r["reason"] == "no_budget_config" for r in res))

    def test_bool_target_rejected(self):
        cfg = {"budgets": [{"dimension": "frame", "target": True}]}
        res = pa.diagnose_budgets(cfg, _fake_csv(), _fake_pass_analysis())
        frame = next(r for r in res if r["dimension"] == "frame")
        self.assertEqual(frame["compliance"], "unknown")
        self.assertEqual(frame["reason"], "no_budget_config")

    def test_within_and_over_budget(self):
        within = pa.diagnose_budgets({"budgets": [{"dimension": "frame", "target": 16.67}]},
                                     _fake_csv(), _fake_pass_analysis())
        self.assertEqual(next(r for r in within if r["dimension"] == "frame")["compliance"], "within_budget")
        over = pa.diagnose_budgets({"budgets": [{"dimension": "frame", "target": 8.0}]},
                                   _fake_csv(), _fake_pass_analysis())
        self.assertEqual(next(r for r in over if r["dimension"] == "frame")["compliance"], "over_budget")

    def test_no_evidence_unknown(self):
        res = pa.diagnose_budgets({"budgets": [{"dimension": "memory", "target": 2048}]},
                                  _fake_csv(), _fake_pass_analysis())
        mem = next(r for r in res if r["dimension"] == "memory")
        self.assertEqual(mem["compliance"], "unknown")
        self.assertEqual(mem["reason"], "no_evidence")

    def test_draw_call_and_triangle_from_csv(self):
        csv = _fake_csv()
        csv["RHI/DrawCalls"] = {"count": 100, "median": 253.0}
        csv["RHI/PrimitivesDrawn"] = {"count": 100, "median": 5048734.0}
        cfg = {"budgets": [{"dimension": "draw_call", "target": 500},
                           {"dimension": "triangle", "target": 6000000}]}
        res = pa.diagnose_budgets(cfg, csv, _fake_pass_analysis())
        dc = next(r for r in res if r["dimension"] == "draw_call")
        self.assertEqual(dc["compliance"], "within_budget")
        self.assertEqual(dc["current"], 253.0)
        tri = next(r for r in res if r["dimension"] == "triangle")
        self.assertEqual(tri["current"], 5048734.0)

    def test_config_provenance_recorded(self):
        cfg = {"budgets": [{"dimension": "frame", "target": 16.67,
                            "applicablePlatform": "PC", "applicableScene": "/Game/Levels/0828",
                            "configSource": "user_specified"}]}
        res = pa.diagnose_budgets(cfg, _fake_csv(), _fake_pass_analysis())
        frame = next(r for r in res if r["dimension"] == "frame")
        self.assertEqual(frame["applicablePlatform"], "PC")
        self.assertEqual(frame["applicableScene"], "/Game/Levels/0828")

    def test_scene_mismatch_unknown(self):
        cfg = {"budgets": [{"dimension": "frame", "target": 16.67,
                            "applicableScene": "/Game/Levels/OTHER"}]}
        scene = {"scene_summary": {"levelPackage": "/Game/Levels/0828"}}
        res = pa.diagnose_budgets(cfg, _fake_csv(), _fake_pass_analysis(), scene)
        frame = next(r for r in res if r["dimension"] == "frame")
        self.assertEqual(frame["compliance"], "unknown")
        self.assertEqual(frame["reason"], "scene_mismatch")

    def test_unit_mismatch_unknown(self):
        cfg = {"budgets": [{"dimension": "frame", "target": 16.67, "unit": "seconds"}]}
        res = pa.diagnose_budgets(cfg, _fake_csv(), _fake_pass_analysis())
        frame = next(r for r in res if r["dimension"] == "frame")
        self.assertEqual(frame["compliance"], "unknown")
        self.assertEqual(frame["reason"], "unit_mismatch")

    def test_throttled_csv_no_credible_budget(self):
        cfg = {"budgets": [{"dimension": "frame", "target": 16.67}]}
        res = pa.diagnose_budgets(cfg, _fake_csv(frame=333.0), _fake_pass_analysis())
        frame = next(r for r in res if r["dimension"] == "frame")
        self.assertEqual(frame["compliance"], "unknown")
        self.assertEqual(frame["reason"], "csv_not_representative")

    def test_triangle_is_primitive_counter_not_triangle(self):
        # RHI/PrimitivesDrawn must be reported as a primitive counter, not
        # "exact triangle count".
        self.assertIn("counter", pa.BUDGET_DIMENSIONS["triangle"]["name"].lower())
        self.assertIn("not an exact triangle count", pa.BUDGET_DIMENSIONS["triangle"]["note"].lower())


class RecommendationTests(unittest.TestCase):
    def test_seven_fields_present(self):
        recs = pa.generate_recommendations(_fake_pass_analysis(), {}, 60.0)
        required = ("investigationTarget", "evidenceReference", "principle",
                    "candidateMeasures", "visualQualityRisk",
                    "missingEvidence", "recommendedExperiment", "classification")
        for r in recs:
            for k in required:
                self.assertIn(k, r)

    def test_priority_ordered_by_cost(self):
        recs = pa.generate_recommendations(_fake_pass_analysis(), {}, 60.0)
        costs = [r["priority"] for r in recs]
        self.assertEqual(costs, sorted(costs))
        self.assertEqual(recs[0]["investigationTarget"].split(" ")[0], "TemporalSuperResolution")

    def test_nanite_not_recommended(self):
        recs = pa.generate_recommendations(_fake_pass_analysis(), {}, 60.0)
        families = [r["investigationTarget"].split(" ")[0] for r in recs]
        self.assertNotIn("Nanite", families)

    def test_no_hardcoded_scene_numbers_in_kb(self):
        # The knowledge base must not carry 0828-specific literals.
        import json
        kb_text = json.dumps(pa.RECOMMENDATION_KB, ensure_ascii=False)
        for hardcoded in ("2.49M", "3 个阴影", "16 个组件", "2 个 DrawGeometry", "0828"):
            self.assertNotIn(hardcoded, kb_text)

    def test_cross_scene_facts_injected_not_hardcoded(self):
        # A DIFFERENT scene (e.g. 5 lights, 0 WPO) must flow into sceneFacts,
        # not be hardcoded.
        other_scene = {
            "shadow_summary": {"summary": {"shadowCastingLightCount": 5, "wpoCasterCount": 0}},
            "basepass_summary": {"summary": {"meshComponentCount": 99, "nonNaniteConfiguredComponentCount": 99}},
        }
        recs = pa.generate_recommendations(_fake_pass_analysis(), other_scene, 60.0)
        facts = recs[0]["sceneFacts"]
        self.assertEqual(facts["shadowCastingLightCount"], 5)
        self.assertEqual(facts["wpoCasterCount"], 0)
        self.assertEqual(facts["meshComponentCount"], 99)

    def test_no_object_attribution(self):
        recs = pa.generate_recommendations(_fake_pass_analysis(), {}, 60.0)
        joined = " ".join(r["investigationTarget"] for r in recs)
        for word in ("OceanPlane", "Actor", "Mesh_"):
            self.assertNotIn(word, joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
