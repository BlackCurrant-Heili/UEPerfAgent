# -*- coding: utf-8 -*-
"""Stage27.0 — regression tests for the two directed fixes.

T0.1 (dynamic investigation dispatch chain):
  - _next_steps_after_binding must emit toolId=None so _execute_step routes on
    stepId to _cpu_investigation / _gpu_investigation;
  - CPU branch must derive from the ALREADY-CAPTURED CSV evidence (no re-capture);
  - GPU branch must prefer THIS run's latest gpu_pass_analysis (not stale);
  - CPU / GPU / UNKNOWN all dispatch through the REAL executor (execute_plan /
    _execute_step), not just direct calls to the leaf functions.

T0.2 (evidence manifest replay):
  - a normal live run's derived report artifacts (shadow_report / basepass_report
    / performance_report) are REGISTERED in the manifest (evidenceClass=report)
    so a normal replay is not rejected as "unregistered_file";
  - raw SHA strictness is unchanged (tampered report still detected);
  - replay does NOT overwrite historical evidence;
  - directory migration still verifies with report files present.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
_STAGE21_2 = os.path.join(_TOOLS, "stage21_2")
for _d in (_TOOLS, _STAGE21_2):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import agent_executor as ex                  # noqa: E402
import taagent_diagnostic_orchestrator as o  # noqa: E402
import run_taagent_diagnostic as rtd         # noqa: E402


# ---------------------------------------------------------------------------
# T0.1 — dynamic investigation dispatch chain
# ---------------------------------------------------------------------------

class DynamicDispatchTests(unittest.TestCase):
    def test_next_steps_use_toolid_none(self):
        """The inserted investigation steps MUST carry toolId=None so the
        stepId dispatch in _execute_step is reached (the reported bug was that
        cpu_investigation re-captured CSV and gpu_investigation used stale
        evidence because the inserted toolIds bypassed that dispatch)."""
        cpu = ex._next_steps_after_binding({"branch": "cpu"})
        self.assertEqual(cpu[0]["stepId"], "cpu_investigation")
        self.assertIsNone(cpu[0]["toolId"])
        gpu = ex._next_steps_after_binding({"branch": "gpu"})
        self.assertEqual(gpu[0]["stepId"], "gpu_investigation")
        self.assertIsNone(gpu[0]["toolId"])
        unk = ex._next_steps_after_binding({"branch": "unknown"})
        self.assertEqual(unk[0]["stepId"], "binding_unknown")
        self.assertIsNone(unk[0]["toolId"])

    def _exec_branch(self, branch):
        orig = ex._binding_decision
        try:
            ex._binding_decision = lambda evidence, intent: {"stepId": "binding_decision", "branch": branch}
            plan = [{"stepId": "binding_decision", "toolId": None,
                     "depends": [], "required": True}]
            return ex.execute_plan(plan, {"userGoal": "t"}, mode="replay")
        finally:
            ex._binding_decision = orig

    def test_executor_dispatches_cpu_no_recapture(self):
        results, evidence = self._exec_branch("cpu")
        self.assertIn("cpu_investigation", results)
        self.assertEqual(results["cpu_investigation"]["status"], "COMPLETED")
        res = results["cpu_investigation"]["result"]
        # derived from already-captured CSV evidence, NOT a csv_timing re-capture
        # (a capture result would carry attemptId / csvPath, never source=csv_derived).
        self.assertEqual(res["source"], "csv_derived")
        self.assertNotIn("csvPath", res)
        self.assertNotIn("attemptId", res)

    def test_executor_dispatches_gpu_branch(self):
        results, evidence = self._exec_branch("gpu")
        self.assertIn("gpu_investigation", results)
        self.assertEqual(results["gpu_investigation"]["status"], "COMPLETED")
        # with no gpu_pass_analysis evidence the target is UNKNOWN (None), never
        # a fabricated pass.
        self.assertIsNone(results["gpu_investigation"]["result"]["investigationTarget"])

    def test_executor_dispatches_unknown_branch(self):
        results, evidence = self._exec_branch("unknown")
        self.assertIn("binding_unknown", results)
        self.assertEqual(results["binding_unknown"]["status"], "COMPLETED")
        self.assertEqual(results["binding_unknown"]["result"]["note"], "UNKNOWN binding")
        # neither cpu nor gpu investigation should have been inserted
        self.assertNotIn("cpu_investigation", results)
        self.assertNotIn("gpu_investigation", results)

    def test_gpu_investigation_prefers_latest_evidence(self):
        """Through _execute_step (the real dispatcher), the gpu_investigation
        stepId must prefer evidence['gpu_pass_analysis'] (this run's latest)
        over the possibly-stale file-loaded pass_analysis param."""
        step = {"stepId": "gpu_investigation", "toolId": None,
                "depends": [], "required": False}
        latest = {"keyPassFamilies": [{"family": "PostProcessing", "peakPerFrameInclMs": 2.0}]}
        stale = {"keyPassFamilies": [{"family": "StalePass", "peakPerFrameInclMs": 99.0}]}
        ctx = ex.ExecutionContext()
        r = ex._execute_step(step, {"userGoal": "t"}, "replay", None,
                             {"gpu_pass_analysis": latest}, stale, None, None, ctx)
        self.assertEqual(r["investigationTarget"], "PostProcessing")

    def test_cpu_investigation_reuses_same_source_csv(self):
        """_cpu_investigation derives the dominant thread from the SAME-source
        CSV timing that frame_budget already carried (threadTimingMedianMs)."""
        r = ex._cpu_investigation({"frame_budget": {
            "threadTimingMedianMs": {"GameThreadTime": 9.0, "RenderThreadTime": 5.0}}})
        self.assertEqual(r["source"], "csv_derived")
        self.assertEqual(r["dominantThread"], "GameThread")


# ---------------------------------------------------------------------------
# T0.2 — evidence manifest replay
# ---------------------------------------------------------------------------

_FAKE_STRUCTURE = {
    "bSuccess": True,
    "levelPackage": "/Game/Levels/T27",
    "rHI": "D3D12",
    "summary": {
        "wpoCasterCount": 0, "maskedCasterCount": 0,
        "shadowCasterComponentCount": 0, "meshComponentCount": 1,
        "nonNaniteConfiguredComponentCount": 1,
        "naniteConfiguredComponentCount": 0,
    },
    "context": {},
}


class EvidenceManifestReplayTests(unittest.TestCase):
    def _run_live(self, base):
        """Drive run_full_diagnosis in live mode with a stubbed bridge call so
        the REAL registration + manifest + rule-engine path is exercised."""
        orig_call = o.call_tool
        o.call_tool = lambda sid: dict(_FAKE_STRUCTURE)
        try:
            return o.run_full_diagnosis("live", base)
        finally:
            o.call_tool = orig_call

    def test_live_run_registers_derived_reports(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        self.assertEqual(res["exitCode"], 0, res.get("summary"))
        classes = {r["evidenceId"]: r["evidenceClass"] for r in res["store"].records}
        self.assertEqual(classes.get("scene_summary"), "raw")
        self.assertEqual(classes.get("gpu_pass_analysis", None), None)  # no trace
        self.assertEqual(classes.get("shadow_report"), "report")
        self.assertEqual(classes.get("basepass_report"), "report")
        self.assertEqual(classes.get("performance_report"), "report")

    def test_normal_live_then_replay_clean(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        run_dir = res["store"].run_dir
        # replay must succeed: the derived report files are registered, so
        # verify_evidence_shas no longer rejects them as unregistered.
        rp = rtd.replay_full_diagnosis(run_dir)
        self.assertEqual(rp["exitCode"], 0, rp.get("summary"))

    def test_replay_does_not_overwrite_historical_evidence(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        run_dir = res["store"].run_dir
        before = {}
        for name in ("shadow_report.json", "basepass_report.json", "performance_report.json"):
            with open(os.path.join(run_dir, name), "rb") as f:
                before[name] = hashlib.sha256(f.read()).hexdigest()
        rp = rtd.replay_full_diagnosis(run_dir)
        self.assertEqual(rp["exitCode"], 0)
        for name, sha in before.items():
            with open(os.path.join(run_dir, name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), sha,
                                 "%s was overwritten by replay" % name)

    def test_tampered_report_rejected(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        run_dir = res["store"].run_dir
        with open(os.path.join(run_dir, "shadow_report.json"), "a", encoding="utf-8") as f:
            f.write("tamper")
        rp = rtd.replay_full_diagnosis(run_dir)
        self.assertEqual(rp["exitCode"], 2)
        self.assertIn("shaMismatches", rp["summary"])

    def test_missing_report_rejected(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        run_dir = res["store"].run_dir
        os.remove(os.path.join(run_dir, "basepass_report.json"))
        rp = rtd.replay_full_diagnosis(run_dir)
        self.assertEqual(rp["exitCode"], 2)
        self.assertTrue(any(m.get("problem") == "missing_file"
                            for m in rp["summary"].get("shaMismatches", [])))

    def test_directory_migration_with_reports(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        run_dir = res["store"].run_dir
        relocated = os.path.join(base, "moved")
        shutil.move(run_dir, relocated)
        # records still carry the ORIGINAL absolute rawPath; verify resolves by
        # basename against the relocated dir (including the report files).
        ok, mismatches = o.verify_evidence_shas(res["store"].records, run_dir=relocated)
        self.assertTrue(ok, mismatches)

    def test_unregistered_report_still_rejected(self):
        """Confirms the ORIGINAL bug: a run whose derived report files were NOT
        registered is rejected (guarding against stale/injected evidence)."""
        d = tempfile.mkdtemp()
        store = o.EvidenceStore("run_x", d)
        rec = store.register("scene_summary", {"a": 1}, "scene_summary")
        o.build_evidence_artifacts(
            {"shadow_summary": {"summary": {"wpoCasterCount": 0}, "casterCandidates": {}},
             "basepass_summary": {"summary": {"maskedComponentCount": 0}}},
            store.run_dir)
        # report files written but NOT registered -> rejected as unregistered.
        ok, mismatches = o.verify_evidence_shas(store.records, run_dir=store.run_dir)
        self.assertFalse(ok)
        self.assertTrue(any(m.get("problem") == "unregistered_file" for m in mismatches))

    def test_report_class_registered_but_still_sha_checked(self):
        base = tempfile.mkdtemp()
        res = self._run_live(base)
        store = res["store"]
        report_rec = next(r for r in store.records if r["evidenceId"] == "shadow_report")
        self.assertEqual(report_rec["evidenceClass"], "report")
        # tampering the report file changes its rawSha256 -> verification fails
        with open(report_rec["rawPath"], "a", encoding="utf-8") as f:
            f.write("x")
        ok, mismatches = o.verify_evidence_shas(store.records, run_dir=store.run_dir)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
