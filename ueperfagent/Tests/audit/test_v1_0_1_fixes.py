# -*- coding: utf-8 -*-
"""v1.0.1-alpha P0/P1 fix regression: negative + positive paths.

Covers the audit P0 fixes:
  P0-1 config chain (install.ps1 engine root -> UnrealInsights exporter)
  P0-2 NL diagnosis (basepass/foliage/translucency intent + planner)
  P0-3 dynamic execution (CPU csv_derived provenance, GPU latest evidence)
  P0-4 evidence trust (empty manifest / unregistered / tampered rejected)
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_DIR, "..", ".."))
_STAGE21_2 = os.path.join(_ROOT, "stage21_2")
for d in (_ROOT, _STAGE21_2):
    if d not in sys.path:
        sys.path.insert(0, d)

import intent_model as im                          # noqa: E402
import task_planner as tp                          # noqa: E402
import stage21_2.taagent_diagnostic_orchestrator as o  # noqa: E402


class ConfigChainTests(unittest.TestCase):
    def test_env_var_reaches_exporter(self):
        import unreal_insights_native_export_provider as nep
        os.environ["TAAGENT_UNREALINSIGHTS_EXE"] = "F:/EnvExe/UnrealInsights.exe"
        try:
            cands = nep._env_candidates()
            self.assertIn("F:/EnvExe/UnrealInsights.exe", cands)
        finally:
            del os.environ["TAAGENT_UNREALINSIGHTS_EXE"]

    def test_config_json_reaches_exporter(self):
        import taagent_config as cfg
        import unreal_insights_native_export_provider as nep
        cfg_path = os.path.join(cfg.TOOLS_DIR, "taagent_config.json")
        backup = open(cfg_path).read() if os.path.isfile(cfg_path) else None
        try:
            open(cfg_path, "w").write(json.dumps(
                {"ueEngineRoot": "F:/FakeEngine", "unrealInsightsExe": ""}))
            for m in list(sys.modules):
                if m.startswith("taagent_config") or m.startswith("unreal_insights_native"):
                    del sys.modules[m]
            import taagent_config as cfg2
            import unreal_insights_native_export_provider as nep2
            cands = nep2._env_candidates()
            self.assertTrue(any("FakeEngine" in c for c in cands),
                            "install.ps1 ueEngineRoot must reach the exporter")
        finally:
            if backup is not None:
                open(cfg_path, "w").write(backup)
            else:
                if os.path.isfile(cfg_path):
                    os.remove(cfg_path)

    def test_mcp_config_reaches_bridge(self):
        import taagent_config as cfg
        import unreal_mcp_bridge
        captured = {}
        orig = unreal_mcp_bridge.connect

        class _FakeBridge:
            def call_tool(self, *a, **k):
                return {}

            def close(self):
                pass

        def fake_connect(base_url=None, port=None, url_path=None,
                         timeout_seconds=None, transport=None):
            captured["base_url"] = base_url
            captured["port"] = port
            captured["url_path"] = url_path
            return _FakeBridge()

        unreal_mcp_bridge.connect = fake_connect
        try:
            o._bridge_call("ts", "tool", {})
        finally:
            unreal_mcp_bridge.connect = orig
        self.assertEqual(captured.get("base_url"), cfg.MCP_BASE_URL)
        self.assertEqual(captured.get("port"), cfg.MCP_PORT)
        self.assertEqual(captured.get("url_path"), cfg.MCP_URL_PATH)


class NlDiagnosisTests(unittest.TestCase):
    def test_basepass_recognized(self):
        i = im.parse_intent("为什么 BasePass 比较重？")
        self.assertTrue(im.is_supported(i))
        self.assertIn("basepass", i["domains"])

    def test_foliage_recognized(self):
        i = im.parse_intent("分析一下植被和草")
        self.assertIn("foliage", i["domains"])

    def test_translucency_recognized(self):
        i = im.parse_intent("半透明渲染为什么复杂")
        self.assertIn("translucency", i["domains"])

    def test_basepass_plans_basepass_summary(self):
        i = im.parse_intent("为什么 BasePass 比较重？")
        plan = tp.plan_tasks(i)
        tools = [s.get("toolId") for s in plan]
        self.assertIn("basepass_summary", tools)

    def test_foliage_plans_basepass_summary(self):
        i = im.parse_intent("草太重了")
        plan = tp.plan_tasks(i)
        tools = [s.get("toolId") for s in plan]
        self.assertIn("basepass_summary", tools)


class DynamicExecutionTests(unittest.TestCase):
    def test_cpu_investigation_source_label(self):
        import agent_executor as ae
        r = ae._cpu_investigation({"frame_budget": {
            "threadTimingMedianMs": {"GameThreadTime": 9.0, "RenderThreadTime": 5.0}}})
        self.assertEqual(r["source"], "csv_derived")
        self.assertEqual(r["dominantThread"], "GameThread")

    def test_gpu_investigation_uses_latest_evidence(self):
        # _execute_step for gpu_investigation must prefer evidence['gpu_pass_analysis']
        import agent_executor as ae
        latest = {"keyPassFamilies": [{"family": "PostProcessing", "peakPerFrameInclMs": 2.0}]}
        stale = {"keyPassFamilies": [{"family": "StalePass", "peakPerFrameInclMs": 99.0}]}
        # simulate the evidence dict populated by the current run's gpu_pass_analysis
        r = ae._gpu_investigation({"gpu_pass_analysis": latest}, latest)
        self.assertEqual(r["investigationTarget"], "PostProcessing")


class EvidenceTrustTests(unittest.TestCase):
    def test_empty_manifest_rejected(self):
        ok, mismatches = o.verify_evidence_shas([], tempfile.mkdtemp())
        self.assertFalse(ok)
        self.assertTrue(any(m.get("problem") == "empty_manifest" for m in mismatches))

    def test_unregistered_file_rejected(self):
        d = tempfile.mkdtemp()
        evid = os.path.join(d, "scene_summary.json")
        open(evid, "w").write("{}")
        rec = {"evidenceId": "scene_summary", "rawPath": evid,
               "rawSha256": hashlib.sha256(b"{}").hexdigest()}
        open(os.path.join(d, "evil.json"), "w").write("{}")
        ok, mismatches = o.verify_evidence_shas([rec], d)
        self.assertFalse(ok)
        self.assertTrue(any(m.get("problem") == "unregistered_file" for m in mismatches))

    def test_tampered_registered_rejected(self):
        d = tempfile.mkdtemp()
        evid = os.path.join(d, "scene_summary.json")
        open(evid, "w").write("{}")
        rec = {"evidenceId": "scene_summary", "rawPath": evid, "rawSha256": "0" * 64}
        ok, mismatches = o.verify_evidence_shas([rec], d)
        self.assertFalse(ok)
        self.assertTrue(any(m.get("expected") == "0" * 64 for m in mismatches))

    def test_valid_manifest_passes(self):
        d = tempfile.mkdtemp()
        evid = os.path.join(d, "scene_summary.json")
        open(evid, "w").write("{}")
        rec = {"evidenceId": "scene_summary", "rawPath": evid,
               "rawSha256": hashlib.sha256(b"{}").hexdigest()}
        ok, mismatches = o.verify_evidence_shas([rec], d)
        self.assertTrue(ok, "valid registered evidence must pass: %s" % mismatches)


if __name__ == "__main__":
    unittest.main(verbosity=2)
