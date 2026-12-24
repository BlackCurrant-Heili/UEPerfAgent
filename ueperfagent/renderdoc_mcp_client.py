"""RenderDoc MCP stdio JSON-RPC 2.0 client.

Speaks the renderdoc-mcp wire protocol (newline-delimited JSON-RPC 2.0 over
stdin/stdout, binary mode on Windows):

  initialize            -> result.protocolVersion / capabilities / serverInfo
  notifications/initialized  (no response; sets the server's initialized flag)
  tools/call            -> result.content[0].text is a JSON-string payload
                           (or result.isError == true on tool failure)

This is a thin transport adapter: it does NOT interpret the tool payloads, it
returns the parsed JSON object for the caller (renderdoc_forensics_executor) to
interpret. The exe path is resolved from TAAGENT_RENDERDOC_MCP_EXE (env or
taagent_config.json renderdocMcpExe), falling back to the bundled default.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _DIR)


def _default_exe():
    try:
        import taagent_config as _cfg
        return _cfg.RENDERDOC_MCP_EXE
    except (ImportError, AttributeError):
        return None


class RenderDocMcpError(Exception):
    """A tool-level error (result.isError) or transport failure."""


class RenderDocMcpClient:
    def __init__(self, exe_path=None, protocol_version="2025-06-18",
                 timeout_s=60.0):
        self.exe_path = exe_path or _default_exe()
        if not self.exe_path:
            raise RenderDocMcpError(
                "renderdoc-mcp exe not configured (set TAAGENT_RENDERDOC_MCP_EXE)")
        self.protocol_version = protocol_version
        self.timeout_s = timeout_s
        self._proc = None
        self._next_id = 1
        self._initialized = False

    # -- lifecycle ---------------------------------------------------------
    def connect(self):
        if self._proc is not None:
            return self
        self._proc = subprocess.Popen(
            [self.exe_path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._request("initialize", {
            "protocolVersion": self.protocol_version,
            "capabilities": {},
            "clientInfo": {"name": "ueperfagent", "version": "1.0.0"},
        })
        self._notify("notifications/initialized", {})
        self._initialized = True
        return self

    def close(self):
        if self._proc is None:
            return
        try:
            self._proc.stdin.close()
        except Exception:
            pass
        try:
            self._proc.terminate()
        except Exception:
            pass
        try:
            self._proc.wait(timeout=5)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        self._proc = None
        self._initialized = False

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    # -- JSON-RPC framing --------------------------------------------------
    def _write(self, msg):
        line = json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n"
        self._proc.stdin.write(line)
        self._proc.stdin.flush()

    def _read_line(self):
        raw = self._proc.stdout.readline()
        if not raw:
            raise RenderDocMcpError("renderdoc-mcp closed stdout unexpectedly")
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return None
        return json.loads(text)

    def _request(self, method, params):
        req_id = self._next_id
        self._next_id += 1
        self._write({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        while True:
            msg = self._read_line()
            if msg is None:
                continue
            if msg.get("id") != req_id:
                continue
            if "error" in msg:
                raise RenderDocMcpError(
                    "RPC error %s: %s" % (msg["error"].get("code"), msg["error"].get("message")))
            return msg.get("result")

    def _notify(self, method, params):
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    # -- tools/call --------------------------------------------------------
    def call_tool(self, name, arguments=None):
        if not self._initialized:
            raise RenderDocMcpError("client not initialized (call connect() first)")
        result = self._request("tools/call", {
            "name": name, "arguments": arguments or {}})
        content = result.get("content") or []
        if result.get("isError"):
            text = content[0].get("text", "") if content else ""
            raise RenderDocMcpError("tool %s failed: %s" % (name, text))
        if not content:
            return None
        text = content[0].get("text", "")
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError:
            # non-JSON string payload (unexpected); return as-is for the caller
            return text


def open_capture(client, path):
    return client.call_tool("open_capture", {"path": path})


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default=None)
    p.add_argument("--capture", default=None)
    p.add_argument("--tool", default="get_capture_info")
    p.add_argument("--args", default="{}")
    args = p.parse_args()
    with RenderDocMcpClient(exe_path=args.exe) as c:
        if args.capture:
            print(json.dumps(open_capture(c, args.capture), ensure_ascii=False, indent=2))
        print(json.dumps(c.call_tool(args.tool, json.loads(args.args)), ensure_ascii=False, indent=2))
