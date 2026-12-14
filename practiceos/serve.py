"""`pos serve`: the staff web app, its API, the watcher's intake, and the OpenAI chat completions API.

    /                      the web app (practiceos/web/index.html)
    /api/...               the web app's API; a staff token (`pos staff add`) as Bearer
    /v1/observe            events from the watcher extension; any staff token
    /v1/chat/completions   for other programs; POS_SERVE_KEY or a physician token
    /v1/doxy/<key>         doxy.me's backend capability: the call's lifecycle (visits.py); the practice's key

Browsers on other origins (a doxy.me app) are allowed when listed in config.json "cors_origins" or POS_CORS_ORIGINS
(comma-separated).

It listens on 127.0.0.1 unless --host says otherwise. Put TLS in front of it.
"""
import hmac
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import home, ladder, observe, onboarding, specs, staff, visits
from .agent import Agent

WEB = os.path.join(home.SRC, "web", "index.html")
_sessions, _locks = {}, {}


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if p.get("type") == "text")


def turn(user, prompt, new=False, cfg=None):
    """One agent turn for a person, one at a time per person, in their own session."""
    lock = _locks.setdefault(user, threading.Lock())
    with lock:
        if user not in _sessions or new:
            _sessions[user] = Agent(cfg or home.load_cfg(), user=user)
        agent = _sessions[user]
        return agent, agent.turn(prompt)


def card(job, j):
    return {"job": job, "title": j.get("title", job), "about": j.get("about", ""), "stage": j.get("stage", "watch"),
            "accuracy": ladder.accuracy(job), "observed_7d": ladder.observed(job), "next": ladder.next_step(job),
            "gate": dict(zip(("ok", "why"), specs.gate(job)))}


def item_view(i):
    return {k: i.get(k) for k in ("id", "job", "at", "summary", "detail", "patient")}


def activity(n=30):
    p = os.path.join(home.RECORDS, "calendar.log")
    out = []
    if os.path.exists(p):
        for block in open(p).read().split("## ")[1:]:
            head, _, body = block.partition("\n")
            body = body.strip()
            if body and body != "[SILENT]":
                out.append({"at": head[:16], "text": f"{head[17:]}: {body}"[:2000]})
    for rec in ladder.items("queue"):
        if rec.get("state") in ("done", "rejected", "failed"):
            out.append({"at": rec.get("decided_at", "")[:16].replace("T", " "),
                        "text": f"{rec['state'].title()} by {rec.get('by')}: {rec['summary']}"})
    return sorted(out, key=lambda x: x["at"], reverse=True)[:n]


class Handler(BaseHTTPRequestHandler):
    cfg = None

    # ---------- plumbing ----------
    def reply(self, code, obj, ctype="application/json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(data)))
        self.send_header("cache-control", "no-store")
        self.cors()
        if ctype.startswith("text/html"):
            self.send_header("content-security-policy", "default-src 'self'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'")
        self.end_headers()
        self.wfile.write(data)

    def allowed_origin(self):
        origin = self.headers.get("origin", "")
        allow = [o.strip().rstrip("/") for o in (os.environ.get("POS_CORS_ORIGINS", "").split(",") +
                                                  list((home.load_cfg() or {}).get("cors_origins", []))) if o.strip()]
        return origin if origin and origin.rstrip("/") in allow else None

    def cors(self):
        o = self.allowed_origin()
        if o:
            self.send_header("access-control-allow-origin", o)
            self.send_header("vary", "origin")

    def do_OPTIONS(self):
        if not self.allowed_origin():
            return self.reply(403, {"error": {"message": "origin not allowed"}})
        self.send_response(204)
        self.cors()
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.send_header("access-control-allow-headers", "authorization, content-type")
        self.send_header("access-control-max-age", "600")
        self.end_headers()

    def body(self):
        n = int(self.headers.get("content-length", 0))
        raw = self.rfile.read(n) if n else b""
        return raw

    def token(self):
        return self.headers.get("authorization", "").removeprefix("Bearer ").strip()

    def person(self):
        return staff.check(self.token())

    def route(self):
        path = self.path.split("?")[0]
        return re.sub(r"^/p/[\w-]+", "", path).rstrip("/") or "/"  # also behind the host's /p/<slug> prefix

    def fail(self, code, msg):
        return self.reply(code, {"error": {"message": msg}})

    def log_message(self, fmt, *args):  # no request lines: paths can carry ids
        pass

    # ---------- GET ----------
    def do_GET(self):
        r = self.route()
        if r in ("/", "/index.html"):
            if not os.path.exists(WEB):
                return self.reply(200, b"<p>practiceOS: the web app is missing (practiceos/web/index.html).</p>", "text/html")
            with open(WEB, "rb") as f:
                return self.reply(200, f.read(), "text/html; charset=utf-8")
        if r == "/healthz":
            return self.reply(200, {"ok": True})
        if r == "/v1/models":
            if not self.api_key_ok():
                return self.fail(401, "bad key")
            return self.reply(200, {"object": "list", "data": [{"id": "practiceos", "object": "model"}]})
        me = self.person()
        if not me:
            return self.fail(401, "ask your practice admin for your login link")
        cfg = home.load_cfg() or {}
        if r == "/api/me":
            return self.reply(200, {**me, "practice": cfg.get("practice", ""), "demo": bool(cfg.get("demo"))})
        if r == "/api/jobs":
            return self.reply(200, [card(k, v) for k, v in ladder.jobs().items()])
        if r == "/api/queue":
            return self.reply(200, [item_view(i) for i in ladder.pending("queue")])
        if r == "/api/shadow":
            return self.reply(200, [item_view(i) for i in ladder.pending("shadow")])
        if r == "/api/activity":
            return self.reply(200, activity())
        if r == "/api/setup":
            return self.reply(200, onboarding.view())
        if r == "/api/specs":
            out = []
            for res in specs.run():
                meta, body, _ = specs.read(home.path(res["page"]))
                out.append({**res, "job": meta.get("job"), "body": body.strip()})
            from . import evals
            out += [evals.as_page(f) for f in evals.cases()]
            out += [ladder.job_page(k) for k, v in ladder.jobs().items() if v.get("actions")]
            return self.reply(200, out)
        if r == "/api/discovered":
            from . import discover
            return self.reply(200, discover.view())
        if r == "/api/visits":
            return self.reply(200, visits.view())
        return self.fail(404, "not found")

    # ---------- POST ----------
    def do_POST(self):
        r = self.route()
        raw = self.body()
        if r == "/v1/chat/completions":
            return self.chat_completions(raw)
        m = re.fullmatch(r"/v1/doxy/([\w-]+)", r)
        if m:  # doxy.me's backend capability: no staff token, the practice's key in the path
            if not hmac.compare_digest(m.group(1), visits.settings()["key"]):
                return self.fail(404, "not found")
            try:
                req = json.loads(raw or b"{}")
                made = visits.on_event(str(req.get("type", "")), req.get("payload") or {})
            except (ValueError, TypeError) as e:
                return self.fail(400, str(e))
            return self.reply(200, {"type": "practiceos:ok", "payload": {"card": bool(made)}})
        me = self.person()
        if not me:
            return self.fail(401, "ask your practice admin for your login link")
        doc = me["role"] == "physician"
        try:
            if r == "/v1/observe":
                req = json.loads(raw or b"{}")
                n = observe.add_watch(req.get("device") or me["id"], req.get("events") or [])
                return self.reply(200, {"ok": True, "kept": n})
            if r == "/api/setup/upload":
                if not doc:
                    return self.fail(403, "only the physician can change setup")
                step = re.search(r"[?&]id=([\w-]+)", self.path)
                return self.reply(200, onboarding.upload(step.group(1) if step else "fees", raw.decode(errors="replace"), me["id"]))
            req = json.loads(raw or b"{}")
            m = re.fullmatch(r"/api/jobs/([\w-]+)/stage", r)
            if m:
                if not doc:
                    return self.fail(403, "only the physician moves a job")
                ladder.set_stage(m.group(1), req["stage"], me["id"])
                return self.reply(200, card(m.group(1), ladder.jobs()[m.group(1)]))
            m = re.fullmatch(r"/api/queue/(\w+)", r)
            if m:
                state, result = ladder.decide(m.group(1), req.get("action") == "approve", me["id"], req.get("note", ""))
                return self.reply(200, {"ok": state != "failed", "state": state, "result": result})
            m = re.fullmatch(r"/api/shadow/(\w+)", r)
            if m:
                ladder.grade(m.group(1), bool(req.get("correct")), me["id"], req.get("note", ""))
                return self.reply(200, {"ok": True})
            m = re.fullmatch(r"/api/discovered/(\w+)", r)
            if m:
                if not doc:
                    return self.fail(403, "only the owner makes a new job")
                from . import discover
                if req.get("action") == "dismiss":
                    discover.dismiss(m.group(1), me["id"])
                    return self.reply(200, {"ok": True})
                return self.reply(200, discover.accept(m.group(1), me["id"]))
            if r == "/api/visits/autopilot":
                return self.reply(200, visits.autopilot(bool(req.get("on")), me))
            m = re.fullmatch(r"/api/visits/(\w+)", r)
            if m:
                return self.reply(200, visits.decide(m.group(1), req.get("action", "send"), me,
                                                     req.get("changes"), req.get("client")))
            if r == "/api/specs/approve":
                if not doc:
                    return self.fail(403, "only the physician approves specs")
                if str(req["page"]).startswith("jobs/"):
                    ladder.approve_job(req["page"][5:], me["id"])
                elif str(req["page"]).startswith("evals/"):
                    from . import evals
                    evals.approve_case(req["page"], me["id"])
                else:
                    specs.approve_page(req["page"], me["id"])
                return self.reply(200, {"ok": True})
            if r == "/api/setup":
                if not doc:
                    return self.fail(403, "only the physician can change setup")
                return self.reply(200, onboarding.save(req["id"], req.get("values") or {}, me["id"]))
            if r == "/api/chat":
                _, answer = turn(me["id"], str(req.get("message", ""))[:20000], bool(req.get("new")), self.cfg)
                return self.reply(200, {"answer": answer})
        except (KeyError, ValueError) as e:
            return self.fail(400, f"{type(e).__name__}: {e}")
        except SystemExit as e:
            return self.fail(409, str(e))
        except Exception as e:
            return self.fail(500, f"{type(e).__name__}: {e}")
        return self.fail(404, "not found")

    def api_key_ok(self):
        key = os.environ.get("POS_SERVE_KEY", "")
        if key and hmac.compare_digest(self.token(), key):
            return True
        me = self.person()
        return bool(me and me["role"] == "physician")

    def chat_completions(self, raw):
        if not self.api_key_ok():
            return self.fail(401, "bad key")
        try:
            req = json.loads(raw)
            user = str(req.get("name") or req.get("user") or "api")
            prompt = text_of([m for m in req["messages"] if m["role"] == "user"][-1]["content"])
        except (ValueError, KeyError, IndexError):
            return self.fail(400, "need messages with a user message")
        try:
            agent, answer = turn(user, prompt, bool(req.get("new_session")), self.cfg)
        except Exception as e:
            return self.fail(502, f"{type(e).__name__}: {e}")
        self.reply(200, {
            "id": f"chatcmpl-{agent.sid}", "object": "chat.completion", "created": int(time.time()),
            "model": "practiceos", "choices": [{"index": 0, "finish_reason": "stop",
                                                "message": {"role": "assistant", "content": answer}}],
            "usage": {"prompt_tokens": agent.usage["in"], "completion_tokens": agent.usage["out"],
                      "total_tokens": agent.usage["in"] + agent.usage["out"]}})


def make_server(port=8740, host="127.0.0.1"):
    Handler.cfg = home.load_cfg()
    return ThreadingHTTPServer((host, port), Handler)


def serve(port=8740, host="127.0.0.1"):
    if not staff.people() and not os.environ.get("POS_SERVE_KEY"):
        raise SystemExit("nobody can log in yet: `pos staff add <id> \"<Name>\" --role physician` first")
    srv = make_server(port, host)
    print(f"practiceOS on http://{host}:{port}/")
    srv.serve_forever()
