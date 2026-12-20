"""Stage21.5 — tests for the unified diagnostic orchestrator.

Real assertions (no tautologies): evidence-artifact field mapping, the frozen
rule engine call, SHA verification (incl. relocation + tampering), editor-state
restore, and report classification.
"""
import json
import os
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
_STAGE21_2 = os.path.join(_TOOLS, "stage21_2")
sys.path.insert(0, _TOOLS)
sys.path.insert(0, _STAGE21_2)

import taagent_diagnostic_orchestrator as o


class EvidenceArtifactTests(unittest.TestCase):
    def test_field_paths_mapped(self):
        tmp = tempfile.mkdtemp()
        evidence = {
            "shadow_summary": {
                "summary": {"wpoCasterCount": 1, "maskedCasterCount": 1},
                "casterCandidates": {"wpoCasters": None},
            },
            "basepass_summary": {
                "summary": {"maskedComponentCount": 2},
                "sceneStateAlignment": {"alignmentStatus": "same_level_scene_state_unverified"},
            },
            "gpu_pass_analysis": {"quality": {"representative": True}},
        }
        o.build_evidence_artifacts(evidence, tmp)
        shadow = json.load(open(os.path.join(tmp, "shadow_report.json"), encoding="utf-8"))
        basepass = json.load(open(os.path.join(tmp, "basepass_report.json"), encoding="utf-8"))
        perf = json.load(open(os.path.join(tmp, "performance_report.json"), encoding="utf-8"))
        # wpoCasters synthesized non-empty from wpoCasterCount>0
        self.assertEqual(shadow["casters"]["candidateBuckets"]["wpoCasters"], ["<wpo-caster>"])
        self.assertEqual(basepass["uePopulation"]["materialFeaturePopulations"]["masked"], 2)
        self.assertEqual(basepass["sceneStateAlignment"]["alignmentStatus"], "same_level_scene_state_unverified")
        self.assertTrue(perf["status"]["gpuTimingAvailable"])
        self.assertFalse(perf["status"]["directObjectAttributionAllowed"])

    def test_no_wpo_casters_empty_bucket(self):
        tmp = tempfile.mkdtemp()
        evidence = {
            "shadow_summary": {"summary": {"wpoCasterCount": 0}, "casterCandidates": {}},
            "basepass_summary": {"summary": {"maskedComponentCount": 0}},
        }
        o.build_evidence_artifacts(evidence, tmp)
        shadow = json.load(open(os.path.join(tmp, "shadow_report.json"), encoding="utf-8"))
        self.assertEqual(shadow["casters"]["candidateBuckets"]["wpoCasters"], [])


class FrozenRuleEngineTests(unittest.TestCase):
    def test_real_frozen_engine_call(self):
        tmp = tempfile.mkdtemp()
        # No evidence artifacts -> rules evaluate (three-valued), never crash.
        trace = o.evaluate_rules_frozen(tmp)
        self.assertEqual(trace.get("reportType"), "rule_evaluation_trace")
        self.assertIn("evaluations", trace)
        self.assertEqual(len(trace["evaluations"]), 5)  # registry has 5 rules
        # With no evidence, each rule is unknown or not_triggered, never invalid.
        statuses = {e["ruleStatus"] for e in trace["evaluations"]}
        self.assertNotIn("invalid", statuses)

    def test_frozen_engine_triggers_wpo(self):
        tmp = tempfile.mkdtemp()
        evidence = {
            "shadow_summary": {"summary": {"wpoCasterCount": 1}, "casterCandidates": {"wpoCasters": [{"name": "X"}]}},
            "basepass_summary": {"summary": {"maskedComponentCount": 3},
                                 "sceneStateAlignment": {"alignmentStatus": "same_level_scene_state_unverified"}},
            "gpu_pass_analysis": {"quality": {}},
        }
        o.build_evidence_artifacts(evidence, tmp)
        trace = o.evaluate_rules_frozen(tmp)
        by_id = {e["ruleId"]: e for e in trace["evaluations"]}
        self.assertEqual(by_id["shadow.wpo_candidate_present"]["ruleStatus"], "triggered")
        self.assertEqual(by_id["basepass.masked_candidate_present"]["ruleStatus"], "triggered")
        self.assertEqual(by_id["renderdoc.gpu_timing_missing"]["ruleStatus"], "not_triggered")
        self.assertEqual(by_id["renderdoc.object_attribution_missing"]["ruleStatus"], "triggered")


class ShaVerificationTests(unittest.TestCase):
    def test_tampering_detected(self):
        base = tempfile.mkdtemp()
        store = o.EvidenceStore("run_x", base)
        result = {"a": 1, "b": "c"}
        rec = store.register("ev", result, "tool")
        # tamper the file on disk
        with open(rec["rawPath"], "a", encoding="utf-8") as f:
            f.write("tamper")
        ok, mismatches = o.verify_evidence_shas([rec], run_dir=store.run_dir)
        self.assertFalse(ok)
        self.assertEqual(mismatches[0]["evidenceId"], "ev")

    def test_clean_verification_passes(self):
        base = tempfile.mkdtemp()
        store = o.EvidenceStore("run_x", base)
        rec = store.register("ev", {"a": 1}, "tool")
        ok, mismatches = o.verify_evidence_shas([rec], run_dir=store.run_dir)
        self.assertTrue(ok, mismatches)

    def test_relocated_run_dir_verified(self):
        # After relocating the run dir, basename resolution must still verify
        # the copied files (not the original absolute rawPath).
        base = tempfile.mkdtemp()
        store = o.EvidenceStore("run_x", base)
        store.register("ev", {"a": 1}, "tool")
        relocated = os.path.join(base, "moved")
        import shutil
        shutil.move(store.run_dir, relocated)
        # records still carry the ORIGINAL absolute rawPath; verify resolves by
        # basename against the relocated dir.
        ok, mismatches = o.verify_evidence_shas(store.records, run_dir=relocated)
        self.assertTrue(ok, mismatches)


class EditorStateGuardTests(unittest.TestCase):
    def test_restore_on_exception(self):
        calls = []
        state = {"realtime": True, "throttle": '{"bThrottleCPUWhenNotForeground": true, "bAllowSlateThrottling": true}'}

        def fake_bridge(toolset, tool, args=None):
            calls.append((toolset, tool, args))
            if tool == "GetViewportRenderState":
                return {"bRealtime": state["realtime"], "bSuccess": True}
            if tool == "GetSectionPropertyValues":
                return state["throttle"]
            if tool == "SetViewportRealtime":
                state["realtime"] = args.get("bRealtime")
                return {"bSuccess": True, "bCurrentRealtime": args.get("bRealtime")}
            if tool == "SetSectionProperties":
                state["throttle"] = args.get("propertiesJson")
                return True
            return None

        with self.assertRaises(RuntimeError):
            with o.EditorStateGuard(bridge_call=fake_bridge):
                raise RuntimeError("boom")
        # after the exception, the guard must have restored realtime + throttle
        self.assertIn(("TAAgentTools.TAProfilingToolset", "SetViewportRealtime", {"bRealtime": True}), calls)
        self.assertTrue(any(t == "SetSectionProperties" for _, t, _ in calls))


class ReportClassificationTests(unittest.TestCase):
    def test_classification_mapping(self):
        from run_taagent_diagnostic import build_unified_report
        summary = {"runId": "r", "mode": "live", "overallStatus": "complete"}
        evidence = {
            "scene_summary": {"levelPackage": "/Game/Levels/0828", "rHI": "D3D12"},
            "shadow_summary": {"summary": {"shadowCasterComponentCount": 1, "wpoCasterCount": 1, "maskedCasterCount": 1}},
            "basepass_summary": {"summary": {"meshComponentCount": 16, "nonNaniteConfiguredComponentCount": 16, "visibleComponentCount": 4}},
            "gpu_pass_analysis": {"quality": {"representative": True, "frameCount": 1643, "gpuFrameTimeMedianMs": 9.3, "derivedFps": 105.7},
                                  "keyPassFamilies": [{"family": "TSR", "peakPerFrameInclMs": 2.86}]},
            "rule_evaluation": {"evaluations": [
                {"ruleId": "shadow.wpo_candidate_present", "ruleStatus": "triggered"},
                {"ruleId": "renderdoc.object_attribution_missing", "ruleStatus": "triggered"},
            ]},
        }
        report = build_unified_report(summary, evidence)
        self.assertIn("OBSERVED", report)
        self.assertIn("MEASURED", report)
        self.assertIn("UNKNOWN", report)
        self.assertIn("/Game/Levels/0828", report)
        self.assertIn("2.86", report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
