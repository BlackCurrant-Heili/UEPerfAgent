# -*- coding: utf-8 -*-
"""Stage 19.2F1-G - Production bridge module-name binding (frozen runner).

The frozen Stage 19.2 runner (run_optimization_mutation_authorization.py,
spec 100c) imports its ONE trusted production bridge under the fixed
module name `unreal_mcp_bridge` (PRODUCTION_BRIDGE_MODULE; no
caller-selectable bridge module exists).  F1-D delivered the production
bridge IMPLEMENTATION as ue_mcp_http_bridge.py (the module whose
connect() -> bridge.call_tool shape the frozen provider consumes).

This module is the minimal name binding:
  - every public name of the F1-D implementation is re-exported
    verbatim (no logic of its own, cannot drift);
  - the ONE adaptation the frozen runner requires: the runner does
    `bridge = module.connect()` and expects the bridge OBJECT itself,
    while the F1-D module-level connect() returns the tuple
    `(bridge, info)` (info = connection metadata).  connect() here
    returns only the bridge; failures raise UeMcpBridgeError exactly
    as the implementation raises them - never swallowed, so the
    runner's fail-closed "bridge unavailable" path is preserved.

ZERO MUTATION: no code path here beyond the re-export/adaptation; the
bound implementation only ever sends initialize /
notifications/initialized / tools/list / tools/call / DELETE (F1-D
wire contract).
"""

from ue_mcp_http_bridge import (  # noqa: F401  re-export only
    DEFAULT_BASE_URL,
    DEFAULT_PORT,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_URL_PATH,
    UeMcpBridgeError,
    UeMcpHttpBridge,
)

_connect_impl = __import__(
    "ue_mcp_http_bridge", fromlist=["connect"]).connect


def connect(base_url=DEFAULT_BASE_URL, port=DEFAULT_PORT,
            url_path=DEFAULT_URL_PATH,
            timeout_seconds=DEFAULT_TIMEOUT_SECONDS, transport=None):
    """Frozen-runner call shape: returns the bridge OBJECT (the F1-D
    implementation's (bridge, info) tuple is split; info is dropped -
    the frozen runner consumes only the bridge).  Transport failures
    raise UeMcpBridgeError verbatim."""
    bridge, _info = _connect_impl(
        base_url=base_url, port=port, url_path=url_path,
        timeout_seconds=timeout_seconds, transport=transport)
    return bridge
