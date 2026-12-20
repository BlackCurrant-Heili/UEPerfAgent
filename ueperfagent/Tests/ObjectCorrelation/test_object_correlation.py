"""Stage22 — tests for object correlation (CANDIDATE_OBJECT, never VERIFIED)."""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
sys.path.insert(0, _TOOLS)

import object_correlation as oc


def _mapping():
    return {"primitiveComponentCount": 2, "worldPackageName": "/Game/Levels/X", "entries": [
        {"actorName": "WaterActor", "componentName": "SM0", "meshPath": "/Game/Ocean/OceanPlane.OceanPlane",
         "materialPaths": ["/Game/Ocean/Materials/WaterMat.WaterMat"]},
        {"actorName": "RockActor", "componentName": "SM0", "meshPath": "/Game/Rock.Rock",
         "materialPaths": ["/Game/Rock/RockMat.RockMat"]},
    ]}


def _pa():
    return {"keyPassFamilies": [
        {"family": "SingleLayerWater", "peakPerFrameInclMs": 1.595},
        {"family": "TemporalSuperResolution", "peakPerFrameInclMs": 2.863},
    ]}


class CorrelationTests(unittest.TestCase):
    def test_water_pass_candidate(self):
        rep = oc.build_object_report(_pa(), _mapping())
        cands = rep["candidateObjects"]
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["actor"], "WaterActor")
        self.assertEqual(cands[0]["classification"], "CANDIDATE_OBJECT")

    def test_never_verified(self):
        rep = oc.build_object_report(_pa(), _mapping())
        self.assertEqual(rep["verifiedObjectMapping"], [])

    def test_tsr_not_object_mapped(self):
        rep = oc.build_object_report(_pa(), _mapping())
        families = {c["passFamily"] for c in rep["candidateObjects"]}
        self.assertNotIn("TemporalSuperResolution", families)


if __name__ == "__main__":
    unittest.main(verbosity=2)
