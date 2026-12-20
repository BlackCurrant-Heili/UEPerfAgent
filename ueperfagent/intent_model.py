"""Stage24-T1 — natural-language intent model (deterministic normalizer).

Maps user language (Chinese + English) to a structured DiagnosticIntent. This
is a RULE-BASED normalizer, not an LLM: it is deterministic, reproducible, and
never bypasses controlled-execution / mutation authorization. The structured
intent is consumed by task_planner.py.

The intent fields:
  userGoal, targetScene, domains, targetFps, budgetConfig, visualQualityConstraints,
  requestedOutput, allowCapture, needHistoricalCases.
"""
from __future__ import annotations

import re

# Domain keyword table (Chinese + English). Order matters: more specific first.
_DOMAIN_KEYWORDS = {
    "shadow": ("阴影", "shadow", "vsm", "wpo", "castshadow", "cast_shadow", "虚拟阴影"),
    "water": ("水体", "水面", "singlelayerwater", "水", "ocean", "海洋"),
    "tsr": ("tsr", "temporal", "超分", "上采样", "抗锯齿"),
    "postprocess": ("后处理", "postprocess", "bloom", "dof", "景深", "运动模糊"),
    "cloud": ("体积云", "云", "cloud", "volumetric"),
    "lumen": ("lumen", "gi", "全局光照", "间接光", "光照"),
    "fps": ("fps", "帧率", "卡顿", "掉帧", "达不到", "不达标", "帧预算"),
    "object": ("选中", "对象", "actor", "组件", "材质", "选中对象", "选中的"),
    "substrate": ("substrate", "材质系统"),
    "nanite": ("nanite", "虚拟几何"),
    "basepass": ("basepass", "基底", "不透明", "opaque", "masked", "蒙版", "遮罩", "基底通道"),
    "foliage": ("植被", "草", "foliage", "grass", "pcg", "花草", "树木"),
    "translucency": ("半透明", "透明", "translucency", "translucent", "半透"),
}

# Captures / historical / output signals.
_CAPTURE_ALLOW = ("采集", "现场", "实时", "live", "capture", "现在", "当前场景")
_CAPTURE_DENY = ("回放", "历史", "离线", "replay", "离线分析", "不采集", "不要采集", "禁止采集", "别采集")
_HISTORY_SIGNAL = ("以前", "类似", "案例", "检索", "历史案例", "有没有", "查一下",
                    "历史", "回放", "离线", "历史证据")
_GENERAL_SIGNAL = ("性能", "诊断", "分析性能", "performance", "检查", "优化")
_OUTPUT_REPORT = ("报告", "分析", "诊断", "report")
_OUTPUT_ADVICE = ("建议", "优化", "方案", "advice", "怎么")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:fps|帧|帧率)", re.IGNORECASE)
_EXCLUDE_SIGNAL = ("不要", "不查", "跳过", "排除", "别查", "不检查", "别检查", "不看")


def _exclude_domains(lower):
    """Detect explicitly-excluded domains, e.g. "不要检查阴影" => exclude shadow.

    A negation signal within ~6 chars before a domain keyword marks the domain
    excluded (handles "不要检查X" / "排除X" / "跳过X" where a verb sits between)."""
    excluded = []
    for d, kws in _DOMAIN_KEYWORDS.items():
        for kw in kws:
            start = 0
            while True:
                idx = lower.find(kw, start)
                if idx < 0:
                    break
                window = lower[max(0, idx - 6):idx]
                if any(sig in window for sig in _EXCLUDE_SIGNAL):
                    excluded.append(d)
                    break
                start = idx + len(kw)
    return list(dict.fromkeys(excluded))


def parse_intent(text):
    """Deterministic NL -> DiagnosticIntent. Returns a dict (never raises)."""
    lower = text.lower()

    domains = [d for d, kws in _DOMAIN_KEYWORDS.items()
               if any(kw in lower for kw in kws)]
    excluded = _exclude_domains(lower)
    domains = [d for d in domains if d not in excluded]
    # "fps" is a budget domain, not a pass domain; keep it separate
    target_fps = None
    m = _FPS_RE.search(lower)
    if m:
        try:
            target_fps = float(m.group(1))
        except ValueError:
            target_fps = None

    allow_capture = any(kw in lower for kw in _CAPTURE_ALLOW) \
        and not any(kw in lower for kw in _CAPTURE_DENY)
    need_history = any(kw in lower for kw in _HISTORY_SIGNAL)
    general = any(kw in lower for kw in _GENERAL_SIGNAL)
    requested_output = []
    if any(kw in lower for kw in _OUTPUT_REPORT):
        requested_output.append("report")
    if any(kw in lower for kw in _OUTPUT_ADVICE):
        requested_output.append("advice")

    return {
        "schemaVersion": 1,
        "userGoal": text.strip(),
        "targetScene": None,  # resolved by the planner against the live editor
        "domains": domains,
        "excludeDomains": excluded,
        "targetFps": target_fps,
        "budgetConfig": {"budgets": [
            {"dimension": "frame", "target": round(1000.0 / target_fps, 3)}
        ]} if target_fps else None,
        "visualQualityConstraints": [],  # not parsed by the deterministic normalizer
        "requestedOutput": requested_output or ["report"],
        "allowCapture": allow_capture,
        "needHistoricalCases": need_history,
        "general": general,
    }


# Supported-intent gate: an intent with NO recognized domain and NO target FPS
# and NO object/history/general signal is "unsupported" (planner returns UNKNOWN).
def is_supported(intent):
    return bool(intent["domains"] or intent["targetFps"] or intent["needHistoricalCases"] or intent["general"])


if __name__ == "__main__":
    import json
    import sys
    for q in sys.argv[1:] or ["分析当前场景为什么达不到120FPS",
                              "重点检查阴影和WPO有没有性能风险",
                              "分析水体成本",
                              "检索以前有没有类似的阴影优化案例"]:
        print(q, "->", json.dumps(parse_intent(q), ensure_ascii=False))
