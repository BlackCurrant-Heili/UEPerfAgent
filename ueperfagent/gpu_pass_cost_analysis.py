"""Stage21.4B P1 — GPU Pass Cost Analysis (V2, corrected).

Consumes a native export directory produced by
unreal_insights_native_export_provider.py and produces a corrected pass cost
ranking.

Corrections over Stage21.4A V1:
  - Complete classification: Substrate (top-tier cost ~1.2ms), Lumen radiance
    caches (UpdateWorldRadianceCaches / BuildCardUpdateContext), VRS, reflection
    cubemap capture, GPUScene, HZB/occlusion, velocity, shadow projection,
    exposure/histogram, VirtualTexture, VSM ("Shadow.Virtual.*").
  - Distinguish per-event cost (I.Avg / I.Med / E.Avg) from per-frame cost
    (Incl total / frame_count), inclusive vs exclusive.
  - GPU frame time is the Graphics0 "Frame" critical path, NOT the sum of
    per-pass times (Graphics0 / Compute0 / Copy0 overlap; summing double-counts).
  - Unclassified high-cost timers are listed explicitly and sorted by cost
    (no silent omission).
  - Quality labels are derived from actual session evidence (frame count, render
    interval, GPU frame time) — no hardcoded 23h / 284 frames / 3 FPS.

The inclusive/exclusive accounting itself is engine-computed (TraceServices
aggregation via ExportTimerStatistics), so parent-child overlap is never
double-counted in exclusive time; this module only reports it honestly.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys

REPORT_TYPE = "taagent_gpu_pass_cost_ranking_v2"
UNIT = "milliseconds"
SECONDS_TO_MS = 1000.0

# Container / meta scopes: present on the GPU timeline but not render passes.
# They are reported separately so they never masquerade as pass cost.
META_NAMES = (
    "Frame",
    "RenderGraphExecute",
    "RDGEvent",
    "SceneRender",
    "Scene",
    "EndDrawingViewport",
    "SlateUI",
    "MaterialDrawEvent",
    "ParallelDraw",
    "UpdateAllPrimitiveSceneInfos",
    "EditorPrimitives",
    "CompositeEditorPrimitives",
    "EditorSelectionOutlines",
    "CanvasFlush",
    "CanvasClear",
    "DrawDebugCanvas",
    "WorldTick",
    "GpuWait",
    "GpuWork",
    "FXSystemPreRender",
    "FXSystemPostRenderOpaque",
    "GPUParticles_PreRender",
    "GPUParticles_PostRenderOpaque",
    "GPUResourceUpdate",
    "SendAllEndOfFrameUpdates",
    "FrameRenderFinish",
    "RenderFinish",
    "BufferPoolCopyOps",
    "TexturePoolCopyOps",
    "ResizeIfNeeded",
    "FRDGBuilder::SubmitBufferUploads",
    "GPUSkinCache_UpdateSkinningBatches",
    "InitializeEditorPrimitivesTextures",
    "InitializePhysicalPages",
    "ScaleVariableRateShadingTexture",
    "AllocateRendertargets",
    "VisibilityCommands",
    "RayTracingGeometry",
    "PostRenderOpsFX",
    "%s",
)

# Canonical pass families. Matching is a case-insensitive substring against any
# prefix, with earlier families winning. Order matters: more specific families
# first (e.g. SingleLayerWater before Lumen so "SLW::LumenReflections" stays water).
PASS_FAMILIES = (
    ("Substrate", ("Substrate",)),
    ("SingleLayerWater", ("SingleLayerWater", "SLW::", "SLW:")),
    ("VolumetricCloud", ("VolumetricCloud", "VolCloud", "RenderCloud")),
    ("Lumen", (
        "Lumen", "DiffuseIndirectAndAO", "StochasticLighting", "Radiosity",
        "ReflectionIndirect", "ReflectionEnvironment", "ClearReflectionCubemap",
        "UpdateWorldRadianceCaches", "BuildCardUpdateContext", "Integrate",
        "CopyCardsToSurfaceCache", "MeshCardCapture",
    )),
    ("Lighting", (
        "RenderDeferredLighting", "DirectLighting", "UnbatchedLights", "Lights",
        "LightFunctionAtlasGeneration", "ComputeLightGrid", "CullLights", "CullTiles",
    )),
    # NOTE: Lighting must precede VirtualShadowMap: "UnbatchedLights" contains
    # the substring "batched", which would otherwise match VSM's "Batched".
    ("VirtualShadowMap", (
        "VirtualShadowMap", "FVirtualShadowMapArray", "RenderVirtualShadowMaps",
        "Shadow.Virtual", "Offscreen", "Coarse", "Batched", "CullingPasses",
    )),
    ("TemporalSuperResolution", ("TemporalSuperResolution",)),
    ("PostProcessing", ("PostProcessing", "LocalExposure", "TextureDownsampleChain", "Histogram")),
    ("Translucency", (
        "Translucency", "RenderTranslucency", "FilterTranslucentVolume",
        "TranslucencyLightingVolume", "TranslucencyVolumeLighting",
        "InjectTranslucencyLightingVolume", "InitTranslucencyLightingVolumeTextures",
    )),
    ("ShadowDepths", ("ShadowDepths",)),
    ("ShadowProjection", ("ShadowProjectionOnOpaque", "DistanceFieldShadows", "BeginRayTracedDistanceFieldShadow", "CullDistanceFieldObjectsForLight")),
    ("BasePass", ("BasePass",)),
    ("PrePass", ("PrePass",)),
    ("SkyAtmosphere", ("SkyAtmosphere",)),
    ("DistanceField", ("DistanceField", "GlobalDistanceField", "UpdateDistanceField")),
    ("Nanite", ("Nanite", "HWRaster", "SWRaster", "NodeAndClusterCull", "InstanceCulling", "PatchSplit", "NoOcclusionPass")),
    ("VariableRateShading", ("PrepareImageBasedVRS", "ContrastAdaptiveShading")),
    ("ReflectionCapture", (
        "Capture", "ConvolutionMip", "DiffuseIrradiance", "GenCubeMips", "RenderSky",
        "FilterCubeMap", "CreateCubeMips", "CopyCubemapToScratchCubemap",
        "ComputeSingleAverageBrightnessFromCubemap", "ComputeDiffuseIrradiance",
        "CopyToSkyTexture", "CopyDiffuseIrradiance",
    )),
    ("GPUScene", ("GPUSceneUpdate", "GPUScene.Update", "UpdateGPUScene", "GPUScene.UploadDynamicPrimitiveShaderDataForView")),
    ("HZB", ("HZB", "BuildHZB", "BeginOcclusionTests", "ViewOcclusionTests", "IndividualQueries", "GroupedQueries", "ShadowFrustumQueries")),
    ("Velocity", ("RenderVelocities",)),
    ("VirtualTexture", ("VirtualTexture", "FVirtualTextureUploadCache")),
)


def _classify(name):
    """Return (family, is_meta). Meta scopes are never render passes."""
    for meta in META_NAMES:
        if name == meta or name.startswith(meta):
            return None, True
    for family, prefixes in PASS_FAMILIES:
        for prefix in prefixes:
            if prefix.lower() in name.lower():
                return family, False
    return None, False


def _row_to_ms(row):
    out = {}
    out["name"] = row["Name"]
    out["count"] = int(row["Count"])
    out["inclTotalMs"] = round(float(row["Incl"]) * SECONDS_TO_MS, 6)
    out["exclTotalMs"] = round(float(row["Excl"]) * SECONDS_TO_MS, 6)
    for key in ("I.Min", "I.Max", "I.Avg", "I.Med", "E.Min", "E.Max", "E.Avg", "E.Med"):
        out[key.lower() + "Ms"] = round(float(row[key]) * SECONDS_TO_MS, 6)
    return out


def parse_statistics(path):
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rows.append(_row_to_ms(row))
    return rows


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0


def frame_evidence(events_path):
    """Stream timing_events.csv once and return
    (rendering_frame_count, gpu_frame_durations_ms, render_intervals_ms).

    - rendering_frame_count: events on the "Rendering Frames" track.
    - gpu_frame_durations_ms: "Frame" timer durations on GPU0-Graphics0 (the
      graphics critical path).
    - render_intervals_ms: gaps between consecutive "Rendering Frame" start
      times (the actual frame cadence; large gaps => throttled/idle).
    """
    rendering_frame_starts = []
    gpu_frame_durations = []
    with open(events_path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            return 0, [], []
        idx = {name: i for i, name in enumerate(header)}
        c_tname = idx["ThreadName"]
        c_timer = idx["TimerName"]
        c_start = idx["StartTime"]
        c_dur = idx["Duration"]
        for row in reader:
            if len(row) <= max(c_tname, c_timer, c_start, c_dur):
                continue
            tname = row[c_tname].strip()
            if tname == "Rendering Frames":
                try:
                    rendering_frame_starts.append(float(row[c_start]))
                except ValueError:
                    pass
            elif tname == "GPU0-Graphics0" and row[c_timer].strip() == "Frame":
                try:
                    gpu_frame_durations.append(float(row[c_dur]) * SECONDS_TO_MS)
                except ValueError:
                    pass
    intervals = [
        (rendering_frame_starts[i + 1] - rendering_frame_starts[i]) * SECONDS_TO_MS
        for i in range(len(rendering_frame_starts) - 1)
    ]
    return len(rendering_frame_starts), gpu_frame_durations, intervals


def _quality_label(frame_count, gpu_frame_median_ms, render_interval_median_ms):
    """Derive a quality label from actual evidence (no hardcoded session facts)."""
    derived_fps = (
        round(SECONDS_TO_MS / render_interval_median_ms, 1)
        if render_interval_median_ms and render_interval_median_ms > 0
        else None
    )
    # Throttle heuristic: render cadence >= 50ms (<20 FPS) indicates the editor
    # was idling/background-throttled, not a representative realtime workload.
    throttled = render_interval_median_ms is not None and render_interval_median_ms >= 50.0
    # representative=True requires ALL necessary evidence present: a real frame
    # count, a real GPU frame time, and a real render cadence. Missing any one
    # of them (GPU timing / frame boundary / render cadence) forbids the claim.
    evidence_present = (
        frame_count > 0
        and gpu_frame_median_ms is not None
        and gpu_frame_median_ms > 0
        and render_interval_median_ms is not None
        and render_interval_median_ms > 0
    )
    representative = (not throttled) and frame_count >= 100 and evidence_present
    return {
        "frameCount": frame_count,
        "gpuFrameTimeMedianMs": round(gpu_frame_median_ms, 4) if gpu_frame_median_ms is not None else None,
        "renderIntervalMedianMs": round(render_interval_median_ms, 4) if render_interval_median_ms is not None else None,
        "derivedFps": derived_fps,
        "throttled": throttled,
        "representative": representative,
        "evidence": (
            "%d render frames; GPU frame median %.3f ms; render cadence %.3f ms"
            % (frame_count, gpu_frame_median_ms or 0.0, render_interval_median_ms or 0.0)
        ),
    }


def analyze(export_dir, trace_sha=None, source_label=None):
    """Produce the corrected pass cost ranking from an export directory."""
    stats_path = os.path.join(export_dir, "timer_statistics_gpu.csv")
    events_path = os.path.join(export_dir, "timing_events.csv")

    rows = parse_statistics(stats_path)

    frame_count, gpu_frame_durations, render_intervals = frame_evidence(events_path)
    gpu_frame_median = _median(gpu_frame_durations)
    render_interval_median = _median(render_intervals)
    quality = _quality_label(frame_count, gpu_frame_median, render_interval_median)

    meta = []
    passes = []
    unclassified = []
    for row in rows:
        family, is_meta = _classify(row["name"])
        row["family"] = family
        # per-frame averages are only meaningful against a real frame count.
        row["perFrameInclMs"] = (
            round(row["inclTotalMs"] / frame_count, 6) if frame_count else None
        )
        row["perFrameExclMs"] = (
            round(row["exclTotalMs"] / frame_count, 6) if frame_count else None
        )
        if is_meta:
            meta.append(row)
        elif family is None:
            unclassified.append(row)
        else:
            passes.append(row)

    passes_sorted = sorted(passes, key=lambda r: r["i.medMs"], reverse=True)
    meta_sorted = sorted(meta, key=lambda r: r["i.medMs"], reverse=True)
    # Unclassified timers are surfaced explicitly, sorted by inclusive median.
    unclassified_sorted = sorted(unclassified, key=lambda r: r["i.medMs"], reverse=True)

    # Aggregate by family. GPU timers NEST (a parent RDG pass contains sub-pass
    # timers; e.g. DiffuseIndirectAndAO has near-zero exclusive because its
    # work lives in LumenScreenProbeGather etc.), so summing sibling inclusive
    # times would double-count. The family view therefore reports the PEAK
    # per-timer cost (per-event median and per-frame inclusive), not a sum, and
    # lists the member timers. The raw session-total sums are kept only as
    # provenance (clearly labeled as session totals, not per-frame).
    families = {}
    for row in passes:
        fam = row["family"]
        entry = families.setdefault(
            fam,
            {
                "family": fam, "count": 0,
                "inclSessionTotalMs": 0.0, "exclSessionTotalMs": 0.0,
                "peakPerFrameInclMs": 0.0, "peakPerFrameExclMs": 0.0,
                "peakInclusiveMedianMs": 0.0, "peakInclusiveMaxMs": 0.0,
                "peakTimer": None,
                "timers": [],
            },
        )
        entry["count"] += row["count"]
        entry["inclSessionTotalMs"] = round(entry["inclSessionTotalMs"] + row["inclTotalMs"], 6)
        entry["exclSessionTotalMs"] = round(entry["exclSessionTotalMs"] + row["exclTotalMs"], 6)
        if (row["perFrameInclMs"] or 0.0) > entry["peakPerFrameInclMs"]:
            entry["peakPerFrameInclMs"] = row["perFrameInclMs"]
            entry["peakTimer"] = row["name"]
        entry["peakPerFrameExclMs"] = max(entry["peakPerFrameExclMs"], row["perFrameExclMs"] or 0.0)
        if row["i.medMs"] > entry["peakInclusiveMedianMs"]:
            entry["peakInclusiveMedianMs"] = row["i.medMs"]
            entry["peakInclusiveMaxMs"] = row["i.maxMs"]
        entry["timers"].append(row["name"])
    families_sorted = sorted(
        families.values(), key=lambda e: e["peakPerFrameInclMs"], reverse=True
    )

    # High-cost unclassified timers (>= 0.05 ms inclusive median) are flagged so
    # nothing expensive is silently dropped by classification gaps.
    unclassified_high_cost = [
        r for r in unclassified_sorted if r["i.medMs"] >= 0.05
    ]

    return {
        "reportType": REPORT_TYPE,
        "unit": UNIT,
        "sourceLabel": source_label,
        "traceSha256": trace_sha,
        "exportDir": os.path.abspath(export_dir),
        "quality": quality,
        # Critical-path GPU frame time, NOT a sum of per-pass times (queues overlap).
        "gpuFrameTimeNote": (
            "gpuFrameTimeMedianMs is the GPU0-Graphics0 'Frame' critical-path "
            "median. Per-pass costs are reported independently and are NOT summed "
            "into a GPU frame time (Graphics0/Compute0/Copy0 overlap)."
        ),
        "unattributedNote": (
            "RenderGraphExecute's exclusive time is engine overhead not attributed "
            "to a named pass; reported as a meta scope, not a render pass."
        ),
        "rankingApproximationNote": (
            "keyPassFamilies.peakPerFrameInclMs is the peak single-timer "
            "inclusive-per-frame value for the family. It is an APPROXIMATE ranking "
            "metric, NOT the complete family cost (summing sibling timers would "
            "double-count nested GPU events) and NOT the GPU critical path."
        ),
        "noOverInterpretationNote": (
            "High FPS / low BasePass / few Nanite events must NOT be read as "
            "'no bottleneck' or 'scene does not use Nanite'. A bottleneck can "
            "exist within a single expensive pass even at high FPS; Nanite events "
            "reflect what the current camera/view rendered, not whether the scene "
            "contains Nanite geometry. These are OBSERVED facts, not conclusions."
        ),
        "metaScopes": meta_sorted,
        "passRanking": passes_sorted,
        "unclassified": unclassified_sorted,
        "unclassifiedHighCost": unclassified_high_cost,
        "keyPassFamilies": families_sorted,
    }


def _default_paths():
    base = os.path.dirname(os.path.abspath(__file__))
    export_realtime = os.path.abspath(
        os.path.join(base, "..", "..", "Saved", "TAAgent", "v2", "stage_21",
                     "stage21_4a", "native_profiling", "export_realtime")
    )
    return export_realtime, os.path.join(export_realtime, "gpu_pass_cost_ranking_v2.json")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    default_dir, _default_out = _default_paths()
    parser = argparse.ArgumentParser(description="TAAgent Stage21.4B GPU pass cost analysis")
    parser.add_argument("--export-dir", default=default_dir, help="native export directory")
    # Output is derived from --export-dir unless explicitly overridden, so a
    # run against a different export directory can never write to a stale path.
    parser.add_argument("--output", default=None)
    parser.add_argument("--trace-sha256", default=None)
    parser.add_argument("--source-label", default=None)
    args = parser.parse_args(argv)

    output = args.output or os.path.join(args.export_dir, "gpu_pass_cost_ranking_v2.json")
    artifact = analyze(args.export_dir, args.trace_sha256, args.source_label)
    with open(output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(artifact, indent=2, ensure_ascii=False) + "\n")
    q = artifact["quality"]
    print("gpu pass cost ranking -> %s" % output)
    print("quality: frames=%d gpuFrameMedian=%.3fms fps=%s representative=%s"
          % (q["frameCount"], q["gpuFrameTimeMedianMs"] or 0.0, q["derivedFps"], q["representative"]))
    print("key pass families by peak per-frame inclusive (ms):")
    for fam in artifact["keyPassFamilies"][:12]:
        print("  %-24s peakPerFrameIncl=%-10.6f peakImed=%-10.6f (peak: %s)"
              % (fam["family"], fam["peakPerFrameInclMs"], fam["peakInclusiveMedianMs"], fam["peakTimer"]))
    if artifact["unclassifiedHighCost"]:
        print("unclassified high-cost timers (>=0.05ms):")
        for r in artifact["unclassifiedHighCost"]:
            print("  %-40s Imed=%.4f ms" % (r["name"], r["i.medMs"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
