"""`pos serve`: the agent behind the OpenAI chat completions API, so any front end (a staff chat page, a phone
system, an EMR sidebar) can talk to it. One session per `user`; only the last user message is new.

It needs POS_SERVE_KEY, and it listens on 127.0.0.1 unless --host says otherwise. Put TLS in front of it.
"""
import hmac
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import home
from .agent import Agent

_sessions, _locks = {}, {}


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if p.get("type") == "text")


class Handler(BaseHTTPRequestHandler):
    cfg = None

    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authed(self):
        got = self.headers.get("authorization", "").removeprefix("Bearer ").strip()
        return hmac.compare_digest(got, os.environ.get("POS_SERVE_KEY", ""))

    def do_GET(self):
        if not self.authed():
            return self.reply(401, {"error": {"message": "bad key"}})
        if self.path.rstrip("/") == "/v1/models":
            return self.reply(200, {"object": "list", "data": [{"id": "practiceos", "object": "model"}]})
        self.reply(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if not self.authed():
            return self.reply(401, {"error": {"message": "bad key"}})
        if self.path.rstrip("/") != "/v1/chat/completions":
            return self.reply(404, {"error": {"message": "not found"}})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
            user = str(req.get("name") or req.get("user") or "staff")
            prompt = text_of([m for m in req["messages"] if m["role"] == "user"][-1]["content"])
        except (ValueError, KeyError, IndexError):
            return self.reply(400, {"error": {"message": "need messages with a user message"}})
        lock = _locks.setdefault(user, threading.Lock())
        with lock:  # one turn at a time per person
            if user not in _sessions or req.get("new_session"):
                _sessions[user] = Agent(self.cfg, user=user)
            agent = _sessions[user]
            try:
                answer = agent.turn(prompt)
            except Exception as e:
                return self.reply(502, {"error": {"message": f"{type(e).__name__}: {e}"}})
        self.reply(200, {
            "id": f"chatcmpl-{agent.sid}", "object": "chat.completion", "created": int(time.time()),
            "model": "practiceos", "choices": [{"index": 0, "finish_reason": "stop",
                                                "message": {"role": "assistant", "content": answer}}],
            "usage": {"prompt_tokens": agent.usage["in"], "completion_tokens": agent.usage["out"],
                      "total_tokens": agent.usage["in"] + agent.usage["out"]}})

    def log_message(self, fmt, *args):  # no request lines on stderr: they are noise, and paths can carry ids
        pass


def serve(port=8740, host="127.0.0.1"):
    if not os.environ.get("POS_SERVE_KEY"):
        raise SystemExit("set POS_SERVE_KEY: every request must carry it as a Bearer token")
    Handler.cfg = home.load_cfg()
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"practiceOS on http://{host}:{port}/v1/chat/completions")
    srv.serve_forever()
