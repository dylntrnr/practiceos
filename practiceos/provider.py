"""The model, on urllib: the Anthropic Messages API, or any OpenAI-compatible server.

Messages are kept in Anthropic's shape everywhere; the OpenAI path converts at the edge.
A reply is {"content": [blocks], "stop": "tool_use" | "end" | "max_tokens", "usage": {...}}.
"""
import json
import os
import time
import urllib.error
import urllib.request


class ModelError(Exception):
    pass


def post(url, headers, body, retries=3):
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data, {"content-type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 529) and attempt < retries:
                wait = float(e.headers.get("retry-after") or 2 ** (attempt + 1))
                time.sleep(min(wait, 60))
                continue
            raise ModelError(f"{e.code} from {url}: {detail}") from None
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < retries:
                time.sleep(2 ** (attempt + 1))
                continue
            raise ModelError(f"cannot reach {url}: {e}") from None


current_session = None  # the agent sets this before each call, so a bridge can tell conversations apart


def call(cfg, system, messages, tools):
    if cfg["provider"] == "bridge":
        return bridge(cfg, system, messages, tools)
    if cfg["provider"] == "openai":
        return openai(cfg, system, messages, tools)
    return anthropic(cfg, system, messages, tools)


def anthropic(cfg, system, messages, tools):
    from . import home
    key = os.environ.get("ANTHROPIC_API_KEY") or home.secrets().get("ANTHROPIC_API_KEY")
    if not key:
        raise ModelError("set ANTHROPIC_API_KEY (from an account covered by your BAA)")
    msgs = [dict(m) for m in messages]
    last = msgs[-1]  # a cache point at the end, so each step reads the conversation from cache
    if isinstance(last["content"], list) and last["content"]:
        last["content"] = [*last["content"][:-1], {**last["content"][-1], "cache_control": {"type": "ephemeral"}}]
    body = {"model": cfg["model"], "max_tokens": cfg["max_tokens"], "messages": msgs,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            **({"tools": tools} if tools else {}), **cfg.get("extra", {})}
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    r = post(base + "/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body)
    u = r.get("usage", {})
    stop = {"tool_use": "tool_use", "max_tokens": "max_tokens"}.get(r.get("stop_reason"), "end")
    return {"content": [b for b in r["content"] if b["type"] in ("text", "tool_use")], "stop": stop,
            "stop_reason": r.get("stop_reason"),
            "usage": {"in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                      + u.get("cache_creation_input_tokens", 0),
                      "cached": u.get("cache_read_input_tokens", 0), "out": u.get("output_tokens", 0)}}


def openai(cfg, system, messages, tools):
    from . import home
    out = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        if m["role"] == "assistant":
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b["input"])}}
                     for b in blocks if b["type"] == "tool_use"]
            text = "".join(b.get("text", "") for b in blocks if b["type"] == "text")
            out.append({"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})})
            continue
        parts = []
        for b in blocks:
            if b["type"] == "tool_result":
                c = b["content"]
                text = c if isinstance(c, str) else "\n".join(x.get("text", "[file attached]") for x in c)
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": text})
            elif b["type"] == "text":
                parts.append({"type": "text", "text": b["text"]})
            elif b["type"] == "image":
                s = b["source"]
                parts.append({"type": "image_url", "image_url": {"url": f"data:{s['media_type']};base64,{s['data']}"}})
        if parts:
            out.append({"role": "user", "content": parts})
    body = {"model": cfg["model"], "messages": out, "max_tokens": cfg["max_tokens"], **cfg.get("extra", {})}
    if tools:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                           "parameters": t["input_schema"]}} for t in tools]
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    r = post(base + "/chat/completions", {"authorization": f"Bearer {os.environ.get('OPENAI_API_KEY') or home.secrets().get('OPENAI_API_KEY', '')}"}, body)
    choice = r["choices"][0]
    msg, content = choice["message"], []
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for c in msg.get("tool_calls") or []:
        try:
            args = json.loads(c["function"]["arguments"] or "{}")
        except ValueError:
            args = {}
        content.append({"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": args})
    u = r.get("usage", {})
    stop = "tool_use" if msg.get("tool_calls") else ("max_tokens" if choice.get("finish_reason") == "length" else "end")
    return {"content": content, "stop": stop, "usage": {"in": u.get("prompt_tokens", 0), "cached": 0,
                                                       "out": u.get("completion_tokens", 0)}}


def bridge(cfg, system, messages, tools, timeout=1800):
    """Any model that can read a file and write one: the request goes to $POS_BRIDGE/req-*.json and the
    reply is read from the matching resp-*.json, in the same shape as an Anthropic reply. sim/bridge.py
    serves it; anything else that speaks the same files can too."""
    d = os.environ.get("POS_BRIDGE")
    if not d:
        raise ModelError("provider is bridge but POS_BRIDGE is not set")
    sid = current_session or "nosession"
    rid = f"{sid}-{len(messages):04d}-{os.urandom(3).hex()}"
    tmp = os.path.join(d, f".req-{rid}.json")
    with open(tmp, "w") as f:
        json.dump({"id": rid, "session": sid, "system": system, "tools": tools, "messages": messages}, f)
    os.replace(tmp, os.path.join(d, f"req-{rid}.json"))
    resp = os.path.join(d, f"resp-{rid}.json")
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists(resp):
            with open(resp) as f:
                r = json.load(f)
            os.remove(resp)
            return r
        time.sleep(0.3)
    raise ModelError(f"no reply from the bridge in {timeout}s")
