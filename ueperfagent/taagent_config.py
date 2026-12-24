# -*- coding: utf-8 -*-
"""TAAgent release — central path + environment configuration.

All install-time paths resolve HERE, so the read-only diagnosis code carries
no hardcoded project / engine / absolute-path assumption.  Priority:
environment variable > taagent_config.json (next to this module) > derived
default.

Environment variables (highest priority):
  TAAGENT_UNREALINSIGHTS_EXE   absolute path to UnrealInsights.exe
  TAAGENT_UE_ENGINE_ROOT       UE engine root (e.g. F:/UnrealEngine/...)
  TAAGENT_MCP_BASE_URL         Unreal MCP server base URL (default http://127.0.0.1)
  TAAGENT_MCP_PORT             Unreal MCP server port (default 8000)
  TAAGENT_MCP_URL_PATH         Unreal MCP URL path (default /mcp)
  TAAGENT_OUTPUT_BASE          output root for diagnosis runs
"""
import json
import os

# ---- tools dir (the directory containing this module) ----
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- optional JSON config file (next to this module) ----
_CONFIG_PATH = os.path.join(TOOLS_DIR, "taagent_config.json")
_config = {}
if os.path.isfile(_CONFIG_PATH):
    try:
        # utf-8-sig tolerates a UTF-8 BOM (PowerShell Set-Content writes one)
        with open(_CONFIG_PATH, encoding="utf-8-sig") as _f:
            _config = json.load(_f)
    except (ValueError, OSError):
        _config = {}


def _env(name):
    return os.environ.get(name) or None


# ---- Unreal Insights executable ----
# Explicit env / config wins; otherwise None (the provider probes its own
# candidate list, which the user can also extend via env).
UNREALINSIGHTS_EXE = _env("TAAGENT_UNREALINSIGHTS_EXE") \
    or _config.get("unrealInsightsExe") or None

# ---- UE engine root (optional; used by install/check scripts) ----
UE_ENGINE_ROOT = _env("TAAGENT_UE_ENGINE_ROOT") \
    or _config.get("ueEngineRoot") or None

# ---- RenderDoc MCP stdio client exe ----
RENDERDOC_MCP_EXE = _env("TAAGENT_RENDERDOC_MCP_EXE") \
    or _config.get("renderdocMcpExe") or None

# ---- Unreal MCP HTTP bridge ----
MCP_BASE_URL = _env("TAAGENT_MCP_BASE_URL") \
    or _config.get("mcpBaseUrl") or "http://127.0.0.1"
MCP_PORT = int(_env("TAAGENT_MCP_PORT") or _config.get("mcpPort") or 8000)
MCP_URL_PATH = _env("TAAGENT_MCP_URL_PATH") \
    or _config.get("mcpUrlPath") or "/mcp"


def mcp_url():
    return "%s:%d%s" % (MCP_BASE_URL, MCP_PORT, MCP_URL_PATH)


# ---- output base ----
# Default: <tools_dir>/../Saved/ueperfagent/runs, i.e. the hosting UE project's
# Saved dir when installed under <project>/ueperfagent.
_default_output = os.path.normpath(os.path.join(
    TOOLS_DIR, "..", "Saved", "ueperfagent", "runs"))
OUTPUT_BASE = _env("TAAGENT_OUTPUT_BASE") \
    or _config.get("outputBase") or _default_output
