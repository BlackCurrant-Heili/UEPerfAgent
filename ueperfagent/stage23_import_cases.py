"""Stage23-T2 — import the 3 real historical OptimizationCases.

Cases are REAL evidence; no fabricated experiments. Each case keeps facts /
hypotheses / conclusions distinct.
"""
import os
import sys

_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _DIR)
import case_library as cl

CASES_DIR = os.path.abspath(os.path.join(
    _DIR, "..", "..", "Saved", "TAAgent", "v2", "stage_23", "cases"))


CASES = [
    {
        "caseId": "v1_li_wpo_cube_castshadow",
        "schemaVersion": 1,
        "sceneContext": {"level": "/Game/TAAgentIsolated/LI", "object": "WPO Cube (isolated test scene, NOT 0828 OceanPlane)"},
        "symptom": "V1 controlled CastShadow mutation experiment on an isolated WPO Cube",
        "keywords": ["阴影", "shadow", "WPO", "CastShadow", "优化实验", "inconclusive"],
        "userGoal": "validate the controlled-mutation mechanism, not a production optimization",
        "renderingConfiguration": {"passTypes": ["Shadow", "VirtualShadowMap"], "castShadow": True},
        "measuredEvidence": {},  # no measured before/after GPU delta (performance INCONCLUSIVE)
        "structuralEvidence": {"castShadowMutation": True, "target": "LI WPO Cube"},
        "suspectedRootCause": "WPO shadow caster may increase VSM invalidation",
        "verifiedRootCause": None,
        "recommendation": "N/A (historical mutation, not an optimization recommendation)",
        "visualRisk": "UNKNOWN",
        "executionStatus": "VERIFIED",
        "performanceOutcome": "INCONCLUSIVE",
        "visualOutcome": "UNKNOWN",
        "decision": "INSUFFICIENT_EVIDENCE",
        "evidenceReferences": ["Saved/TAAgent/TAAgent_V1_FUNCTIONAL_ACCEPTANCE.md"],
        "lineage": {"stage": "Stage19.x", "v1Acceptance": "Functional Prototype Accepted"},
        "sha256": "",
        "knownLimitations": ["performance INCONCLUSIVE", "not a successful optimization case"],
    },
    {
        "caseId": "v2_0828_realtime_diagnosis",
        "schemaVersion": 1,
        "sceneContext": {"level": "/Game/Levels/0828", "rhi": "D3D12", "feature": "SM6"},
        "symptom": "0828 scene realtime GPU performance diagnosis at 105.7 FPS",
        "keywords": ["性能诊断", "GPU", "TSR", "后处理", "水体", "体积云", "预算", "0828"],
        "userGoal": "identify high-cost passes and frame budget against target FPS",
        "renderingConfiguration": {"passTypes": ["TemporalSuperResolution", "PostProcessing", "SingleLayerWater", "VolumetricCloud", "Substrate", "Lumen"]},
        "measuredEvidence": {
            "gpuFrameMedianMs": 9.295,
            "derivedFps": 105.7,
            "frameTimeMedianMs": 9.86,
            "passCostRankingMs": [
                {"family": "TemporalSuperResolution", "peakPerFrameInclMs": 2.863},
                {"family": "PostProcessing", "peakPerFrameInclMs": 1.980},
                {"family": "SingleLayerWater", "peakPerFrameInclMs": 1.595},
                {"family": "VolumetricCloud", "peakPerFrameInclMs": 1.594},
                {"family": "Substrate", "peakPerFrameInclMs": 1.196},
                {"family": "Lumen", "peakPerFrameInclMs": 1.162},
            ],
        },
        "structuralEvidence": {"wpoCasterCount": 1, "maskedCasterCount": 1, "meshComponentCount": 16, "nonNaniteConfiguredComponentCount": 16},
        "suspectedRootCause": "TSR / post / water / clouds are high-cost (measured); 120 FPS over budget is CPU-bound",
        "verifiedRootCause": None,
        "recommendation": "TSR/Post/Water/Cloud Pass-level investigation (see performance_advisor RECOMMENDATION_KB)",
        "visualRisk": "TSR downscale risks temporal stability/ghosting; water downscale risks realism",
        "executionStatus": "COMPLETED",
        "performanceOutcome": "MEASURED (not an optimization, a diagnosis)",
        "visualOutcome": "N/A",
        "decision": "READ_ONLY_DIAGNOSIS",
        "evidenceReferences": [
            "Saved/TAAgent/Captures/stage21_4a_realtime_trace/insights/unreal_insights.utrace",
            "Saved/TAAgent/v2/stage_21/stage21_4a/native_profiling/export_realtime/gpu_pass_cost_ranking_v2.json",
        ],
        "lineage": {"stage": "Stage21.4A/21.6", "traceSha256": "43c8dafec067a9d45e729fa86070cf6a9160170e44d19a4811101257dc996418"},
        "sha256": "",
        "knownLimitations": ["object-level attribution UNKNOWN", "quantified optimization benefit UNKNOWN"],
    },
    {
        "caseId": "stage22_renderdoc_forensics",
        "schemaVersion": 1,
        "sceneContext": {"level": "/Game/Levels/0828", "api": "D3D12"},
        "symptom": "RenderDoc forensics: draw/pipeline/shader/resource evidence extraction",
        "keywords": ["RenderDoc", "取证", "对象关联", "draw", "pipeline"],
        "userGoal": "map high-cost passes to RenderDoc draws for object-level investigation",
        "renderingConfiguration": {"passTypes": ["TemporalSuperResolution", "PostProcessing", "SingleLayerWater"]},
        "measuredEvidence": {
            "captureTotalDraws": 61,
            "captureTotalEvents": 2433,
            "drawNameAvailable": False,
        },
        "structuralEvidence": {
            "pipelineSample": {"vertexShader": "Main", "pixelShader": "GammaAlphaOnlyMain"},
            "objectMapping": "UNKNOWN",
        },
        "suspectedRootCause": "draw-level pass/object mapping blocked by unnamed draws",
        "verifiedRootCause": None,
        "recommendation": "add UE-side draw-name instrumentation (minimal C++ change + rebuild) to enable mapping",
        "visualRisk": "N/A",
        "executionStatus": "BLOCKED",
        "performanceOutcome": "N/A",
        "visualOutcome": "N/A",
        "decision": "BLOCKED_OBJECT_MAPPING",
        "evidenceReferences": ["Saved/RenderDocCaptures/2026.12.12-23.58.01_capture.rdc"],
        "lineage": {"stage": "Stage22", "renderdocMcpDrawNameAvailable": False},
        "sha256": "",
        "knownLimitations": ["renderdoc-mcp draws unnamed", "object mapping requires UE C++ extension (authorized separately)"],
    },
]


def main():
    store = cl.CaseStore(CASES_DIR)
    for case in CASES:
        store.add(case)
        print("imported %s (sha %s)" % (case["caseId"], case["sha256"][:16]))
    print("total cases:", len(store.load_all()))


if __name__ == "__main__":
    main()
