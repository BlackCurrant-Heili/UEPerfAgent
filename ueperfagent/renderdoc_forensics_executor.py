"""Stage28-T2 — RenderDoc automatic forensics EXECUTION chain.

Extends the Stage22 drilldown PLAN into a real execution: given a capture path,
drive the renderdoc-mcp tools to produce structured evidence:

  open_capture -> capture identity + SHA256
  list_counters -> counter metadata (type/unit/source)
  list_passes / get_pass_statistics -> pass structure
  list_events -> event tree / markers (pass-level names)
  list_draws -> draw selection (real event IDs + flags)
  fetch_counters (GPU Duration) -> per-draw replay timing
  get_pipeline_state / get_bindings -> pipeline/shader/resource evidence
  -> object identity (draw name -> owner) is UNKNOWN without draw-name tagging

Hard discipline:
  - Raw RDC SHA256 + capture/frame identity are recorded (never assumed).
  - Real event IDs + draw types are recorded (never cross-matched across
    captures).
  - Counter type/unit/source are recorded; GPU Duration is REPLAY timing and is
    NEVER conflated with the original Insights run timing (which lives in the
    separate pass_analysis evidence).
  - draw->object mapping stays UNKNOWN when draw names are empty (no fabrication
    from name similarity / triangle count / pass totals).
"""
from __future__ import annotations

import hashlib
import json
import os

# The forensics operation sequence (maps to renderdoc-mcp tool names).
OPERATIONS = {
    "open": "open_capture",
    "info": "get_capture_info",
    "counters": "list_counters",
    "passes": "list_passes",
    "pass_statistics": "get_pass_statistics",
    "events": "list_events",
    "draws": "list_draws",
    "draw_counters": "fetch_counters",
    "pipeline": "get_pipeline_state",
    "bindings": "get_bindings",
}


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _gpu_duration_counter_id(counters):
    for c in (counters or []):
        if c.get("name") == "GPU Duration":
            return c.get("id"), c
    return None, None


def _duration_ms(value, unit):
    """Normalize a counter value to milliseconds. GPU Duration is reported in
    seconds; other counters keep their native unit and are NOT converted."""
    if unit == "Seconds" and isinstance(value, (int, float)):
        return value * 1000.0
    return None


def _name_kind(name):
    """Classify a draw name. D3D12 indirect-draw argument descriptions (e.g.
    '[0] arg0: IndirectDrawIndexed(<6, 7>)') are NOT object identities -- they
    are driver-generated argument annotations and must not be treated as a
    draw->object signal. Returns 'object', 'indirect_arg', or 'empty'."""
    if not name:
        return "empty"
    stripped = name.strip()
    if stripped.startswith("[") and ("IndirectDraw" in stripped or "Draw(" in stripped or "Dispatch(" in stripped):
        return "indirect_arg"
    return "object"


def execute_forensics(client, capture_path, pass_analysis=None,
                      max_draws=64, fetch_pipeline=False):
    """Drive the renderdoc-mcp tools to produce structured forensics evidence.

    client: a RenderDocMcpClient (or any object exposing call_tool(name, args)).
    Returns the structured evidence dict. Raises RenderDocMcpError on failure.
    """
    import renderdoc_mcp_client as _rmc

    evidence = {
        "reportType": "taagent_renderdoc_forensics_evidence",
        "schemaVersion": 1,
        "capture": {
            "path": capture_path,
            "rdcSha256": _sha256_file(capture_path) if os.path.isfile(capture_path) else None,
        },
        "timing": {"insights": None, "renderdocReplay": None},
        "counterMetadata": None,
        "passes": [],
        "markers": [],
        "draws": [],
        "objectMapping": "UNKNOWN",
        "note": "",
    }

    info = client.call_tool(OPERATIONS["info"], {})
    evidence["capture"].update({
        "api": info.get("api"),
        "totalEvents": info.get("totalEvents"),
        "totalDraws": info.get("totalDraws"),
        "machineIdent": info.get("machineIdent"),
        "timestampBase": info.get("timestampBase"),
    })

    # Original run timing (Insights) is kept separate from RenderDoc replay.
    evidence["timing"]["insights"] = (pass_analysis or {}).get("quality") or None

    counters = client.call_tool(OPERATIONS["counters"], {}) or {}
    evidence["counterMetadata"] = counters.get("counters") or []
    duration_id, dur_meta = _gpu_duration_counter_id(evidence["counterMetadata"])
    evidence["timing"]["renderdocReplay"] = {
        "counterId": duration_id,
        "unit": dur_meta.get("unit") if dur_meta else None,
        "source": "renderdoc-mcp FetchCounters (GPU timestamp delta)",
        "available": duration_id is not None,
    }

    # Pass structure.
    passes = client.call_tool(OPERATIONS["passes"], {}) or {}
    evidence["passes"] = passes.get("passes", []) if isinstance(passes, dict) else []

    # Event tree markers (pass-level names).
    events = client.call_tool(OPERATIONS["events"], {"limit": 5000}) or {}
    markers = [e for e in (events.get("events", []) if isinstance(events, dict) else [])
               if e.get("flags") == "PushMarker" and e.get("name")]
    evidence["markers"] = [{"eventId": m.get("eventId"), "name": m.get("name")}
                           for m in markers]

    # Draw selection + per-draw GPU duration.
    draws_resp = client.call_tool(OPERATIONS["draws"], {"limit": 4294967295}) or {}
    draws = draws_resp.get("draws", []) if isinstance(draws_resp, dict) else draws_resp
    draws = (draws or [])[:max_draws]
    evidence["draws"] = []
    for d in draws:
        row = {
            "eventId": d.get("eventId"),
            "name": d.get("name") or "",
            "nameKind": _name_kind(d.get("name") or ""),
            "flags": d.get("flags"),
            "numIndices": d.get("numIndices"),
            "numInstances": d.get("numInstances"),
            "gpuDurationMs": None,
            "counterUnit": None,
        }
        if duration_id is not None:
            try:
                cnt = client.call_tool(OPERATIONS["draw_counters"], {
                    "eventId": d.get("eventId"),
                    "counterNames": ["GPU Duration"],
                }) or {}
                rows = cnt.get("rows") or []
                if rows and rows[0].get("value") is not None:
                    row["gpuDurationMs"] = _duration_ms(rows[0]["value"], rows[0].get("unit"))
                    row["counterUnit"] = rows[0].get("unit")
            except _rmc.RenderDocMcpError:
                row["gpuDurationMs"] = None  # counter unavailable -> UNKNOWN
        evidence["draws"].append(row)

    object_named = [d for d in evidence["draws"] if d.get("nameKind") == "object"]
    evidence["objectMapping"] = (
        "PARTIAL" if object_named and len(object_named) < len(evidence["draws"])
        else "FULL" if object_named and len(object_named) == len(evidence["draws"])
        else "UNKNOWN")
    evidence["note"] = (
        "no draw carries a UE object name (only empty or indirect-draw argument "
        "descriptions); draw->object mapping UNKNOWN. GPU Duration is real "
        "per-draw REPLAY timing but cannot yet be attributed to a UE actor.") \
        if not object_named else \
        "draws carry object names; draw->object mapping possible"

    # Optional pipeline/bindings evidence for the top draw.
    if fetch_pipeline and evidence["draws"]:
        top = max(evidence["draws"], key=lambda d: d["gpuDurationMs"] or 0.0)
        evidence["pipeline"] = client.call_tool(OPERATIONS["pipeline"],
                                                {"eventId": top["eventId"]}) or {}
        evidence["bindings"] = client.call_tool(OPERATIONS["bindings"],
                                                {"eventId": top["eventId"]}) or {}

    return evidence


def build_forensics_document(evidence, output_dir=None):
    """Serialize the structured evidence and (optionally) write it to disk."""
    doc = json.dumps(evidence, ensure_ascii=False, indent=2)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        path = os.path.join(output_dir, "renderdoc_forensics_evidence.json")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(doc + "\n")
        return path
    return doc


if __name__ == "__main__":
    import argparse
    import sys
    p = argparse.ArgumentParser()
    p.add_argument("--capture", required=True)
    p.add_argument("--exe", default=None)
    p.add_argument("--pass-analysis", default=None)
    p.add_argument("--output-dir", default=None)
    p.add_argument("--fetch-pipeline", action="store_true")
    args = p.parse_args()
    import renderdoc_mcp_client as rmc
    pa = None
    if args.pass_analysis and os.path.isfile(args.pass_analysis):
        with open(args.pass_analysis, encoding="utf-8") as f:
            pa = json.load(f)
    with rmc.RenderDocMcpClient(exe_path=args.exe) as client:
        client.call_tool("open_capture", {"path": args.capture})
        ev = execute_forensics(client, args.capture, pass_analysis=pa,
                               fetch_pipeline=args.fetch_pipeline)
    path = build_forensics_document(ev, args.output_dir)
    if path:
        print(path)
    else:
        print(json.dumps(ev, ensure_ascii=False, indent=2))
