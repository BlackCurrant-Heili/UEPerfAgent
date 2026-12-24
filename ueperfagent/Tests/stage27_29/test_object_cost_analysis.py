# -*- coding: utf-8 -*-
"""Stage27-29 — object cost analysis + RenderDoc forensics tests.

Honesty assertions (the core discipline):
  - No object cost is fabricated without a verified draw->object association.
  - Pass cost is never substituted for object cost (SingleLayerWater total is
    never assigned to a single OceanPlane actor).
  - Shared draws are never re-summed into each object's exclusive cost.
  - Forensics execution records real per-draw GPU Duration but keeps
    draw->object mapping UNKNOWN when draw names are empty.
"""
import os
import sys
import unittest

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.abspath(os.path.join(_DIR, "..", ".."))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import object_cost_analysis as oca
import renderdoc_forensics as rf
import renderdoc_forensics_executor as rfe


def _pass_analysis():
    return {
        "keyPassFamilies": [
            {"family": "SingleLayerWater", "peakPerFrameInclMs": 3.0, "peakTimer": "SLW::Draw"},
            {"family": "PostProcessing", "peakPerFrameInclMs": 1.5, "peakTimer": "PostProcess"},
        ],
        "quality": {"representative": True, "gpuFrameTimeMedianMs": 9.3},
    }


def _object_mapping():
    return {
        "captureId": "cap-1",
        "worldPackageName": "/Game/Levels/0828",
        "frameId": "UNKNOWN",
        "attributionLevel": "STRUCTURAL",
        "entries": [
            {"actorName": "OceanPlane", "actorLabel": "OceanPlane",
             "actorClass": "StaticMeshActor", "componentName": "OceanMesh",
             "componentPath": "/Game/Levels/0828:PersistentLevel.OceanPlane.OceanMesh",
             "primitiveComponentId": "42", "scenePrimitiveId": "UNKNOWN",
             "meshPath": "/Game/Water/Ocean.Ocean",
             "defaultMaterialPaths": ["/Game/Water/M_Ocean.M_Ocean"],
             "overrideMaterialPaths": [], "instanceCount": 1,
             "bIsInstanced": False},
            {"actorName": "Cube_A", "actorLabel": "Cube_A",
             "actorClass": "StaticMeshActor", "componentName": "CubeMesh_A",
             "componentPath": "/Game/Levels/0828:PersistentLevel.Cube_A.CubeMesh_A",
             "primitiveComponentId": "43", "scenePrimitiveId": "UNKNOWN",
             "meshPath": "/Engine/BasicShapes/Cube.Cube",
             "defaultMaterialPaths": ["/Game/Materials/M_Water.M_Water"],
             "overrideMaterialPaths": [], "instanceCount": 1,
             "bIsInstanced": False},
        ],
    }


class ObjectCostAnalysisTests(unittest.TestCase):
    def test_no_fabricated_object_cost_without_association(self):
        report = oca.build_object_cost_report(_pass_analysis(), _object_mapping())
        ocean = next(o for o in report["objects"] if o["actorName"] == "OceanPlane")
        # OceanPlane is a STRUCTURAL candidate for SingleLayerWater, but its own
        # cost is NOT the pass total (3.0ms) -- it stays None/UNKNOWN.
        self.assertEqual(ocean["costKind"], "ESTIMATED_CONTRIBUTION")
        self.assertIsNone(ocean["costs"]["directDrawCostMs"])
        self.assertIsNone(ocean["costs"]["estimatedContributionMs"])
        cand = ocean["candidatePasses"][0]
        self.assertEqual(cand["passFamily"], "SingleLayerWater")
        # the pass cost is recorded as a REFERENCE, not as the object's cost
        self.assertEqual(cand["passMeasuredCostMs"], 3.0)
        self.assertEqual(cand["relationship"], "CANDIDATE_OBJECT")
        self.assertFalse(report["summary"]["drawAttributionAvailable"])

    def test_pass_cost_not_substituted_for_object(self):
        report = oca.build_object_cost_report(_pass_analysis(), _object_mapping())
        for obj in report["objects"]:
            # no object may claim the pass total as its own cost
            self.assertIsNone(obj["costs"]["directDrawCostMs"])
            self.assertIsNone(obj["costs"]["estimatedContributionMs"])

    def test_direct_draw_cost_attributed(self):
        assoc = {100: {"objectKey": "/Game/Levels/0828:PersistentLevel.Cube_A.CubeMesh_A",
                       "gpuDurationMs": 0.5}}
        report = oca.build_object_cost_report(_pass_analysis(), _object_mapping(),
                                              draw_object_associations=assoc)
        cube = next(o for o in report["objects"] if o["actorName"] == "Cube_A")
        self.assertEqual(cube["costKind"], "DIRECT_DRAW_COST")
        self.assertEqual(cube["costs"]["directDrawCostMs"], 0.5)

    def test_shared_draw_not_double_counted(self):
        assoc = {101: {"objectKey": "/Game/Levels/0828:PersistentLevel.Cube_A.CubeMesh_A",
                       "shared": ["/Game/Levels/0828:PersistentLevel.OceanPlane.OceanMesh"],
                       "gpuDurationMs": 0.8}}
        report = oca.build_object_cost_report(_pass_analysis(), _object_mapping(),
                                              draw_object_associations=assoc)
        cube = next(o for o in report["objects"] if o["actorName"] == "Cube_A")
        self.assertEqual(cube["costKind"], "SHARED_DRAW_COST")
        # the shared draw cost is not credited as the object's exclusive cost
        self.assertIsNone(cube["costs"]["directDrawCostMs"])
        self.assertEqual(cube["costs"]["sharedDrawCostMs"], 0.8)

    def test_draw_evidence_normalized_ms(self):
        draws = oca.normalize_draw_evidence([{"eventId": 1, "value": 0.000316}])
        self.assertAlmostEqual(draws[0]["gpuDurationMs"], 0.316)
        self.assertEqual(draws[0]["costKind"], "UNKNOWN")


class ClassificationTests(unittest.TestCase):
    def test_new_categories_present(self):
        self.assertIn("MEASURED_OBJECT_DRAW_COST", rf.CLASSIFICATION)
        self.assertIn("SHARED_COST", rf.CLASSIFICATION)
        self.assertIn("VERIFIED_OBJECT_MAPPING", rf.CLASSIFICATION)


class _FakeClient:
    def __init__(self, draw_names=None):
        self._names = draw_names or []
        self.calls = []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        if name == "get_capture_info":
            return {"api": "D3D12", "totalEvents": 100, "totalDraws": 2}
        if name == "list_counters":
            return {"counters": [
                {"id": 1, "name": "GPU Duration", "unit": "Seconds", "resultType": "Float"}]}
        if name == "list_passes":
            return {"passes": []}
        if name == "list_events":
            return {"events": [{"eventId": 5, "flags": "PushMarker", "name": "BasePass"}]}
        if name == "list_draws":
            return {"draws": [{"eventId": 10, "name": self._names[0] if self._names else "",
                               "flags": "Drawcall|Indexed", "numIndices": 6, "numInstances": 1},
                              {"eventId": 11, "name": self._names[1] if len(self._names) > 1 else "",
                               "flags": "Drawcall|Indexed", "numIndices": 6, "numInstances": 1}]}
        if name == "fetch_counters":
            return {"rows": [{"counterId": 1, "eventId": args["eventId"],
                              "unit": "Seconds", "value": 0.0002}]}
        if name == "get_pipeline_state":
            return {"vs": "Main"}
        if name == "get_bindings":
            return {}
        return None


class ForensicsExecutorTests(unittest.TestCase):
    def test_empty_draw_names_keep_mapping_unknown(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".rdc", delete=False) as f:
            f.write(b"dummy")
            path = f.name
        try:
            ev = rfe.execute_forensics(_FakeClient(), path, pass_analysis=_pass_analysis())
            self.assertEqual(ev["objectMapping"], "UNKNOWN")
            # real per-draw replay timing is captured
            self.assertTrue(ev["timing"]["renderdocReplay"]["available"])
            self.assertEqual(ev["draws"][0]["gpuDurationMs"], 0.2)
            self.assertEqual(ev["draws"][0]["counterUnit"], "Seconds")
            # insights timing is kept distinct from renderdoc replay timing
            self.assertIsNotNone(ev["timing"]["insights"])
        finally:
            os.remove(path)

    def test_named_draws_allow_partial_mapping(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".rdc", delete=False) as f:
            f.write(b"dummy")
            path = f.name
        try:
            ev = rfe.execute_forensics(_FakeClient(draw_names=["ActorA_Cube", ""]),
                                       path, pass_analysis=_pass_analysis())
            self.assertEqual(ev["objectMapping"], "PARTIAL")
        finally:
            os.remove(path)

    def test_indirect_arg_names_are_not_object_mapping(self):
        # D3D12 indirect-draw argument descriptions are NOT UE object names and
        # must NOT flip objectMapping to PARTIAL.
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".rdc", delete=False) as f:
            f.write(b"dummy")
            path = f.name
        try:
            ev = rfe.execute_forensics(
                _FakeClient(draw_names=["[0] arg0: IndirectDrawIndexed(<6, 7>)",
                                        "[0] arg0: IndirectDraw(<6, 14586>)"]),
                path, pass_analysis=_pass_analysis())
            self.assertEqual(ev["objectMapping"], "UNKNOWN")
        finally:
            os.remove(path)

    def test_name_kind_classification(self):
        self.assertEqual(rfe._name_kind(""), "empty")
        self.assertEqual(rfe._name_kind("StaticMeshActor_3.StaticMeshComponent_0"), "object")
        self.assertEqual(rfe._name_kind("[0] arg0: IndirectDrawIndexed(<6, 7>)"), "indirect_arg")


class MeshLevelAssociationTests(unittest.TestCase):
    def _mapping(self):
        return {
            "entries": [
                {"actorName": "Ocean_A", "actorLabel": "OceanPlane",
                 "componentPath": "/Game/O.0828:PL.Ocean_A.SMC",
                 "meshPath": "/Game/Ocean/FBX/OceanPlane.OceanPlane",
                 "defaultMaterialPaths": ["/Engine/WorldGridMaterial"],
                 "overrideMaterialPaths": ["/Game/Ocean/Materials/UpdatreOceanMaterialDeep.UpdatreOceanMaterialDeep",
                                           "/Game/Ocean/Materials/UpdatreOceanMaterialShallow.UpdatreOceanMaterialShallow"],
                 "primitiveComponentId": "522"},
                {"actorName": "Ocean_B", "actorLabel": "OceanPlane2",
                 "componentPath": "/Game/O.0828:PL.Ocean_B.SMC",
                 "meshPath": "/Game/Ocean/FBX/OceanPlane.OceanPlane",
                 "defaultMaterialPaths": ["/Engine/WorldGridMaterial"],
                 "overrideMaterialPaths": ["/Game/Ocean/Materials/UpdatreOceanMaterialDeep.UpdatreOceanMaterialDeep",
                                           "/Game/Ocean/Materials/UpdatreOceanMaterialShallow.UpdatreOceanMaterialShallow"],
                 "primitiveComponentId": "523"},
                {"actorName": "Cube_A", "actorLabel": "Cube",
                 "componentPath": "/Game/O.0828:PL.Cube_A.SMC",
                 "meshPath": "/Engine/BasicShapes/Cube.Cube",
                 "defaultMaterialPaths": ["/Engine/WorldGridMaterial"],
                 "overrideMaterialPaths": [],
                 "primitiveComponentId": "524"},
            ]
        }

    def test_unique_mesh_classification(self):
        m = self._mapping()
        # one OceanPlane (remove Ocean_B) -> unique
        single = {"entries": [e for e in m["entries"] if e["actorName"] != "Ocean_B"]}
        level, matched = oca.classify_mesh_association(
            "UpdatreOceanMaterialDeep", "OceanPlane", single)
        self.assertEqual(level, "UNIQUE_MESH")
        self.assertEqual(len(matched), 1)

    def test_shared_mesh_classification(self):
        # two OceanPlane actors sharing the same mesh -> shared
        level, matched = oca.classify_mesh_association(
            "UpdatreOceanMaterialDeep", "OceanPlane", self._mapping())
        self.assertEqual(level, "SHARED_MESH")
        self.assertEqual(len(matched), 2)

    def test_unknown_classification(self):
        level, matched = oca.classify_mesh_association(
            "SomeMaterial", "NonexistentMesh", self._mapping())
        self.assertEqual(level, "UNKNOWN")

    def test_shared_not_attributed_as_direct(self):
        rep = oca.build_mesh_level_association(
            [{"material": "UpdatreOceanMaterialDeep", "resourceName": "OceanPlane",
              "gpuDurationMs": 0.63},
             {"material": "UpdatreOceanMaterialShallow", "resourceName": "OceanPlane",
              "gpuDurationMs": 1.45}],
            self._mapping())
        # shared mesh -> no object may claim exclusive direct cost
        for o in rep["objects"]:
            self.assertIsNone(o["costs"]["directDrawCostMs"])
            self.assertEqual(o["level"], "SHARED_MESH")

    def test_unique_attributed_as_direct(self):
        single = {"entries": [e for e in self._mapping()["entries"]
                              if e["actorName"] != "Ocean_B"]}
        rep = oca.build_mesh_level_association(
            [{"material": "UpdatreOceanMaterialDeep", "resourceName": "OceanPlane",
              "gpuDurationMs": 0.63},
             {"material": "UpdatreOceanMaterialShallow", "resourceName": "OceanPlane",
              "gpuDurationMs": 1.45}],
            single)
        ocean = rep["objects"][0]
        self.assertEqual(ocean["level"], "UNIQUE_MESH")
        self.assertAlmostEqual(ocean["costs"]["directDrawCostMs"], 2.08, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
