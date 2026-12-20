"""Stage21.6 — quantitative performance advisor + optimization recommendations.

Consumes the evidence produced by the unified diagnostic (CSV timing + GPU pass
cost analysis + scene structure) and produces:
  - a target-FPS frame budget with the measured gap (T2),
  - a six-way classification separating OBSERVED / MEASURED / high-cost /
    bottleneck-hypothesis / verified-bottleneck / UNKNOWN (T2),
  - priority-ordered, evidence-grounded optimization recommendations for the
    high-cost render modules (T3).

Discipline (T2/T3, hard):
  - A high-cost pass is NEVER auto-labeled a bottleneck. A bottleneck is only a
    HYPOTHESIS when the frame actually exceeds the target budget, and VERIFIED
    only after a controlled experiment (which this read-only agent cannot run,
    so verified stays empty).
  - High FPS is NEVER labeled "no bottleneck": a single pass can still bound a
    higher target.
  - Recommendations are Pass-level + structure-level only. Object-level
    attribution and quantified benefit are NEVER fabricated; they are marked
    UNKNOWN.

No LLM, no network, no mutation. Pure deterministic mapping over real evidence.
"""
from __future__ import annotations

import csv
import json
import math
import os
import statistics


# ---------------------------------------------------------------------------
# T2: frame-budget diagnosis
# ---------------------------------------------------------------------------

def read_csv_timing(csv_path):
    """Read FrameTime / GameThreadTime / RenderThreadTime / GPUTime /
    RHIThreadTime (timing) + RHI/DrawCalls / RHI/PrimitivesDrawn (counters)
    columns from a CSV profiler capture, returning median/mean/p95 stats per
    column. Returns None if the CSV is absent/unreadable."""
    if not csv_path or not os.path.isfile(csv_path):
        return None
    cols = ["FrameTime", "GameThreadTime", "RenderThreadTime", "GPUTime",
            "RHIThreadTime", "RHI/DrawCalls", "RHI/PrimitivesDrawn"]
    raw = {c: [] for c in cols}
    try:
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                for c in cols:
                    v = row.get(c)
                    if v is None or v == "":
                        continue
                    try:
                        raw[c].append(float(v))
                    except ValueError:
                        continue
    except (OSError, csv.Error):
        return None
    out = {}
    for c in cols:
        vals = raw[c]
        if not vals:
            out[c] = {"count": 0, "median": None}
            continue
        s = sorted(vals)
        n = len(s)
        out[c] = {
            "count": n,
            "median": round(s[n // 2], 3),
            "mean": round(statistics.mean(s), 3),
            "p95": round(s[min(n - 1, int(n * 0.95))], 3),
        }
    return out


def diagnose_budget(csv_timing, pass_analysis, target_fps):
    """Compute the target frame budget and the measured gap, and classify.

    Distinguishes CSV FrameTime (full-frame scope) from GPU frame scope: with
    only GPU timing the full-frame FPS compliance is UNKNOWN (only the GPU
    budget is judgeable). A compliance conclusion is only emitted when the
    evidence is credible (valid target FPS, full-frame timing, representative
    capture); otherwise complianceStatus is "unknown". A bottleneck is never
    auto-attributed to the top GPU pass — CPU/GPU binding is compared first.
    """
    import math
    # 1. Target FPS validity: reject None, bool (True/False are ints), non-finite,
    #    and non-positive. bool is a subclass of int in Python, so it must be
    #    excluded explicitly.
    valid_target = (target_fps is not None and isinstance(target_fps, (int, float))
                    and not isinstance(target_fps, bool)
                    and math.isfinite(target_fps) and target_fps > 0)
    budget_ms = round(1000.0 / target_fps, 3) if valid_target else None

    # 2. Evidence extraction.
    gpu_frame = None
    quality = {}
    families = []
    representative = None
    if isinstance(pass_analysis, dict):
        quality = pass_analysis.get("quality") or {}
        families = pass_analysis.get("keyPassFamilies") or []
        gpu_frame = quality.get("gpuFrameTimeMedianMs")
        representative = quality.get("representative")

    frame_median = None
    thread_timing = None
    csv_frame_count = 0
    if isinstance(csv_timing, dict):
        ft = csv_timing.get("FrameTime") or {}
        frame_median = ft.get("median")
        csv_frame_count = ft.get("count") or 0
        thread_timing = {
            k: csv_timing[k].get("median") for k in
            ("GameThreadTime", "RenderThreadTime", "GPUTime", "RHIThreadTime")
            if k in csv_timing and csv_timing[k].get("median") is not None
        }

    # CSV capture quality: a CSV is "representative" only when it has frames at a
    # non-throttled cadence (FrameTime median < 50ms). Missing/negative/non-finite
    # FrameTime is NOT representative.
    csv_representative = None
    if frame_median is not None and math.isfinite(frame_median) and frame_median >= 0 \
            and csv_frame_count > 0:
        csv_representative = frame_median < 50.0

    # 3. Frame scope: full-frame (CSV FrameTime) vs gpu_only vs unknown.
    has_full_frame = frame_median is not None and math.isfinite(frame_median) and frame_median >= 0
    has_gpu_frame = gpu_frame is not None and math.isfinite(gpu_frame) and gpu_frame >= 0
    if has_full_frame:
        frame_scope = "full_frame"
        measured_ms = frame_median
    elif has_gpu_frame:
        frame_scope = "gpu_only"
        measured_ms = gpu_frame
    else:
        frame_scope = "unknown"
        measured_ms = None

    # 4. Compliance credibility: full-frame scope + valid target + CSV is
    #    explicitly representative. Insights' own representative flag is NOT
    #    used for the full-frame FPS conclusion (CSV and Insights are separate
    #    captures with separate quality evidence).
    compliance_credible = (
        valid_target
        and frame_scope == "full_frame"
        and measured_ms is not None
        and csv_representative is True
    )

    # 5. Compliance status.
    if compliance_credible:
        gap_ms = round(measured_ms - budget_ms, 3)
        compliance_status = "within_budget" if gap_ms <= 0 else "over_budget"
    else:
        gap_ms = None
        compliance_status = "unknown"

    # 6. High-cost: peak per-frame inclusive >= 10% of budget (valid budget only).
    threshold = (budget_ms * 0.10) if budget_ms else None
    high_cost = []
    if threshold and families:
        high_cost = [
            {"family": f["family"], "perFrameMs": f["peakPerFrameInclMs"],
             "peakTimer": f.get("peakTimer")}
            for f in families
            if (f.get("peakPerFrameInclMs") or 0) >= threshold
        ]
        high_cost.sort(key=lambda x: -x["perFrameMs"])

    # 7. Conditional bottleneck hypothesis: never auto-select the top GPU pass.
    #    The CPU/GPU binding comparison uses SAME-SOURCE data only (CSV
    #    GameThread/RenderThread vs CSV GPUTime). The Insights GPU frame
    #    (gpu_frame) is a different metric/capture round and is NOT mixed into
    #    this attribution.
    bottleneck_hypothesis = []
    bottleneck_reason = None
    if compliance_status == "over_budget" and high_cost:
        cpu_max = None
        csv_gpu = None
        if thread_timing:
            cpu_vals = [v for v in (thread_timing.get("GameThreadTime"),
                                    thread_timing.get("RenderThreadTime"))
                        if v is not None and math.isfinite(v)]
            if cpu_vals:
                cpu_max = max(cpu_vals)
            csv_gpu = thread_timing.get("GPUTime")
        if cpu_max is not None and csv_gpu is not None and math.isfinite(csv_gpu):
            if cpu_max > csv_gpu:
                bottleneck_reason = (
                    "over budget and CPU-bound (same-source CSV: GameThread/RenderThread "
                    "%.3f ms > GPUTime %.3f ms); conditional hypothesis, not a GPU pass"
                    % (cpu_max, csv_gpu))
            elif csv_gpu >= budget_ms:
                top = high_cost[0]
                bottleneck_hypothesis = [{
                    "family": top["family"], "perFrameMs": top["perFrameMs"],
                    "reason": ("over budget and same-source GPU-bound (conditional "
                               "hypothesis, not verified; cross-source Insights GPU "
                               "frame is NOT used for this attribution)"),
                }]
            else:
                bottleneck_reason = "over budget but no clear same-source binding constraint; keep UNKNOWN"
        else:
            bottleneck_reason = ("over budget but CPU/GPU data are cross-source or "
                                 "missing; keep UNKNOWN (no deterministic attribution)")

    unknown = []
    if not valid_target:
        unknown.append("invalid_target_fps")
    if csv_representative is False:
        unknown.append("csv_not_representative")
    if csv_representative is None and frame_scope != "gpu_only":
        unknown.append("missing_representative_evidence")
    if representative is False:
        unknown.append("insights_not_representative")
    if frame_scope == "gpu_only":
        unknown.append("full_frame_compliance_unknown_gpu_only")
    if not families:
        unknown.append("gpu_pass_analysis_empty")

    return {
        "targetFps": target_fps,
        "budgetMs": budget_ms,
        "frameScope": frame_scope,
        "measuredFrameMs": frame_median,     # CSV FrameTime (full-frame scope)
        "gpuFrameMedianMs": gpu_frame,       # GPU frame scope
        "csvRepresentative": csv_representative,      # CSV capture quality (full-frame)
        "insightsRepresentative": representative,     # Insights capture quality (GPU)
        "gapMs": gap_ms,
        "complianceStatus": compliance_status,
        "complianceCredible": compliance_credible,
        "headroomMs": round(-gap_ms, 3) if gap_ms is not None else None,
        "threadTimingMedianMs": thread_timing,
        "bottleneckReason": bottleneck_reason,
        "categories": {
            "observed": [],           # filled by caller (scene structure facts)
            "measured": (["frame_timing", "gpu_pass_timing"]
                         if (measured_ms is not None and families) else []),
            "highCost": high_cost,
            "bottleneckHypothesis": bottleneck_hypothesis,
            "verifiedBottleneck": [],  # never auto-filled (needs controlled experiment)
            "unknown": unknown,
        },
    }


# ---------------------------------------------------------------------------
# T2: multi-dimensional budget system (Stage22)
# ---------------------------------------------------------------------------

# Each dimension declares its name, unit, kind, and evidence key. Budget TARGETS
# come ONLY from user/project config — there is NO hardcoded default threshold.
# Missing config or evidence => UNKNOWN (never a fabricated threshold).
BUDGET_DIMENSIONS = {
    "frame": {"name": "Frame Time", "unit": "ms", "kind": "time",
              "evidence": ("csv", "FrameTime")},
    "game_thread": {"name": "Game Thread Time", "unit": "ms", "kind": "time",
                    "evidence": ("csv", "GameThreadTime")},
    "render_thread": {"name": "Render Thread Time", "unit": "ms", "kind": "time",
                      "evidence": ("csv", "RenderThreadTime")},
    "gpu": {"name": "GPU Time", "unit": "ms", "kind": "time",
            "evidence": ("csv", "GPUTime")},
    "gpu_pass": {"name": "GPU Pass (peak)", "unit": "ms", "kind": "time",
                 "evidence": ("pass", "peakPerFrameInclMs")},
    "shadow": {"name": "Shadow", "unit": "ms", "kind": "time",
               "evidence": ("pass_shadow", "peakPerFrameInclMs")},
    "draw_call": {"name": "Draw Calls", "unit": "count", "kind": "counter",
                  "evidence": ("csv", "RHI/DrawCalls")},
    "triangle": {"name": "Primitives Drawn (RHI counter, not exact triangles)",
                 "unit": "count", "kind": "counter",
                 "evidence": ("csv", "RHI/PrimitivesDrawn"),
                 "note": "RHI/PrimitivesDrawn is the RHI primitive counter; it is NOT an exact triangle count and must not be reported as one."},
    "memory": {"name": "Memory", "unit": "MB", "kind": "counter",
               "evidence": None},  # not measured
    "texture": {"name": "Texture Memory", "unit": "MB", "kind": "counter",
                "evidence": None},  # not measured
}


def load_budget_config(config_dict):
    """Parse a user/project budget config into {dimension: entry}. Malformed
    entries (unknown dimension, non-finite/non-positive/bool target) are skipped
    so they become UNKNOWN at diagnose time, never a fabricated threshold."""
    budgets = {}
    if not isinstance(config_dict, dict):
        return budgets
    for entry in config_dict.get("budgets", []):
        if not isinstance(entry, dict):
            continue
        dim = entry.get("dimension")
        target = entry.get("target")
        if dim not in BUDGET_DIMENSIONS:
            continue
        if not isinstance(target, (int, float)) or isinstance(target, bool) \
                or not math.isfinite(target) or target <= 0:
            continue
        budgets[dim] = {
            "dimension": dim,
            "target": target,
            "unit": entry.get("unit") or BUDGET_DIMENSIONS[dim]["unit"],
            "applicablePlatform": entry.get("applicablePlatform"),
            "applicableScene": entry.get("applicableScene"),
            "configSource": entry.get("configSource") or "user_specified",
        }
    return budgets


def _shadow_cost_ms(pass_analysis):
    """Peak per-frame inclusive cost of shadow-related pass families."""
    if not isinstance(pass_analysis, dict):
        return None
    families = pass_analysis.get("keyPassFamilies") or []
    shadow_families = {"ShadowDepths", "VirtualShadowMap", "ShadowProjection"}
    vals = [f.get("peakPerFrameInclMs") for f in families
            if f.get("family") in shadow_families
            and f.get("peakPerFrameInclMs") is not None]
    return max(vals) if vals else None


def diagnose_budgets(budget_config, csv_timing, pass_analysis, scene_structure=None):
    """Compute per-dimension budget compliance. Each result carries target,
    current, compliance (within/over/unknown), reason, and the config's
    source/platform/scene provenance. No hardcoded default threshold anywhere.

    Credibility gates: a budget whose applicableScene does not match the current
    scene, whose unit does not match the dimension's unit, or whose evidence is
    from a non-representative capture is NOT emitted as a credible within/over
    conclusion (it stays unknown with a reason).
    """
    budgets = load_budget_config(budget_config)

    current_scene = None
    if isinstance(scene_structure, dict):
        scene_sum = scene_structure.get("scene_summary") or {}
        current_scene = scene_sum.get("levelPackage")

    # CSV capture quality (non-representative => no credible CSV-based budget).
    csv_representative = None
    if isinstance(csv_timing, dict):
        ft = csv_timing.get("FrameTime") or {}
        fm = ft.get("median")
        if fm is not None and math.isfinite(fm) and fm >= 0:
            csv_representative = fm < 50.0
    insights_representative = None
    if isinstance(pass_analysis, dict):
        insights_representative = (pass_analysis.get("quality") or {}).get("representative")

    results = []
    for dim, spec in BUDGET_DIMENSIONS.items():
        cfg = budgets.get(dim)
        base = {
            "dimension": dim, "name": spec["name"], "unit": spec["unit"],
            "target": None, "current": None, "compliance": "unknown", "reason": None,
            "configSource": None, "applicablePlatform": None, "applicableScene": None,
        }
        if cfg is None:
            base["reason"] = "no_budget_config"
            results.append(base)
            continue
        base.update({
            "target": cfg["target"], "unit": cfg["unit"],
            "configSource": cfg["configSource"],
            "applicablePlatform": cfg["applicablePlatform"],
            "applicableScene": cfg["applicableScene"],
        })
        # unit validation
        if cfg["unit"] != spec["unit"]:
            base["reason"] = "unit_mismatch"
            results.append(base)
            continue
        # scene validation
        if cfg["applicableScene"] and current_scene and cfg["applicableScene"] != current_scene:
            base["reason"] = "scene_mismatch"
            results.append(base)
            continue
        # evidence credibility: CSV-sourced dimensions use CSV quality; pass /
        # shadow dimensions use Insights quality (separate capture sources).
        evidence_kind = spec["evidence"][0] if spec["evidence"] else None
        if evidence_kind == "csv" and csv_representative is False:
            base["reason"] = "csv_not_representative"
            results.append(base)
            continue
        if evidence_kind in ("pass", "pass_shadow") and insights_representative is False:
            base["reason"] = "insights_not_representative"
            results.append(base)
            continue

        current = None
        if spec["evidence"]:
            kind, key = spec["evidence"]
            if kind == "csv" and isinstance(csv_timing, dict):
                col = csv_timing.get(key) or {}
                current = col.get("median")
            elif kind == "pass" and isinstance(pass_analysis, dict):
                families = pass_analysis.get("keyPassFamilies") or []
                vals = [f.get(key) for f in families if f.get(key) is not None]
                current = max(vals) if vals else None
            elif kind == "pass_shadow":
                current = _shadow_cost_ms(pass_analysis)
        if current is None or not math.isfinite(current):
            base["reason"] = "no_evidence"
            results.append(base)
            continue
        base["current"] = round(current, 3)
        base["compliance"] = "within_budget" if current <= cfg["target"] else "over_budget"
        results.append(base)
    return results


# ---------------------------------------------------------------------------
# T3: optimization recommendation knowledge base (Pass-level / structure-level)
# ---------------------------------------------------------------------------

# Each entry maps a pass family to the 7 required recommendation fields. These
# are Pass-level / structure-level hypotheses grounded in measured cost; they
# never claim object-level attribution or quantified benefit.
RECOMMENDATION_KB = {
    "TemporalSuperResolution": {
        "principle": (
            "TSR 对多帧历史做时间累积 + 超分辨率重建，GPU 成本随输入/输出分辨率、"
            "历史帧数、运动向量精度与 r.TSR.* 参数增长；在低分辨率输入上放大时最重。"
        ),
        "measures": [
            "核查 ScreenPercentage / 输入分辨率（TSR 以低分辨率渲染再超分，成本与质量强耦合）",
            "核查历史帧数与 r.TSR.History.* 参数",
            "评估 r.TSR.Quality 档位与输出分辨率目标",
        ],
        "visualRisk": "降低 TSR 质量会导致时间稳定性下降、鬼影、运动模糊伪影、锐度损失",
        "missingEvidence": "TSR 输入/输出分辨率、历史帧数、ScreenPercentage、r.TSR.* 当前值",
        "experiment": "在固定相机下 A/B 对比不同 ScreenPercentage / TSR 档位，记录 GPU 成本与静态帧画质差异",
    },
    "PostProcessing": {
        "principle": (
            "后处理（Bloom/DOF/Tonemapper/曝光/色彩）为全屏 Pass，成本近似与分辨率成正比；"
            "组合多个全屏 Pass 时叠加。"
        ),
        "measures": [
            "逐项核对 Bloom 质量(r.BloomQuality)、DOF 半径、MotionBlur、AutoExposure 是否必要",
            "核查是否叠加了多个全屏 Pass（Histogram/LocalExposure/TextureDownsampleChain）",
            "评估降分辨率后处理(r.PostProcess.*) 的可行性",
        ],
        "visualRisk": "降低 Bloom/DOF 会削弱画面氛围与景深感；曝光/色彩改动影响整体观感",
        "missingEvidence": "各后处理项当前质量档位、后处理体积链、是否启用 EyeAdaptation",
        "experiment": "逐项禁用/降档后处理，记录 GPU 成本变化与视觉差异（优先从最高成本项开始）",
    },
    "SingleLayerWater": {
        "principle": (
            "SingleLayerWater 是单层水面渲染；WPO(波浪位移)+Masked+阴影投射会显著增加 "
            "顶点/深度成本，且深度预 Pass 与主 Pass 叠加。"
        ),
        "measures": [
            "核查水面网格 LOD 与顶点密度（高顶点密度 LOD0 需确认是否必要，数值见 sceneFacts）",
            "核查 WPO 材质复杂度与是否投射阴影（WPO+Masked 阴影投射体是 VSM 失效主因）",
            "评估 SingleLayerWaterDepthPrepass 与 SLW::Draw 的分开成本",
        ],
        "visualRisk": "降低水面细节会损失波浪真实感与反射质量；关闭阴影会明显影响水面观感",
        "missingEvidence": "水面网格 LOD 配置、WPO 材质指令数、阴影投射设置、相机距离",
        "experiment": "临时降低水面 LOD/关闭 WPO 阴影，A/B 对比 GPU 成本与视觉质量",
    },
    "VolumetricCloud": {
        "principle": (
            "体积云为光线步进采样，成本随云体积分辨率、采样步数、阴影步进与更新频率增长；"
            "仅在云可见时渲染。"
        ),
        "measures": [
            "核查体积云分辨率与采样步数(r.VolumetricCloud.*)",
            "核查云阴影是否启用及其步进成本",
            "评估云更新频率/是否可按需降低",
        ],
        "visualRisk": "降低云分辨率/采样会导致云块状化、噪声、光影变平",
        "missingEvidence": "体积云材质与采样配置、云阴影开关、覆盖屏幕比例",
        "experiment": "降低云采样步数/分辨率，A/B 对比成本与天空观感",
    },
    "Substrate": {
        "principle": (
            "Substrate 是材质系统，MaterialClassification 及着色复杂度影响 BasePass 与"
            "前向着色成本；成本随材质指令数与像素覆盖率增长。"
        ),
        "measures": [
            "核查 Substrate 材质复杂度（指令数、节点数）",
            "核查 MaterialClassification 是否在每个像素执行",
            "评估高成本材质在屏幕覆盖范围",
        ],
        "visualRisk": "简化材质会削弱材质表现力与细节",
        "missingEvidence": "Substrate 材质指令数、分类开销、屏幕覆盖率",
        "experiment": "对最高成本 Substrate 材质做简化对比，记录 BasePass/着色成本变化",
    },
    "Lumen": {
        "principle": (
            "Lumen GI 由表面缓存、屏幕探针、辐射缓存与反射组成；成本随场景动态性、"
            "探针密度与更新频率增长，且空闲时缓存重建会抬高单帧成本。"
        ),
        "measures": [
            "核查 r.Lumen.* 质量档位（ScreenProbeGather / SurfaceCache / Reflections）",
            "核查辐射缓存(UpdateWorldRadianceCaches)更新频率",
            "评估是否可用 Lumen 低档/局部化 GI 替代全场景 GI",
        ],
        "visualRisk": "降低 Lumen 质量会导致 GI 噪声、间接光变平、反射模糊",
        "missingEvidence": "r.Lumen.* 当前档位、动态物体数量、探针密度",
        "experiment": "逐项降低 Lumen 档位，A/B 对比 GI 质量与 GPU 成本",
    },
    "Lighting": {
        "principle": (
            "Deferred 光照 + 阴影投影 + 光栅化 Pass 成本随灯光数量与阴影重叠增长；"
            "不批处理灯光(UnbatchedLights)会额外增加成本。"
        ),
        "measures": [
            "核查场景灯光数量与阴影投射灯数量（数值见 sceneFacts）",
            "核查 UnbatchedLights 是否由移动光/非静态光引起",
            "评估阴影分辨率与阴影距离",
        ],
        "visualRisk": "减少灯光/阴影会影响光照层次与氛围",
        "missingEvidence": "灯光类型/移动性、阴影分辨率、阴影距离",
        "experiment": "逐灯关闭阴影，A/B 对比光照成本与观感",
    },
    "VirtualShadowMap": {
        "principle": (
            "VSM 按页分配阴影，成本随阴影投射体数量、页更新与失效(Invalidation)增长；"
            "WPO/动态几何会频繁失效页。"
        ),
        "measures": [
            "核查 Shadow.Virtual 页大小与缓存设置",
            "核查 WPO 投射体导致的失效频率(Shadow.Virtual.ProcessInvalidationsGPU)",
            "评估非 Nanite 投射体的 VSM 成本（投射体配置见 sceneFacts）",
        ],
        "visualRisk": "降低 VSM 分辨率会导致阴影边缘锯齿与细节损失",
        "missingEvidence": "VSM 失效统计、页分辨率、投射体列表",
        "experiment": "记录 VSM 失效统计 + 页分配，A/B 对比静态化投射体后的成本",
    },
    "Nanite": {
        "principle": (
            "Nanite 虚拟化几何按簇流式渲染；成本随可见 Nanite 簇数量与流式更新增长。"
            "当视口未渲染 Nanite 几何时其成本接近 0（是否如此见 sceneFacts 的组件配置）。"
        ),
        "measures": [
            "确认场景是否真正需要 Nanite（Nanite 与非 Nanite 组件占比见 sceneFacts）",
            "若后续引入 Nanite 几何，再评估 Nanite 簇/流式成本",
        ],
        "visualRisk": "无（无 Nanite 成本时无需优化）",
        "missingEvidence": "是否有计划启用 Nanite 的几何体",
        "experiment": "无（Nanite 成本可忽略时标记 UNKNOWN 而非强行建议）",
    },
}


def _scene_facts(scene_structure):
    """Extract scene-structure facts from the MCP summaries (no hardcoded
    scene-specific numbers anywhere in the recommendation knowledge base)."""
    shadow = (scene_structure or {}).get("shadow_summary") or {}
    shadow_sum = shadow.get("summary") or {}
    basepass = (scene_structure or {}).get("basepass_summary") or {}
    basepass_sum = basepass.get("summary") or {}
    return {
        "shadowCastingLightCount": shadow_sum.get("shadowCastingLightCount"),
        "wpoCasterCount": shadow_sum.get("wpoCasterCount"),
        "maskedCasterCount": shadow_sum.get("maskedCasterCount"),
        "shadowCasterComponentCount": shadow_sum.get("shadowCasterComponentCount"),
        "meshComponentCount": basepass_sum.get("meshComponentCount"),
        "nonNaniteConfiguredComponentCount": basepass_sum.get("nonNaniteConfiguredComponentCount"),
        "naniteConfiguredComponentCount": basepass_sum.get("naniteConfiguredComponentCount"),
    }


def generate_recommendations(pass_analysis, scene_structure, target_fps):
    """Generate priority-ordered recommendations from measured pass costs.

    Only the passes actually present in the ranking (with real measured cost)
    get a recommendation; Nanite (near-zero cost) is included only to explain
    it is NOT a cost (never a forced recommendation). Scene-structure facts are
    injected from the actual evidence, never hardcoded."""
    families = (pass_analysis or {}).get("keyPassFamilies") or []
    # order by measured cost descending
    ordered = sorted(families, key=lambda f: -(f.get("peakPerFrameInclMs") or 0))

    scene_facts = _scene_facts(scene_structure)

    recs = []
    priority = 0
    for fam in ordered:
        name = fam.get("family")
        kb = RECOMMENDATION_KB.get(name)
        cost = fam.get("peakPerFrameInclMs")
        if kb is None or cost is None:
            continue
        # Nanite with near-zero cost is informational only, not a recommendation
        if name == "Nanite" and cost < 0.05:
            continue
        priority += 1
        recs.append({
            "priority": priority,
            "investigationTarget": "%s (峰值每帧 inclusive %.3f ms)" % (name, cost),
            "evidenceReference": [
                "gpu_pass_cost_ranking_v2.keyPassFamilies[family=%s]" % name,
                "peakTimer=%s" % fam.get("peakTimer"),
            ],
            "sceneFacts": scene_facts,
            "principle": kb["principle"],
            "candidateMeasures": kb["measures"],
            "visualQualityRisk": kb["visualRisk"],
            "missingEvidence": kb["missingEvidence"],
            "recommendedExperiment": kb["experiment"],
            # classification is finalized by build_quantitative_diagnosis (it
            # alone knows the budget / bottleneck hypothesis), default high_cost.
            "classification": "high_cost",
        })
    # cap to the most relevant 8
    return recs[:8]


def build_quantitative_diagnosis(csv_path, pass_analysis, scene_structure, target_fps):
    """Full T2+T3 output from the evidence paths."""
    csv_timing = read_csv_timing(csv_path)
    budget = diagnose_budget(csv_timing, pass_analysis, target_fps)
    # observed structure facts (from MCP summaries)
    shadow = (scene_structure or {}).get("shadow_summary") or {}
    basepass = (scene_structure or {}).get("basepass_summary") or {}
    budget["categories"]["observed"] = [
        {"fact": "shadowCasterComponentCount",
         "value": (shadow.get("summary") or {}).get("shadowCasterComponentCount")},
        {"fact": "wpoCasterCount", "value": (shadow.get("summary") or {}).get("wpoCasterCount")},
        {"fact": "maskedCasterCount", "value": (shadow.get("summary") or {}).get("maskedCasterCount")},
        {"fact": "meshComponentCount", "value": (basepass.get("summary") or {}).get("meshComponentCount")},
        {"fact": "nonNaniteConfiguredComponentCount", "value": (basepass.get("summary") or {}).get("nonNaniteConfiguredComponentCount")},
    ]
    recs = generate_recommendations(pass_analysis, scene_structure, target_fps)
    # Mark recommendations whose family is the budget's bottleneck hypothesis.
    hypo_families = {h["family"] for h in budget["categories"]["bottleneckHypothesis"]}
    for rec in recs:
        family = rec["investigationTarget"].split(" ")[0]
        if family in hypo_families:
            rec["classification"] = "bottleneck_hypothesis"
    return {
        "reportType": "taagent_quantitative_diagnosis",
        "targetFps": target_fps,
        "budget": budget,
        "recommendations": recs,
    }


# ---------------------------------------------------------------------------
# CLI (optional)
# ---------------------------------------------------------------------------

def main(argv=None):
    import argparse
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(description="Stage21.6 performance advisor")
    p.add_argument("--csv", default=None)
    p.add_argument("--pass-analysis", required=True)
    p.add_argument("--target-fps", type=float, required=True)
    p.add_argument("--output", default=None)
    args = p.parse_args(argv)

    with open(args.pass_analysis, encoding="utf-8") as f:
        pass_analysis = json.load(f)
    scene = {}
    result = build_quantitative_diagnosis(args.csv, pass_analysis, scene, args.target_fps)
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    b = result["budget"]
    print("targetFps=%s budgetMs=%s frameScope=%s compliance=%s credible=%s"
          % (args.target_fps, b["budgetMs"], b["frameScope"],
             b["complianceStatus"], b["complianceCredible"]))
    print("highCost:", [h["family"] for h in b["categories"]["highCost"]])
    print("bottleneckHypothesis:", [h["family"] for h in b["categories"]["bottleneckHypothesis"]])
    if b.get("bottleneckReason"):
        print("bottleneckReason:", b["bottleneckReason"])
    for r in result["recommendations"]:
        print("  [%d] %s" % (r["priority"], r["investigationTarget"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
