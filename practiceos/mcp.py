"""A minimal MCP client over stdio, tools only.

No server's tool schemas go in the prompt. The model sees server names, asks for a server's tool list when it
needs one, and calls a tool by name. An EMR vendor's MCP server, a fax service's, a browser for payer portals:
each is one entry in mcp.json, in the same shape as Claude Desktop's file.
"""
import json
import os
import queue
import subprocess
import threading

from . import home

PROTOCOL = "2025-06-18"
_live = {}


class Server:
    def __init__(self, name, spec):
        env = {**os.environ, **_env_file(name), **spec.get("env", {})}
        self.proc = subprocess.Popen([spec["command"], *spec.get("args", [])], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
        self.inbox, self.next_id, self.lock = queue.Queue(), 0, threading.Lock()
        threading.Thread(target=self._pump, daemon=True).start()
        self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                "clientInfo": {"name": "practiceos", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _pump(self):
        for line in self.proc.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                pass
        self.inbox.put(None)

    def _send(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params, timeout=120):
        with self.lock:
            self.next_id += 1
            mid = self.next_id
            self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
            while True:
                msg = self.inbox.get(timeout=timeout)
                if msg is None:
                    raise RuntimeError("the server exited")
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise RuntimeError(msg["error"].get("message", str(msg["error"])))
                    return msg.get("result", {})

    def close(self):
        self.proc.terminate()


def _env_file(name):
    out, f = {}, home.path("connectors", f"{name}.env")
    if os.path.exists(f):
        for line in open(f):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                out[k] = v
    return out


def server(name):
    if name not in _live:
        specs = home.servers()
        if name not in specs:
            raise KeyError(f"no server {name!r} in mcp.json; there are: {', '.join(specs) or 'none'}")
        _live[name] = Server(name, specs[name])
    return _live[name]


def tools(name):
    """One line per tool, then the full schema only on request: `mcp <server> <tool>` with no args."""
    got = server(name).rpc("tools/list", {}).get("tools", [])
    return "\n".join(f"{t['name']}: {(t.get('description') or '').splitlines()[0][:160] if t.get('description') else ''}"
                     for t in got)


def schema(name, tool):
    for t in server(name).rpc("tools/list", {}).get("tools", []):
        if t["name"] == tool:
            return json.dumps(t.get("inputSchema", {}))
    raise KeyError(f"{name} has no tool {tool!r}")


def call(name, tool, args):
    r = server(name).rpc("tools/call", {"name": tool, "arguments": args or {}})
    text = "\n".join(c.get("text", json.dumps(c)) for c in r.get("content", []))
    return ("ERROR: " if r.get("isError") else "") + text


def close_all():
    for s in _live.values():
        s.close()
    _live.clear()
