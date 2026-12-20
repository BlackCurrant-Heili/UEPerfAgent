# -*- coding: utf-8 -*-
"""Stage 19.2F - Minimal production bridge to the engine MCP server.

F1-D deliverable.  There is NO unreal_mcp_bridge in this environment
(measured: F1-C transport audit), so this module IS the production
bridge: a plain HTTP JSON-RPC client for the engine-official
ModelContextProtocol server (UE 5.8.1), exposing exactly:

    bridge = UeMcpHttpBridge(...)
    bridge.connect()                                  # initialize +
                                                      # notifications/initialized
    bridge.call_tool(toolset_name, tool_name, args)   # tools/call -> raw dict
    bridge.list_tools()
    bridge.close()

The frozen provider (optimization_precondition_provider.py) expects
`bridge_call(toolset, tool, arguments) -> dict` returning the raw
PascalCase 17-field facts dict - `call_tool` is exactly that callable.

Wire contract (every detail read from engine source this session,
recorded in Saved/TAAgent/_f1c_transport_audit.txt):

  - POST {base}/{url_path}  JSON-RPC 2.0, application/json.
    Defaults: http://127.0.0.1:8000/mcp
    (ModelContextProtocol.h:46 DefaultServerUrlPath "/mcp";
     ModelContextProtocolSettings.h:38 ServerPortNumber 8000).
  - `initialize` creates a session; the response carries the
    `Mcp-Session-Id` response header (ModelContextProtocolServer.cpp
    CreateJsonRpcResultResponse line 199-202).  initialize params are
    parsed with bStrictMode=false (case-insensitive, line 255), so
    standard MCP camelCase params are accepted.
  - Every post-initialize request MUST carry the `Mcp-Session-Id`
    request header: missing -> HTTP 400, unknown -> 404 (server cpp
    line 579-593).
  - `notifications/initialized` has no id and no JSON-RPC reply.
  - Ordinary (non-progress) tools/call replies with a SINGLE
    application/json response (server cpp line 924); progress streams
    (text/event-stream) are never requested here.
  - Tool result: {"content": [{"type": "text", "text": "<toolset json>"}]}
    (ModelContextProtocolToolResults.h MakeTextResult).
  - Eager-mode native tool name is "<ToolsetName>.<FunctionName>"
    (FunctionLibraryToolset.cpp line 85), i.e.
    TAAgentPreconditionTools.TAOptimizationPreconditionToolset.ReadOptimizationTargetState
  - F1-E measured the REAL engine server runs TOOL-SEARCH mode
    (bEnableToolSearch=true): tools/list carries only the three meta
    tools list_toolsets / describe_toolset / call_tool, and a toolset
    tool is dispatched through the meta call_tool with the exact
    snake_case arguments {"toolset_name", "tool_name", "arguments"}
    (ModelContextProtocolToolSearch.cpp FCallTool;
    ModelContextProtocolToolsetRegistryAdapter.cpp DispatchToolCall).
    connect() detects the mode from tools/list and call_tool routes
    accordingly; list_toolsets() / describe_toolset() expose the two
    discovery meta tools.

ZERO MUTATION: this module only ever sends initialize,
notifications/initialized, tools/list, tools/call and a session
DELETE.  It never sends any UE command, never touches the editor state
beyond read-only tool calls, and forwards nothing to the tool except
the caller-supplied read arguments.
"""

import json
import urllib.request
import urllib.error

DEFAULT_BASE_URL = "http://127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_URL_PATH = "/mcp"
DEFAULT_TIMEOUT_SECONDS = 30.0

MCP_PROTOCOL_VERSION = "2025-06-18"
CLIENT_NAME = "taagent-stage19-2"
CLIENT_VERSION = "19.2"

SESSION_HEADER = "Mcp-Session-Id"
CONTENT_TYPE_JSON = "application/json"

# Tool-search mode meta tools (F1-E measured live: the REAL engine
# server runs with bEnableToolSearch=true and registers exactly these
# three tools; names/input schemas read from
# ModelContextProtocolToolSearch.h/.cpp, dispatch from
# ModelContextProtocolToolsetRegistryAdapter.cpp DispatchToolCall)
META_LIST_TOOLSETS = "list_toolsets"
META_DESCRIBE_TOOLSET = "describe_toolset"
META_CALL_TOOL = "call_tool"


class UeMcpBridgeError(Exception):
    """All bridge failures surface as UeMcpBridgeError with a stable
    reason code.  The frozen provider catches Exception from the
    bridge callable and maps it to LIVE_PRECONDITION_CAPABILITY_UNAVAILABLE,
    so no failure here can ever be mistaken for a live fact."""

    def __init__(self, code, message):
        super(UeMcpBridgeError, self).__init__("%s: %s" % (code, message))
        self.code = code
        self.message = message


class _HttpTransport(object):
    """Real HTTP transport (urllib).  Injectable so the deterministic
    suite can replace it with an in-memory fake with the same
    post/delete signature."""

    def __init__(self, timeout_seconds):
        self.timeout_seconds = timeout_seconds

    def post(self, url, body_text, headers):
        request = urllib.request.Request(
            url, data=body_text.encode("utf-8"), method="POST")
        request.add_header("Content-Type", CONTENT_TYPE_JSON)
        for key, value in headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(
                    request, timeout=self.timeout_seconds) as response:
                status = response.status
                response_headers = {
                    key.lower(): value
                    for key, value in response.headers.items()
                }
                body = response.read().decode("utf-8", "replace")
                return status, response_headers, body
        except urllib.error.HTTPError as error:
            body = ""
            try:
                body = error.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            return error.code, {}, body
        except urllib.error.URLError as error:
            raise UeMcpBridgeError(
                "MCP_TRANSPORT_UNAVAILABLE", str(error.reason))
        except OSError as error:
            raise UeMcpBridgeError(
                "MCP_TRANSPORT_UNAVAILABLE", str(error))

    def delete(self, url, headers):
        request = urllib.request.Request(
            url, method="DELETE")
        for key, value in headers.items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(
                    request, timeout=self.timeout_seconds) as response:
                status = response.status
                body = response.read().decode("utf-8", "replace")
                return status, body
        except urllib.error.HTTPError as error:
            body = ""
            try:
                body = error.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            return error.code, body
        except urllib.error.URLError as error:
            raise UeMcpBridgeError(
                "MCP_TRANSPORT_UNAVAILABLE", str(error.reason))
        except OSError as error:
            raise UeMcpBridgeError(
                "MCP_TRANSPORT_UNAVAILABLE", str(error))


class UeMcpHttpBridge(object):
    """Minimal production MCP-over-HTTP bridge (F1-D)."""

    def __init__(self, base_url=DEFAULT_BASE_URL, port=DEFAULT_PORT,
                 url_path=DEFAULT_URL_PATH,
                 timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                 transport=None, protocol_version=MCP_PROTOCOL_VERSION):
        if not isinstance(base_url, str) or not base_url:
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "base_url must be a non-empty str")
        if not isinstance(port, int) or isinstance(port, bool) \
                or not 1 <= port <= 65535:
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "port must be an int in 1..65535")
        if not isinstance(url_path, str) or not url_path.startswith("/"):
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "url_path must start with '/'")
        self.base_url = base_url.rstrip("/")
        self.port = port
        self.url_path = url_path
        self.url = "%s:%d%s" % (self.base_url, port, url_path)
        self.transport = transport or _HttpTransport(timeout_seconds)
        self.protocol_version = protocol_version
        self._session_id = None
        self._connected = False
        self._request_counter = 0
        self._tools = None
        self._tool_search_mode = None  # set by connect() from tools/list

    # ------------------------------------------------------------------
    # state helpers

    def _next_id(self):
        self._request_counter += 1
        return self._request_counter

    def _require_connected(self):
        if not self._connected:
            raise UeMcpBridgeError(
                "MCP_SESSION_NOT_CONNECTED", "call connect() first")

    # ------------------------------------------------------------------
    # JSON-RPC primitives

    @staticmethod
    def _parse_rpc_error_body(body):
        """The engine bodies HTTP 4xx replies with a JSON-RPC error
        object (server cpp CompleteWithError -> CreateJsonRpcErrorResponse).
        Returns (code, message) or None when the body is not one."""
        try:
            message = json.loads(body)
        except ValueError:
            return None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return None
        error = message.get("error")
        if not isinstance(error, dict):
            return None
        return error.get("code"), error.get("message")

    def _raise_for_http_error(self, status, body, method):
        rpc_error = self._parse_rpc_error_body(body)
        if rpc_error is not None:
            code, text = rpc_error
            message = text if isinstance(text, str) else ""
            # unknown session id -> 404, missing header -> 400; both are
            # the engine's "start a new session" signals (server cpp
            # 579-593) and are surfaced as one reinit code
            if status == 404 or "Mcp-Session-Id" in message:
                raise UeMcpBridgeError(
                    "MCP_SESSION_REINIT_REQUIRED", message)
            raise UeMcpBridgeError(
                "MCP_RPC_ERROR_%s" % (code if code is not None else "?"),
                message)
        raise UeMcpBridgeError(
            "MCP_HTTP_ERROR", "HTTP %d on '%s'" % (status, method))

    def _rpc(self, method, params=None, expect_reply=True):
        payload = {"jsonrpc": "2.0", "method": method}
        if expect_reply:
            payload["id"] = self._next_id()
        if params is not None:
            payload["params"] = params
        body_text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        headers = {}
        if self._session_id:
            headers[SESSION_HEADER] = self._session_id
        status, response_headers, body = self.transport.post(
            self.url, body_text, headers)
        if not expect_reply:
            # notifications/initialized: any non-error status is fine;
            # the server replies 202 with no JSON-RPC body.
            if status >= 400:
                self._raise_for_http_error(status, body, method)
            return None
        if status >= 400:
            self._raise_for_http_error(status, body, method)
        try:
            message = json.loads(body)
        except ValueError:
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "non-JSON reply body on '%s'" % method)
        if not isinstance(message, dict):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "reply is not a JSON object")
        if message.get("jsonrpc") != "2.0":
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "reply jsonrpc != '2.0'")
        if "error" in message:
            error = message["error"]
            code = error.get("code") if isinstance(error, dict) else None
            text = error.get("message") if isinstance(error, dict) else None
            raise UeMcpBridgeError(
                "MCP_RPC_ERROR_%s" % (code if code is not None else "?"),
                text if text else "JSON-RPC error")
        if "result" not in message:
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "reply has neither result nor error")
        return message["result"], response_headers

    # ------------------------------------------------------------------
    # public surface (F1-D: connect() + call_tool)

    def connect(self):
        """initialize -> capture Mcp-Session-Id -> notifications/initialized
        -> tools/list.  Returns the connection info dict."""
        if self._connected:
            raise UeMcpBridgeError(
                "MCP_SESSION_ALREADY_CONNECTED",
                "close() before re-connecting")
        params = {
            "protocolVersion": self.protocol_version,
            "capabilities": {},
            "clientInfo": {
                "name": CLIENT_NAME,
                "title": CLIENT_NAME,
                "version": CLIENT_VERSION,
            },
        }
        result, headers = self._rpc("initialize", params)
        session_header = headers.get(SESSION_HEADER.lower())
        if not session_header:
            raise UeMcpBridgeError(
                "MCP_SESSION_MISSING_HEADER",
                "initialize reply carries no '%s' header" % SESSION_HEADER)
        self._session_id = session_header
        self._rpc("notifications/initialized", expect_reply=False)
        tools = self.list_tools()
        # F1-E measured: the real engine runs tool-search mode, which
        # registers the meta call_tool instead of the native
        # '<toolset>.<tool>' names (ModelContextProtocolToolsetRegistry
        # Adapter.cpp RegisterTools: the two modes are exclusive).
        tool_names = [tool.get("name") for tool in tools]
        self._tool_search_mode = META_CALL_TOOL in tool_names
        self._connected = True
        return {
            "protocolVersion": result.get("protocolVersion"),
            "serverInfo": result.get("serverInfo"),
            "sessionId": self._session_id,
            "toolCount": len(tools),
            "tools": tools,
            "toolSearchMode": self._tool_search_mode,
        }

    def list_tools(self):
        """tools/list -> the raw tools array (each tool a dict)."""
        result, _headers = self._rpc("tools/list")
        if not isinstance(result, dict) \
                or not isinstance(result.get("tools"), list):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "tools/list result has no 'tools' array")
        self._tools = result["tools"]
        return self._tools

    def _tool_result_text(self, result, label):
        """Validate the engine tool result shape (a single text content
        part - ModelContextProtocolToolResults.h MakeTextResult /
        MakeErrorResult) and return the text string.  Shape violations
        fail closed with MCP_PROTOCOL_INVALID; an isError result (the
        engine's tool-level error signal) raises MCP_TOOL_ERROR."""
        if not isinstance(result, dict):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "%s result is not an object" % label)
        if result.get("isError") is True:
            raise UeMcpBridgeError(
                "MCP_TOOL_ERROR",
                "tool reported isError: %s" % (result.get("content"),))
        content = result.get("content")
        if not isinstance(content, list) or len(content) != 1:
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "%s result content is not a 1-element array" % label)
        part = content[0]
        if not isinstance(part, dict) or part.get("type") != "text":
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "%s result content is not text content" % label)
        text = part.get("text")
        if not isinstance(text, str):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "%s result text is empty" % label)
        # an empty STRING text is legitimate for list_toolsets (the
        # zero-toolset catalog state, GetToolsetCatalogText returns
        # an empty FString); callers that need JSON fail closed on it
        # via their own parse step
        return text

    def call_tool(self, toolset_name, tool_name, arguments):
        """tools/call -> the raw tool result dict (the PascalCase
        17-field facts for the precondition tool).

        Eager mode: the native tool name '<toolset_name>.<tool_name>'
        (FunctionLibraryToolset.cpp line 85).  Tool-search mode (the
        mode the REAL engine runs, F1-E): routed through the meta
        call_tool with the exact snake_case arguments the engine
        FCallTool input schema requires (toolset_name / tool_name /
        arguments - ModelContextProtocolToolSearch.cpp).

        This is the exact `bridge_call(toolset, tool, arguments) -> dict`
        callable the frozen provider consumes; both modes return the
        same raw facts dict."""
        self._require_connected()
        if not isinstance(toolset_name, str) or not toolset_name:
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "toolset_name must be non-empty str")
        if not isinstance(tool_name, str) or not tool_name:
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "tool_name must be non-empty str")
        if not isinstance(arguments, dict):
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "arguments must be a dict")
        if self._tool_search_mode:
            params = {
                "name": META_CALL_TOOL,
                "arguments": {
                    "toolset_name": toolset_name,
                    "tool_name": tool_name,
                    "arguments": arguments,
                },
            }
        else:
            params = {
                "name": "%s.%s" % (toolset_name, tool_name),
                "arguments": arguments,
            }
        result, _headers = self._rpc("tools/call", params)
        text = self._tool_result_text(result, "tools/call")
        try:
            parsed = json.loads(text)
        except ValueError:
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "tool result text is not JSON: %r" % (text[:200],))
        if not isinstance(parsed, dict):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID", "tool result JSON is not an object")
        # engine tool-call contract (ToolsetRegistry JsonValueOrError.h:
        # { "returnValue"?: unknown, "error"?: string }); every toolset
        # tool runs through ObjectFunctionToolCall whose MakeResult
        # wraps the return value (ObjectFunctionToolCall.cpp lines
        # 516-520, F1-F live-verified).  Translate to the frozen bridge
        # contract: the raw facts dict, or MCP_TOOL_ERROR for a
        # tool-level execution error.  A non-dict returnValue passes
        # through untouched so the provider gate fails closed on it.
        if "error" in parsed:
            raise UeMcpBridgeError(
                "MCP_TOOL_ERROR",
                "tool execution error: %s" % (parsed.get("error"),))
        if isinstance(parsed.get("returnValue"), dict):
            return parsed["returnValue"]
        return parsed

    def list_toolsets(self):
        """Tool-search mode: the list_toolsets meta tool -> the engine
        toolset catalog text ('- <name>: <description>' lines,
        ModelContextProtocolToolsetRegistryAdapter.cpp
        GetToolsetCatalogText) parsed into a list of
        {'name', 'description'} dicts.  An empty catalog text is the
        legitimate zero-toolset state and yields [].  On an eager-mode
        server the engine answers tool-not-found (-32602)."""
        self._require_connected()
        result, _headers = self._rpc("tools/call", {
            "name": META_LIST_TOOLSETS,
            "arguments": {},
        })
        text = self._tool_result_text(result, "list_toolsets")
        entries = []
        for raw_line in text.split("\n"):
            line = raw_line.strip()
            if not line or not line.startswith("- "):
                continue
            body = line[2:].strip()
            if ":" in body:
                name, _, description = body.partition(":")
                name = name.strip()
                description = description.strip()
            else:
                name, description = body, ""
            if name:
                entries.append({"name": name,
                                "description": description})
        return entries

    def describe_toolset(self, toolset_name):
        """Tool-search mode: the describe_toolset meta tool -> the
        toolset's JSON schema as a dict.  An unknown toolset arrives
        as an engine isError result -> MCP_TOOL_ERROR (fail closed)."""
        self._require_connected()
        if not isinstance(toolset_name, str) or not toolset_name:
            raise UeMcpBridgeError(
                "MCP_ARGUMENT_INVALID", "toolset_name must be non-empty str")
        result, _headers = self._rpc("tools/call", {
            "name": META_DESCRIBE_TOOLSET,
            "arguments": {"toolset_name": toolset_name},
        })
        text = self._tool_result_text(result, "describe_toolset")
        try:
            parsed = json.loads(text)
        except ValueError:
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "describe_toolset text is not JSON: %r" % (text[:200],))
        if not isinstance(parsed, dict):
            raise UeMcpBridgeError(
                "MCP_PROTOCOL_INVALID",
                "describe_toolset JSON is not an object")
        return parsed

    def close(self):
        """Best-effort session teardown (DELETE).  Never raises on a
        dead server; resets local state either way."""
        try:
            if self._session_id:
                headers = {SESSION_HEADER: self._session_id}
                self.transport.delete(self.url, headers)
        except UeMcpBridgeError:
            pass
        self._session_id = None
        self._connected = False
        self._tools = None
        self._tool_search_mode = None


def connect(base_url=DEFAULT_BASE_URL, port=DEFAULT_PORT,
            url_path=DEFAULT_URL_PATH,
            timeout_seconds=DEFAULT_TIMEOUT_SECONDS, transport=None):
    """Module-level convenience: build + connect in one call."""
    bridge = UeMcpHttpBridge(
        base_url=base_url, port=port, url_path=url_path,
        timeout_seconds=timeout_seconds, transport=transport)
    info = bridge.connect()
    return bridge, info
