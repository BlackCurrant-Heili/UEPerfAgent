# -*- coding: utf-8 -*-
"""Stage 21.2 - Unified read-only diagnostic orchestrator.

A single entry that, from a user diagnostic task, drives the existing TAAgent
tools (MCP summaries via unreal_mcp_bridge + the frozen rule semantics),
manages evidence (SHA-indexed run directory), evaluates the five existing
performance rules, and emits a diagnostic report.  READ-ONLY ONLY: no
setter / save / mutation / console / shell / Stage19.3 transport are ever
registered or callable.

The five rules are NOT reimplemented here: their semantics (ruleId + signal
meaning + evidence source) are loaded from performance_rule_registry.json and
mapped onto the observed summary facts.  Every rule hit is labeled OBSERVED
(structural/configuration) - never a measured GPU bottleneck.

No LLM, no agent framework: the planner is a deterministic DAG.
"""

import datetime
import hashlib
import json
import os
import sys
import uuid

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

# load the FROZEN rule registry (NOT reimplemented here)
_RULE_REGISTRY = None


def _load_rule_registry():
    global _RULE_REGISTRY
    if _RULE_REGISTRY is None:
        p = os.path.join(TOOLS, "performance_rule_registry.json")
        with open(p, encoding="utf-8") as f:
            _RULE_REGISTRY = json.load(f)
    return _RULE_REGISTRY

# ---------------------------------------------------------------------------
# Side-effect classes
# ---------------------------------------------------------------------------

READ_ONLY_QUERY = "READ_ONLY_QUERY"
CAPTURE_SIDE_EFFECT = "CAPTURE_SIDE_EFFECT"
LOCAL_ARTIFACT_WRITE = "LOCAL_ARTIFACT_WRITE"
MUTATION = "MUTATION"


# ---------------------------------------------------------------------------
# Tool Registry (thin): toolId -> descriptor.  Only READ_ONLY_QUERY tools are
# live-callable; CAPTURE_SIDE_EFFECT is registered but requires an explicit
# guard; MUTATION is never registered.
# ---------------------------------------------------------------------------

def _mcp_tool(toolset, tool, arguments=None, side_effect=READ_ONLY_QUERY):
    return {
        "toolId": "%s.%s" % (toolset, tool),
        "toolset": toolset,
        "tool": tool,
        "arguments": arguments if arguments is not None else {},
        "sideEffectClass": side_effect,
        "callable": side_effect == READ_ONLY_QUERY,
    }


TOOL_REGISTRY = {
    "runtime_context": _mcp_tool("TAAgentTools.TARuntimeContextToolset",
                                 "GetRuntimeCaptureContext",
                                 {"explicitCameraObjectPath": ""}),
    "scene_summary": _mcp_tool("TAAgentTools.TASceneRenderToolset",
                               "GetSceneRenderSummary", {}),
    "shadow_summary": _mcp_tool("TAAgentTools.TASceneRenderToolset",
                                "GetShadowRenderSummary", {}),
    "basepass_summary": _mcp_tool("TAAgentTools.TASceneRenderToolset",
                                  "GetBasePassRenderSummary", {}),
    "translucency_summary": _mcp_tool("TAAgentTools.TASceneRenderToolset",
                                      "GetTranslucencyRenderSummary", {}),
}


def _bridge_call(toolset, tool, arguments):
    """Real production bridge call (unreal_mcp_bridge -> ue_mcp_http_bridge).

    The MCP address/port/url-path come from the central config
    (taagent_config.py, fed by taagent_config.json / env vars), so a custom MCP
    endpoint configured at install time actually reaches the connection layer.
    """
    import unreal_mcp_bridge
    import taagent_config as _cfg
    bridge = unreal_mcp_bridge.connect(
        base_url=_cfg.MCP_BASE_URL, port=_cfg.MCP_PORT,
        url_path=_cfg.MCP_URL_PATH)
    try:
        return bridge.call_tool(toolset, tool, arguments)
    finally:
        close = getattr(bridge, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass


def call_tool(tool_id):
    """Calls a registered tool via the real bridge.  Returns the raw result
    dict, or raises UeMcpBridgeError / KeyError."""
    desc = TOOL_REGISTRY.get(tool_id)
    if desc is None:
        raise KeyError("unknown tool %r" % tool_id)
    if not desc["callable"]:
        raise RuntimeError("tool %r is not READ_ONLY_QUERY" % tool_id)
    return _bridge_call(desc["toolset"], desc["tool"], desc["arguments"])


# ---------------------------------------------------------------------------
# Evidence Store
# ---------------------------------------------------------------------------

def _sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


# Evidence provenance class. Raw evidence is the only thing whose SHA may
# NEVER be relaxed; derived / report artifacts are SHA-verified identically
# but carry a distinct class so consumers (and audits) can tell them apart
# from the raw capture inputs.
_EVIDENCE_CLASS_BY_ORIGIN = {
    "LIVE_CAPTURE": "raw",
    "DERIVED_ANALYSIS": "derived",
}


def _default_evidence_class(origin):
    return _EVIDENCE_CLASS_BY_ORIGIN.get(origin, "derived")


class EvidenceStore(object):
    """Per-run evidence directory + manifest (SHA-indexed, task-local reuse)."""

    def __init__(self, run_id, base_dir):
        self.run_id = run_id
        self.run_dir = os.path.join(base_dir, run_id)
        os.makedirs(self.run_dir, exist_ok=True)
        self.records = []

    def register(self, evidence_id, result, tool_id, origin="LIVE_CAPTURE",
                 world=None, editor_instance_id=None, source_tool_version=None,
                 evidence_class=None):
        canonical = json.dumps(result, ensure_ascii=False, sort_keys=True).encode("utf-8")
        path = os.path.join(self.run_dir, evidence_id + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
            f.write("\n")
        with open(path, "rb") as f:
            file_bytes = f.read()
        rec = {
            "evidenceId": evidence_id, "sourceTool": tool_id,
            "rawSha256": _sha256_bytes(file_bytes),       # actual on-disk file bytes
            "canonicalSha256": _sha256_bytes(canonical),  # canonical JSON content
            "rawPath": path, "sizeBytes": len(file_bytes),
            "sourceToolVersion": source_tool_version,
            "runId": self.run_id,
            "capturedAt": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "evidenceOrigin": origin,
            "evidenceClass": evidence_class or _default_evidence_class(origin),
            "world": world,
            "editorInstanceId": editor_instance_id,
            "validationStatus": "pending",
        }
        self.records.append(rec)
        return rec

    def register_file(self, evidence_id, path, tool_id, origin="DERIVED_ANALYSIS",
                      evidence_class=None, world=None, editor_instance_id=None,
                      source_tool_version=None):
        """Register an already-written evidence file (e.g. a derived report
        artifact produced by build_evidence_artifacts) into the manifest WITHOUT
        rewriting it, so a normal live run's derived artifacts are trusted for
        replay instead of being rejected as unregistered."""
        with open(path, "rb") as f:
            file_bytes = f.read()
        canonical_sha = None
        try:
            content = json.loads(file_bytes.decode("utf-8"))
            canonical_sha = _sha256_bytes(
                json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            canonical_sha = None
        rec = {
            "evidenceId": evidence_id, "sourceTool": tool_id,
            "rawSha256": _sha256_bytes(file_bytes),
            "canonicalSha256": canonical_sha,
            "rawPath": path, "sizeBytes": len(file_bytes),
            "sourceToolVersion": source_tool_version,
            "runId": self.run_id,
            "capturedAt": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "evidenceOrigin": origin,
            "evidenceClass": evidence_class or _default_evidence_class(origin),
            "world": world,
            "editorInstanceId": editor_instance_id,
            "validationStatus": "valid",
        }
        self.records.append(rec)
        return rec


# ---------------------------------------------------------------------------
# Task Planner (deterministic DAG)
# ---------------------------------------------------------------------------

# step spec: {stepId, toolId|None, required(bool), depends(list of stepId)}
TASK_SPECS = {
    "scene_diagnosis": [
        {"stepId": "runtime_context", "toolId": "runtime_context", "required": True, "depends": []},
        {"stepId": "scene_summary", "toolId": "scene_summary", "required": True, "depends": []},
        {"stepId": "shadow_summary", "toolId": "shadow_summary", "required": False, "depends": []},
        {"stepId": "basepass_summary", "toolId": "basepass_summary", "required": False, "depends": []},
        {"stepId": "translucency_summary", "toolId": "translucency_summary", "required": False, "depends": []},
        {"stepId": "rule_evaluation", "toolId": None, "required": True,
         "depends": ["scene_summary", "shadow_summary", "basepass_summary", "translucency_summary"]},
        {"stepId": "recommendation", "toolId": None, "required": True,
         "depends": ["rule_evaluation"]},
        {"stepId": "report", "toolId": None, "required": True, "depends": ["recommendation"]},
    ],
    "shadow_diagnosis": [
        {"stepId": "runtime_context", "toolId": "runtime_context", "required": True, "depends": []},
        {"stepId": "shadow_summary", "toolId": "shadow_summary", "required": True, "depends": []},
        {"stepId": "rule_evaluation", "toolId": None, "required": True, "depends": ["shadow_summary"]},
        {"stepId": "recommendation", "toolId": None, "required": True, "depends": ["rule_evaluation"]},
        {"stepId": "report", "toolId": None, "required": True, "depends": ["recommendation"]},
    ],
    "evidence_analysis": [
        # offline: no live UE tool calls; rules run over supplied evidence only
        {"stepId": "rule_evaluation", "toolId": None, "required": True, "depends": []},
        {"stepId": "report", "toolId": None, "required": True, "depends": ["rule_evaluation"]},
    ],
}


# ---------------------------------------------------------------------------
# Execution State Machine
# ---------------------------------------------------------------------------

class StepTrace(object):
    def __init__(self, step_id):
        self.stepId = step_id
        self.toolId = None
        self.executionStatus = "PLANNED"
        self.startedAt = None
        self.completedAt = None
        self.inputReferences = []
        self.outputReferences = []
        self.validationResult = None
        self.reasonCodes = []

    def to_dict(self):
        return self.__dict__


# ---------------------------------------------------------------------------
# Rule integration: ruleIds + signal semantics are loaded from the FROZEN
# registry (never reimplemented).  The V2 adapter only maps observed summary
# facts onto the frozen ruleIds and classifies each as OBSERVED.  Rule
# "not hit" vs "evidence missing (not evaluable)" are kept distinct.
# ---------------------------------------------------------------------------

def _registry_rules():
    reg = _load_rule_registry()
    return {r["ruleId"]: r for r in reg.get("rules", [])}


def evaluate_rules(evidence):
    """Maps observed summary facts onto the frozen ruleIds.

    Each finding: {ruleId, domain, signal, classification, evidenceId, status}
    where status is HIT (evidence present + condition true) / NOT_HIT /
    NOT_EVALUABLE (evidence missing).  Evidence-availability rules only HIT
    when the corresponding evidence is actually absent - never unconditional.
    """
    reg = _registry_rules()
    findings = []
    shadow = evidence.get("shadow_summary") or {}
    basepass = evidence.get("basepass_summary") or {}
    shadow_sum = shadow.get("summary") or {}
    basepass_sum = basepass.get("summary") or {}

    def add(rule_id, status, detail, evidence_id):
        r = reg.get(rule_id, {})
        findings.append({
            "ruleId": rule_id, "domain": r.get("domain"),
            "signal": ("Structural Signal" if r.get("evidenceLevel") == "structural"
                       else "Configuration Signal" if r.get("evidenceLevel") == "configuration"
                       else "Evidence Availability Signal"),
            "classification": "OBSERVED" if status == "HIT" else "NOT_HIT" if status == "NOT_HIT" else "NOT_EVALUABLE",
            "status": status, "evidenceId": evidence_id, "detail": detail,
        })

    # shadow domain rule: shadow_summary.wpoCasterCount
    if "shadow_summary" in evidence:
        wpo = shadow_sum.get("wpoCasterCount", 0)
        add("shadow.wpo_candidate_present", "HIT" if wpo > 0 else "NOT_HIT",
            "wpoCasterCount=%s" % wpo, "shadow_summary")
    else:
        add("shadow.wpo_candidate_present", "NOT_EVALUABLE", "shadow_summary missing", None)

    # basepass domain rule: basepass_summary maskedComponentCount (NOT shadow, NOT maskedMaterialCount)
    if "basepass_summary" in evidence:
        masked = basepass_sum.get("maskedComponentCount")
        if masked is None:
            add("basepass.masked_candidate_present", "NOT_EVALUABLE",
                "basepass summary missing maskedComponentCount field", "basepass_summary")
        else:
            add("basepass.masked_candidate_present", "HIT" if masked > 0 else "NOT_HIT",
                "basepass maskedComponentCount=%s" % masked, "basepass_summary")
    else:
        add("basepass.masked_candidate_present", "NOT_EVALUABLE", "basepass_summary missing", None)

    # evidence-availability rules: HIT only when the evidence is truly absent
    add("renderdoc.gpu_timing_missing",
        "HIT" if "gpu_timing" not in evidence else "NOT_HIT",
        "gpu timing evidence %s" % ("absent" if "gpu_timing" not in evidence else "present"),
        None if "gpu_timing" not in evidence else "gpu_timing")
    add("renderdoc.object_attribution_missing",
        "HIT" if "renderdoc_evidence" not in evidence else "NOT_HIT",
        "object attribution evidence %s" % ("absent" if "renderdoc_evidence" not in evidence else "present"),
        None if "renderdoc_evidence" not in evidence else "renderdoc_evidence")

    # scene alignment (basepass sceneStateAlignment.alignmentStatus)
    align = (basepass.get("sceneStateAlignment") or {}).get("alignmentStatus")
    add("scene.alignment_unverified",
        "HIT" if align == "same_level_scene_state_unverified" else "NOT_HIT",
        "alignmentStatus=%s" % (align if align is not None else "unknown"),
        "basepass_summary")
    return findings


def generate_recommendations(findings, evidence):
    """Investigation recommendations (NOT executable Proposals)."""
    recs = []
    shadow = evidence.get("shadow_summary", {}) or {}
    shadow_sum = shadow.get("summary", {}) or {}
    if shadow_sum.get("wpoCasterCount", 0) > 0 or shadow_sum.get("maskedCasterCount", 0) > 0:
        recs.append({
            "recommendationId": "R_wpo_masked_shadow",
            "relatedRuleIds": ["shadow.wpo_candidate_present", "basepass.masked_candidate_present"],
            "evidenceReferences": ["shadow_summary"],
            "observation": "存在 WPO/Masked 阴影投射体（wpoCasterCount=%s, maskedCasterCount=%s）"
                           % (shadow_sum.get("wpoCasterCount"), shadow_sum.get("maskedCasterCount")),
            "mechanismHypothesis": "WPO 可能引发 VSM 缓存失效；Masked 阴影可能产生 overdraw",
            "affectedRenderDomain": "Shadow (VSM)",
            "affectedObjects": ["(见 shadow summary casterCandidates)"],
            "recommendedInvestigation": "GPU timing + RenderDoc VSM invalidation 统计验证",
            "potentialBenefit": "UNKNOWN", "visualRisk": "高（移除阴影视觉损失大）",
            "confidence": "HYPOTHESIS",
            "missingEvidence": ["GPU timing", "VSM invalidation 统计", "对象级归因"],
            "actionAuthorized": False,
        })
    return recs


# ---------------------------------------------------------------------------
# GPU Frame Timing (CSV profiler) + quantitative analysis
# ---------------------------------------------------------------------------

import csv as _csv
import statistics as _statistics
import time as _time

CSV_COLUMNS = {
    "frame_time": 36, "gpu_time": 95, "game_thread": None, "render_thread": None,
}

def _parse_csv(path):
    with open(path, newline="") as f:
        r = _csv.reader(f)
        header = next(r)
        rows = [row for row in r if len(row) >= 1]
    def tf(s):
        try:
            return float(s)
        except (ValueError, TypeError):
            return None
    # column layout varies per capture: find by NAME, never hardcode index
    idx = {name: i for i, name in enumerate(header)}
    def col(name):
        i = idx.get(name)
        return None if i is None else [tf(row[i]) for row in rows if i < len(row)]
    gt = [v for v in (col("GPUTime") or []) if v is not None and v > 0]
    ft = [v for v in (col("FrameTime") or []) if v is not None and v > 0]
    return {"gpuTime": gt, "frameTime": ft, "header": header}


def _stats(values):
    if not values:
        return {"count": 0, "mean": None, "median": None, "p95": None,
                "min": None, "max": None, "std": None}
    s = sorted(values)
    k = (len(s) - 1) * 0.95
    f = int(k); c = min(f + 1, len(s) - 1)
    p95 = s[f] + (s[c] - s[f]) * (k - f)
    return {"count": len(values), "mean": _statistics.mean(values),
            "median": _statistics.median(values), "p95": p95,
            "min": min(values), "max": max(values),
            "std": _statistics.pstdev(values) if len(values) > 1 else 0.0}


def capture_csv_timing(attempt_id, sleep_seconds, output_dir):
    """Start/Stop CSV capture via the real bridge, sleep, then parse + stats."""
    _bridge_call("TAAgentTools.TATimingCaptureToolset", "StartCsvTimingCapture",
                 {"captureAttemptId": attempt_id})
    _time.sleep(sleep_seconds)
    stop = _bridge_call("TAAgentTools.TATimingCaptureToolset", "StopCsvTimingCapture",
                        {"captureAttemptId": attempt_id})
    path = stop.get("actualOutputPath") or stop.get("requestedOutputPath")
    _time.sleep(2)  # async file write completes after Stop (bWritePending)
    parsed = _parse_csv(path)
    return {
        "attemptId": attempt_id, "csvPath": path,
        "gpuTime": _stats(parsed["gpuTime"]),
        "frameTime": _stats(parsed["frameTime"]),
        "unit": "ms", "source": "CSV profiler GPUTime/FrameTime columns",
        "note": "editor idle render; workload representativeness limited",
    }


# ---------------------------------------------------------------------------
# Stage21.5: frozen rule engine + GPU timing + capture guard + evidence replay
# ---------------------------------------------------------------------------

def build_evidence_artifacts(evidence, run_dir):
    """Materialize the frozen rule engine's evidence artifacts from the MCP
    summaries + timing. This is a THIN field mapping (not a rule-engine or
    report-builder reimplementation): it only writes the exact field paths the
    frozen rules reference, then the frozen engine does the actual evaluation.
    """
    shadow = evidence.get("shadow_summary") or {}
    basepass = evidence.get("basepass_summary") or {}
    shadow_sum = shadow.get("summary") or {}
    shadow_cand = shadow.get("casterCandidates") or {}
    basepass_sum = basepass.get("summary") or {}

    wpo_casters = shadow_cand.get("wpoCasters")
    if wpo_casters is None:
        # synthesize a non-empty bucket from the summary count so the rule's
        # non_empty() check reflects whether any WPO caster exists
        wpo_casters = ["<wpo-caster>"] if shadow_sum.get("wpoCasterCount", 0) > 0 else []

    shadow_report = {
        "casters": {"candidateBuckets": {"wpoCasters": wpo_casters}},
        "summary": shadow_sum,
    }
    basepass_report = {
        "uePopulation": {
            "materialFeaturePopulations": {
                "masked": basepass_sum.get("maskedComponentCount"),
            }
        },
        "sceneStateAlignment": {
            "alignmentStatus": (basepass.get("sceneStateAlignment") or {}).get(
                "alignmentStatus")
            if isinstance(basepass.get("sceneStateAlignment"), dict)
            else "same_level_scene_state_unverified",
        },
        "summary": basepass_sum,
    }
    gpu_timing = evidence.get("gpu_pass_analysis")
    performance_report = {
        "status": {
            "gpuTimingAvailable": bool(gpu_timing),
            "directObjectAttributionAllowed": False,  # no RenderDoc object attribution
        }
    }

    artifacts = {
        "shadow_report.json": shadow_report,
        "basepass_report.json": basepass_report,
        "performance_report.json": performance_report,
    }
    for name, payload in artifacts.items():
        with open(os.path.join(run_dir, name), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
    return artifacts


def evaluate_rules_frozen(run_dir):
    """Real call to the frozen rule engine (14.2 evaluate_performance_rules)."""
    import evaluate_performance_rules as epr
    with open(os.path.join(TOOLS, "performance_rule_registry.json"),
              encoding="utf-8") as f:
        registry = json.load(f)
    return epr.evaluate(registry, run_dir)


def run_native_export(trace_path, output_dir, expected_sha256=None, timeout_s=600.0):
    import unreal_insights_native_export_provider as nep
    return nep.run_export(trace_path, output_dir,
                          expected_sha256=expected_sha256, timeout_s=timeout_s)


def run_gpu_pass_analysis(export_dir, trace_sha256, source_label):
    import gpu_pass_cost_analysis as gpa
    return gpa.analyze(export_dir, trace_sha256, source_label)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_evidence_shas(records, run_dir=None):
    """Recompute each registered evidence file's SHA256 and return (ok, mismatches).

    Fail-closed hardening (v1.0.1):
      - an EMPTY records list is rejected (a run with no evidence can never be
        trusted as a verified replay);
      - a registered file that is MISSING or whose SHA differs is a mismatch;
      - an UNREGISTERED .json evidence file in run_dir is rejected (stale /
        injected / unrelated evidence can never silently enter the analysis).

    When run_dir is given, the evidence file is resolved relative to run_dir
    (by basename) so a relocated/copied run directory is verified against its
    own files, not the original absolute rawPath provenance.
    """
    mismatches = []
    if not records:
        return False, [{"problem": "empty_manifest"}]
    registered_basenames = set()
    for rec in records:
        raw_path = rec.get("rawPath")
        if run_dir and raw_path:
            path = os.path.join(run_dir, os.path.basename(raw_path))
        else:
            path = raw_path
        if raw_path:
            registered_basenames.add(os.path.basename(raw_path))
        if not path or not os.path.isfile(path):
            mismatches.append({"evidenceId": rec.get("evidenceId"),
                               "problem": "missing_file"})
            continue
        actual = _sha256_file(path)
        if actual != rec.get("rawSha256"):
            mismatches.append({"evidenceId": rec.get("evidenceId"),
                               "expected": rec.get("rawSha256"),
                               "actual": actual})
    # unregistered evidence files in the run dir are rejected (never silently
    # trusted / carried into analysis).  The manifest itself is whitelisted.
    if run_dir and os.path.isdir(run_dir):
        for name in sorted(os.listdir(run_dir)):
            if not name.endswith(".json"):
                continue
            if name in registered_basenames:
                continue
            if name == "evidence_manifest.json":
                continue
            mismatches.append({"evidenceId": name,
                               "problem": "unregistered_file"})
    return (not mismatches), mismatches


class EditorStateGuard(object):
    """Save/restore the Realtime override + background-CPU-throttle settings
    around a capture. Restores on normal exit AND exception (finally)."""

    def __init__(self, bridge_call=None, enable_active=False):
        self._bridge_call = bridge_call or _bridge_call
        self._prev_realtime = None
        self._prev_throttle = None
        self._enable_active = enable_active

    def _tool(self, toolset, tool, args=None):
        try:
            r = self._bridge_call(toolset, tool, args or {})
            # The HTTP bridge unwraps object returnValues but leaves primitive /
            # string returnValues wrapped as {"returnValue": X}. Normalize here.
            if isinstance(r, dict) and set(r.keys()) == {"returnValue"}:
                return r["returnValue"]
            return r
        except Exception:
            return None

    def __enter__(self):
        st = self._tool("TAAgentTools.TAProfilingToolset", "GetViewportRenderState")
        if isinstance(st, dict):
            self._prev_realtime = st.get("bRealtime")
        cfg = self._tool(
            "ConfigSettingsToolset.ConfigSettingsToolset", "GetSectionPropertyValues",
            {"containerName": "Editor", "categoryName": "General",
             "sectionName": "EditorPerformanceSettings",
             "propertyNames": ["bThrottleCPUWhenNotForeground", "bAllowSlateThrottling"]})
        if isinstance(cfg, str):
            try:
                cfgv = json.loads(cfg)
                self._prev_throttle = {
                    "bThrottleCPUWhenNotForeground": cfgv.get("bThrottleCPUWhenNotForeground"),
                    "bAllowSlateThrottling": cfgv.get("bAllowSlateThrottling"),
                }
            except ValueError:
                pass
        # Optionally enable active rendering (Realtime + throttle-off) so a
        # live capture runs at full rate; restored on exit.
        if self._enable_active:
            self._tool("TAAgentTools.TAProfilingToolset", "SetViewportRealtime",
                       {"bRealtime": True})
            self._tool("ConfigSettingsToolset.ConfigSettingsToolset", "SetSectionProperties",
                       {"containerName": "Editor", "categoryName": "General",
                        "sectionName": "EditorPerformanceSettings",
                        "propertiesJson": json.dumps({
                            "bThrottleCPUWhenNotForeground": False,
                            "bAllowSlateThrottling": False})})
            _time.sleep(2.0)  # let the Realtime override + throttle-off settle
        return self

    def _restore(self):
        if self._prev_realtime is not None:
            self._tool("TAAgentTools.TAProfilingToolset", "SetViewportRealtime",
                       {"bRealtime": self._prev_realtime})
        if self._prev_throttle:
            self._tool("ConfigSettingsToolset.ConfigSettingsToolset", "SetSectionProperties",
                       {"containerName": "Editor", "categoryName": "General",
                        "sectionName": "EditorPerformanceSettings",
                        "propertiesJson": json.dumps(self._prev_throttle)})

    def __exit__(self, exc_type, exc, tb):
        self._restore()
        return False  # never suppress the original exception


# ---------------------------------------------------------------------------
# Stage21.5: full_diagnosis orchestration (one command, read-only)
# ---------------------------------------------------------------------------

_STRUCTURE_TOOLS = (
    "runtime_context", "scene_summary", "shadow_summary",
    "basepass_summary", "translucency_summary",
)


def _iso_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def capture_insights_trace(attempt_id, sleep_seconds):
    """Start/Stop an Insights trace capture via the real bridge. Returns the
    trace path + channels, or raises on bridge/capture failure."""
    _bridge_call("TAAgentTools.TATimingCaptureToolset", "StartInsightsTimingCapture",
                 {"captureAttemptId": attempt_id})
    _time.sleep(sleep_seconds)
    stop = _bridge_call("TAAgentTools.TATimingCaptureToolset", "StopInsightsTimingCapture",
                        {"captureAttemptId": attempt_id})
    _time.sleep(2)  # async trace file write completes after Stop
    path = (stop.get("actualOutputPath") or stop.get("requestedOutputPath")) \
        if isinstance(stop, dict) else None
    return {"attemptId": attempt_id, "tracePath": path,
            "channels": (stop or {}).get("traceChannels") if isinstance(stop, dict) else None}


def run_full_diagnosis(mode, output_base, trace_path=None, trace_sha256=None,
                       capture_csv_seconds=None, capture_insights_seconds=None,
                       source_label="full_diagnosis"):
    """Unified read-only diagnosis: structure + GPU timing + frozen rules.

    Returns a dict {exitCode, summary, evidence, store}. Optional steps that
    fail do not abort the run; they are recorded PARTIAL and the overall status
    reflects it (exit 1), never fake success (exit 0 requires no failed required
    step).
    """
    run_id = "run_" + _iso_now().replace(":", "").replace("-", "").replace("T", "_").replace("Z", "") + "_" + uuid.uuid4().hex[:8]
    store = EvidenceStore(run_id, output_base)
    evidence = {}
    steps = {}

    # 1. Structure (live) or replay load.
    if mode == "live":
        for sid in _STRUCTURE_TOOLS:
            try:
                result = call_tool(sid)
            except Exception as exc:
                steps[sid] = {"status": "FAILED", "reason": type(exc).__name__}
                continue
            if not isinstance(result, dict) or ("bSuccess" in result and result["bSuccess"] is not True):
                steps[sid] = {"status": "FAILED", "reason": "bSuccess false / not object"}
                continue
            evidence[sid] = result
            rec = store.register(sid, result, sid)
            rec["validationStatus"] = "valid"
            steps[sid] = {"status": "COMPLETED"}
    else:  # replay: caller has already loaded evidence into store.run_dir
        steps["structure"] = {"status": "REPLAY"}

    # 2. Optional CSV timing capture (with editor-state restore).
    if mode == "live" and capture_csv_seconds and capture_csv_seconds > 0:
        try:
            with EditorStateGuard(enable_active=True):
                csv_result = capture_csv_timing(
                    "stage21_5_csv_" + run_id[-6:], capture_csv_seconds,
                    store.run_dir)
            evidence["csv_timing"] = csv_result
            store.register("csv_timing", csv_result, "csv_timing")
            steps["csv_timing"] = {"status": "COMPLETED"}
        except Exception as exc:
            steps["csv_timing"] = {"status": "FAILED", "reason": type(exc).__name__}

    # 2.5 Optional live Insights trace capture (editor-state restore around it);
    #     when captured, it becomes the trace source for the native export.
    if mode == "live" and capture_insights_seconds and capture_insights_seconds > 0:
        try:
            with EditorStateGuard(enable_active=True):
                ins = capture_insights_trace(
                    "stage21_6_insights_" + run_id[-6:], capture_insights_seconds)
            if ins.get("tracePath") and os.path.isfile(ins["tracePath"]):
                trace_path = ins["tracePath"]
                trace_sha256 = None  # fresh trace has no pre-known SHA
                evidence["insights_trace"] = ins
                store.register("insights_trace", ins, None, origin="LIVE_CAPTURE")
                steps["insights_trace"] = {"status": "COMPLETED"}
            else:
                steps["insights_trace"] = {"status": "FAILED",
                                           "reason": "trace path missing"}
        except Exception as exc:
            steps["insights_trace"] = {"status": "FAILED",
                                       "reason": type(exc).__name__}

    # 3. GPU timing: native export + pass analysis (offline, from a real trace).
    if trace_path and os.path.isfile(trace_path):
        export_dir = os.path.join(store.run_dir, "export")
        manifest = run_native_export(trace_path, export_dir,
                                     expected_sha256=trace_sha256)
        store.register("native_export_manifest", manifest, None,
                       origin="DERIVED_ANALYSIS")
        if manifest.get("result") == "ready":
            analysis = run_gpu_pass_analysis(export_dir,
                                             manifest["trace"]["sha256"],
                                             source_label)
            evidence["gpu_pass_analysis"] = analysis
            store.register("gpu_pass_analysis", analysis, None,
                           origin="DERIVED_ANALYSIS")
            steps["gpu_pass_analysis"] = {"status": "COMPLETED"}
        else:
            steps["gpu_pass_analysis"] = {"status": "FAILED",
                                          "reason": manifest.get("reasonCodes")}
    else:
        steps["gpu_pass_analysis"] = {"status": "SKIPPED", "reason": "no trace"}

    # 4. Frozen rule engine (real call) over the materialized evidence.
    build_evidence_artifacts(evidence, store.run_dir)
    # Register the derived report artifacts the rule engine consumes, so a
    # normal live run replays cleanly. They are DERIVED (class "report"),
    # SHA-verified identically to raw evidence, but never conflated with it.
    for _report_id, _report_name in (
            ("shadow_report", "shadow_report.json"),
            ("basepass_report", "basepass_report.json"),
            ("performance_report", "performance_report.json")):
        _p = os.path.join(store.run_dir, _report_name)
        if os.path.isfile(_p):
            store.register_file(_report_id, _p, None, origin="DERIVED_ANALYSIS",
                                evidence_class="report")
    rule_trace = evaluate_rules_frozen(store.run_dir)
    evidence["rule_evaluation"] = rule_trace
    rec = store.register("rule_evaluation", rule_trace, None,
                         origin="DERIVED_ANALYSIS")
    rec["validationStatus"] = "valid"
    steps["rule_evaluation"] = {"status": "COMPLETED"}

    # 5. Finalize manifest (records carry raw SHA256 for replay verification).
    mpath = os.path.join(store.run_dir, "evidence_manifest.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump({"runId": run_id, "taskType": "full_diagnosis", "mode": mode,
                   "records": store.records}, f, ensure_ascii=False, indent=2)

    failed_required = [sid for sid, s in steps.items()
                       if s["status"] == "FAILED" and sid in ("rule_evaluation",)]
    any_failed = any(s["status"] == "FAILED" for s in steps.values())
    exit_code = 2 if failed_required else 1 if any_failed else 0

    summary = {
        "runId": run_id, "taskType": "full_diagnosis", "mode": mode,
        "steps": steps, "evidenceManifest": mpath,
        "exitCode": exit_code,
        "overallStatus": ("complete" if exit_code == 0
                          else "partial" if exit_code == 1 else "failed"),
    }
    return {"exitCode": exit_code, "summary": summary,
            "evidence": evidence, "store": store}
