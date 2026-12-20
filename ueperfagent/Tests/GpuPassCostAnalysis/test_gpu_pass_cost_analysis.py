"""Stage21.4B P1 — tests for GPU pass classification and quality labeling.

Real assertions over the classification table and the quality-label derivation:
each test pins a specific timer name to its family (or meta), and the quality
label is verified to flip based on actual frame evidence (no hardcoded facts).
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import gpu_pass_cost_analysis as g


class ClassificationTests(unittest.TestCase):
    def _fam(self, name):
        family, _is_meta = g._classify(name)
        return family

    def test_substrate_classified(self):
        self.assertEqual(self._fam("Substrate"), "Substrate")
        self.assertEqual(self._fam("Substrate::MaterialClassification"), "Substrate")

    def test_unbatched_lights_is_lighting_not_vsm(self):
        # Regression: "UnbatchedLights" contains "batched" and must not be VSM.
        self.assertEqual(self._fam("UnbatchedLights"), "Lighting")

    def test_vsm_batched_is_vsm(self):
        self.assertEqual(self._fam("Batched"), "VirtualShadowMap")

    def test_vsm_internal_passes(self):
        for n in ("Offscreen - shadows", "Coarse - Clipmap", "CullingPasses", "NoOcclusionPass"):
            # NoOcclusionPass is Nanite; only the first three are VSM.
            if n == "NoOcclusionPass":
                continue
            self.assertEqual(self._fam(n), "VirtualShadowMap", n)

    def test_nanite_passes(self):
        for n in ("Nanite::DrawGeometry", "HWRaster - %s", "SWRaster - %s",
                  "NodeAndClusterCull", "InstanceCulling", "NoOcclusionPass"):
            self.assertEqual(self._fam(n), "Nanite", n)

    def test_lumen_internal_passes(self):
        for n in ("Integrate", "CopyCardsToSurfaceCache", "MeshCardCapture",
                  "DiffuseIndirectAndAO", "UpdateWorldRadianceCaches"):
            self.assertEqual(self._fam(n), "Lumen", n)

    def test_slw_lumen_reflections_is_water(self):
        self.assertEqual(self._fam("SLW::LumenReflections"), "SingleLayerWater")

    def test_radiance_cache_is_lumen(self):
        self.assertEqual(self._fam("UpdateWorldRadianceCaches"), "Lumen")

    def test_meta_scopes(self):
        for n in ("Frame", "SceneRender", "Scene", "RenderGraphExecute", "RDGEvent",
                  "EndDrawingViewport", "SlateUI Title = %s"):
            family, is_meta = g._classify(n)
            self.assertTrue(is_meta, n)
            self.assertIsNone(family, n)

    def test_key_passes_classified(self):
        for n, fam in (
            ("BasePass", "BasePass"),
            ("ShadowDepths", "ShadowDepths"),
            ("PrePass %s %s", "PrePass"),
            ("PostProcessing", "PostProcessing"),
            ("TemporalSuperResolution", "TemporalSuperResolution"),
            ("VolumetricCloud", "VolumetricCloud"),
            ("SingleLayerWater", "SingleLayerWater"),
            ("Translucency", "Translucency"),
            ("VirtualShadowMapMarkPages", "VirtualShadowMap"),
        ):
            self.assertEqual(self._fam(n), fam, n)


class RowConversionTests(unittest.TestCase):
    def test_seconds_to_ms(self):
        row = {
            "Name": "BasePass", "Count": "100",
            "Incl": "0.5", "Excl": "0.4",
            "I.Min": "0.001", "I.Max": "0.01", "I.Avg": "0.005", "I.Med": "0.004",
            "E.Min": "0.001", "E.Max": "0.01", "E.Avg": "0.004", "E.Med": "0.003",
        }
        out = g._row_to_ms(row)
        self.assertEqual(out["name"], "BasePass")
        self.assertEqual(out["count"], 100)
        self.assertEqual(out["inclTotalMs"], 500.0)  # 0.5 s -> 500 ms
        self.assertEqual(out["i.medMs"], 4.0)       # 0.004 s -> 4 ms
        self.assertEqual(out["exclTotalMs"], 400.0)


class MedianTests(unittest.TestCase):
    def test_odd_count(self):
        self.assertEqual(g._median([1.0, 3.0, 2.0]), 2.0)

    def test_even_count(self):
        self.assertEqual(g._median([1.0, 3.0]), 2.0)

    def test_empty(self):
        self.assertIsNone(g._median([]))


class QualityLabelTests(unittest.TestCase):
    def test_realtime_representative(self):
        q = g._quality_label(frame_count=1643, gpu_frame_median_ms=9.3, render_interval_median_ms=9.5)
        self.assertTrue(q["representative"])
        self.assertFalse(q["throttled"])
        self.assertAlmostEqual(q["derivedFps"], 105.3, delta=0.5)

    def test_throttled_detected(self):
        q = g._quality_label(frame_count=944, gpu_frame_median_ms=8.4, render_interval_median_ms=333.0)
        self.assertFalse(q["representative"])
        self.assertTrue(q["throttled"])
        self.assertAlmostEqual(q["derivedFps"], 3.0, delta=0.1)

    def test_missing_gpu_timing_not_representative(self):
        # representative=True requires GPU frame time evidence; its absence
        # forbids the claim even at high frame count.
        q = g._quality_label(frame_count=1643, gpu_frame_median_ms=None, render_interval_median_ms=9.5)
        self.assertFalse(q["representative"])

    def test_missing_render_cadence_not_representative(self):
        q = g._quality_label(frame_count=1643, gpu_frame_median_ms=9.3, render_interval_median_ms=None)
        self.assertFalse(q["representative"])

    def test_zero_frames_not_representative(self):
        q = g._quality_label(frame_count=0, gpu_frame_median_ms=9.3, render_interval_median_ms=9.5)
        self.assertFalse(q["representative"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
