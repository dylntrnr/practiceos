#!/usr/bin/env python3
"""The other end of practiceOS's `bridge` provider: lets a Claude agent be the model, one request at a time.

    bridge.py start <name> -- <command...>   run a practiceOS command in the background, with the bridge on
    bridge.py wait --worker W                block until a model request for W (or a new conversation W can
                                             claim) arrives; print it. Prints ALL DONE when every run ended.
    bridge.py reply --worker W               read W's reply JSON on stdin and hand it to practiceOS
    bridge.py status                         runs, open requests, sessions and who serves them

A reply is {"text": "...", "tool_calls": [{"name": "bash", "input": {...}}, ...]}. With tool calls, practiceOS
runs them and comes back with the results; with none, the text is the agent's final answer for that step.

The worker sees exactly what the API would get: the system prompt and the tool list once per conversation,
then each new message. It is told nothing else and touches nothing else.
"""
import json
import os
import subprocess
import sys
import time
import uuid

D = os.environ.get("POS_BRIDGE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".bridge")
D = os.path.abspath(D)
os.makedirs(D, exist_ok=True)


def p(*parts):
    return os.path.join(D, *parts)


def runs():
    out = {}
    for f in os.listdir(D):
        if f.startswith("run-") and f.endswith(".json"):
            with open(p(f)) as fh:
                r = json.load(fh)
            r["done"] = os.path.exists(p(f"run-{r['name']}.done"))
            out[r["name"]] = r
    return out


def start(name, cmd):
    log = p(f"run-{name}.log")
    for f in (f"run-{name}.done",):
        if os.path.exists(p(f)):
            os.remove(p(f))
    with open(p(f"run-{name}.json"), "w") as f:
        json.dump({"name": name, "cmd": cmd, "started": time.time()}, f)
    wrapper = (f"import subprocess,sys; r=subprocess.run({cmd!r}, stdout=open({log!r},'w'), stderr=subprocess.STDOUT); "
               f"open({p(f'run-{name}.done')!r},'w').write(str(r.returncode))")
    subprocess.Popen([sys.executable, "-c", wrapper], env={**os.environ, "POS_BRIDGE": D}, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"started {name}: {' '.join(cmd)}")


def owner(sid):
    f = p(f"owner-{sid}")
    return open(f).read().strip() if os.path.exists(f) else None


def claim(sid, worker):
    try:
        fd = os.open(p(f"owner-{sid}"), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, worker.encode())
        os.close(fd)
        return True
    except FileExistsError:
        return owner(sid) == worker


def render_block(b):
    t = b.get("type")
    if t == "text":
        return b["text"]
    if t == "tool_use":
        return f"[you called {b['name']} id={b['id']}] {json.dumps(b['input'])}"
    if t == "tool_result":
        c = b.get("content")
        if isinstance(c, list):
            c = "\n".join(x.get("text", f"[{x.get('type')} attached]") for x in c)
        return f"[result of {b['tool_use_id']}{' ERROR' if b.get('is_error') else ''}]\n{c}"
    return f"[{t}]"


def render(req, seen):
    out = [f"=== MODEL REQUEST {req['id']} · conversation {req['session']} ==="]
    if seen == 0:
        out.append("--- SYSTEM PROMPT ---\n" + req["system"])
        out.append("--- TOOLS (call by name with JSON input) ---")
        for t in req["tools"]:
            props = ", ".join(f"{k}: {v.get('type')}" for k, v in t["input_schema"]["properties"].items())
            out.append(f"* {t['name']}({props}) — {t['description']}")
    msgs = req["messages"]
    if seen > len(msgs):  # the conversation was cut down to a summary: show it whole again
        seen = 0
    for m in msgs[seen:]:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        out.append(f"--- {m['role'].upper()} ---\n" + "\n".join(render_block(b) for b in blocks))
    out.append("=== Reply with: bridge.py reply --worker <you> <<'EOF'\n"
               '{"text": "...", "tool_calls": [{"name": "bash", "input": {"command": "..."}}]}\nEOF')
    return "\n".join(out)


def seen_count(worker, sid):
    f = p(f"seen-{worker}-{sid}")
    return int(open(f).read()) if os.path.exists(f) else 0


def wait(worker, limit=100):
    end = time.time() + limit
    while time.time() < end:
        reqs = sorted((f for f in os.listdir(D) if f.startswith("req-") and f.endswith(".json")), key=lambda f: os.path.getmtime(p(f)))
        last = os.path.getmtime(p(f"lastreply-{worker}")) if os.path.exists(p(f"lastreply-{worker}")) else 0
        busy = time.time() - last < 4  # just replied: its own conversation's next request is probably coming
        for f in reqs:
            try:
                with open(p(f)) as fh:
                    req = json.load(fh)
            except (FileNotFoundError, ValueError):
                continue
            mine = owner(req["session"]) == worker
            stale = not mine and time.time() - os.path.getmtime(p(f)) > 90  # its worker went quiet: take it over
            if stale and not busy:
                with open(p(f"owner-{req['session']}"), "w") as fh:
                    fh.write(worker)
                if os.path.exists(p(f"seen-{worker}-{req['session']}")):
                    os.remove(p(f"seen-{worker}-{req['session']}"))
                mine = True
            if mine or (not busy and owner(req["session"]) is None and claim(req["session"], worker)):
                with open(p(f"serving-{worker}"), "w") as fh:
                    fh.write(req["id"])
                os.replace(p(f), p(f"taken-{req['id']}.json"))
                seen = seen_count(worker, req["session"])
                print(render(req, seen))
                with open(p(f"seen-{worker}-{req['session']}"), "w") as fh:
                    fh.write(str(len(req["messages"])))
                return
        rs = runs()
        if rs and all(r["done"] for r in rs.values()) and not reqs:
            print("ALL DONE. Run outputs (last lines):")
            for r in rs.values():
                tail = open(p(f"run-{r['name']}.log")).read()[-1500:] if os.path.exists(p(f"run-{r['name']}.log")) else ""
                code = open(p(f"run-{r['name']}.done")).read()
                print(f"--- {r['name']} (exit {code}) ---\n{tail}")
            return
        time.sleep(0.5)
    print("NOTHING YET: practiceOS is still running its tools. Call wait again.")


def reply(worker):
    rid = open(p(f"serving-{worker}")).read().strip()
    raw = sys.stdin.read()
    try:
        r = json.loads(raw)
    except ValueError as e:
        raise SystemExit(f"not JSON ({e}); send the reply again")
    content = []
    if r.get("text"):
        content.append({"type": "text", "text": r["text"]})
    for c in r.get("tool_calls") or []:
        if c.get("name") not in ("bash", "read", "edit", "mcp") or not isinstance(c.get("input"), dict):
            raise SystemExit(f"bad tool call {c!r}: name is bash|read|edit|mcp and input is an object; send again")
        content.append({"type": "tool_use", "id": "tu_" + uuid.uuid4().hex[:12], "name": c["name"], "input": c["input"]})
    if not content:
        raise SystemExit("empty reply: give text, tool_calls, or both")
    out = {"content": content, "stop": "tool_use" if r.get("tool_calls") else "end",
           "usage": {"in": len(json.dumps(r)) // 4, "cached": 0, "out": len(raw) // 4}}
    tmp = p(f".resp-{rid}.json")
    with open(tmp, "w") as f:
        json.dump(out, f)
    os.replace(tmp, p(f"resp-{rid}.json"))
    os.remove(p(f"serving-{worker}"))
    open(p(f"lastreply-{worker}"), "w").close()
    print(f"sent ({len(r.get('tool_calls') or [])} tool calls). Now: bridge.py wait --worker {worker}")


def status():
    for r in runs().values():
        print(f"run {r['name']}: {'done' if r['done'] else 'running'}")
    print("open requests:", len([f for f in os.listdir(D) if f.startswith("req-")]))
    for f in os.listdir(D):
        if f.startswith("owner-"):
            print(f"session {f[6:]} served by {open(p(f)).read()}")


if __name__ == "__main__":
    a = sys.argv[1:]
    w = a[a.index("--worker") + 1] if "--worker" in a else None
    if a[:1] == ["start"]:
        start(a[1], a[a.index("--") + 1:])
    elif a[:1] == ["wait"] and w:
        wait(w)
    elif a[:1] == ["reply"] and w:
        reply(w)
    elif a[:1] == ["status"]:
        status()
    else:
        sys.exit(__doc__)
