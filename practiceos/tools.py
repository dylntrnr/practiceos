"""Four tools: bash, read, edit, mcp. Everything else the practice needs is a script in a skill, run with bash."""
import base64
import json
import os
import subprocess

from . import home, mcp, trust

CUT = 20000  # what the model sees of one result; the session file keeps it whole

SCHEMAS = [
    {"name": "bash", "description": "Run a shell command in the home. Secrets from .env files are in its "
     "environment as $NAME. Output past 20,000 characters is cut.",
     "input_schema": {"type": "object", "properties": {
         "command": {"type": "string"}, "timeout": {"type": "integer", "description": "seconds, default 300"}},
         "required": ["command"]}},
    {"name": "read", "description": "Read a text file, 300 lines from `offset` (1-based), with line numbers. "
     "An image (png, jpg, gif, webp) or a PDF, such as a fax, is shown to you as it looks.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}},
         "required": ["path"]}},
    {"name": "edit", "description": "Replace `old` with `new` in a file; `old` must occur exactly once. "
     "With `old` empty, write `new` as the whole file, creating it and its folders.",
     "input_schema": {"type": "object", "properties": {
         "path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
         "required": ["path", "old", "new"]}},
    {"name": "mcp", "description": "Call a connector. With only `server`, list its tools; with `tool` and no "
     "`args`, get that tool's schema; with `args`, call it.",
     "input_schema": {"type": "object", "properties": {
         "server": {"type": "string"}, "tool": {"type": "string"}, "args": {"type": "object"}},
         "required": ["server"]}},
]

MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".webp": "image/webp"}


def schemas():
    return [s for s in SCHEMAS if s["name"] != "mcp" or home.servers()]


def shell_env():
    secrets = home.secrets()
    base = {k: v for k, v in os.environ.items() if k not in ("POS_SERVE_KEY", "POS_HOST_KEY", "POS_APPROVED")}
    base["PATH"] = os.path.join(home.SRC, "bin") + os.pathsep + base.get("PATH", "")
    env = {**base, **secrets, "POS_HOME": home.HOME,
           "PYTHONPATH": os.pathsep.join(filter(None, [os.path.dirname(home.SRC), os.environ.get("PYTHONPATH")]))}
    return env, [v for v in secrets.values() if len(v) >= 6]


def as_agent(cmd):
    """With `agent_user` in config.json, run a command as that OS user: every command the agent can influence
    (its shell, calendar commands, approved actions) runs there, never with the server's rights."""
    agent = (home.load_cfg() or {}).get("agent_user")
    if not agent:
        return cmd
    import pwd
    pw = pwd.getpwnam(agent)
    return ["setpriv", f"--reuid={pw.pw_uid}", f"--regid={pw.pw_gid}", "--init-groups", *cmd]


SERVER_ONLY = ("config.json", "mcp.json")  # settings the server acts on: the agent may read, never write


def mask(text, secrets):
    for v in secrets:
        text = text.replace(v, "****")
    return text


def cut(text):
    if len(text) <= CUT:
        return text
    return text[:CUT // 2] + f"\n…[{len(text) - CUT} characters cut: narrow the command]…\n" + text[-CUT // 2:]


def resolve(p):
    return os.path.join(home.HOME, os.path.expanduser(p)) if not os.path.isabs(os.path.expanduser(p)) \
        else os.path.expanduser(p)


def run(name, args):
    """Run one call; returns (content, is_error). Content is a string or a list of blocks."""
    try:
        if name in ("read", "edit") and trust.protected(resolve(args["path"])):
            return "records/server/ is the server's: approvals, stages, grades and logins are not yours to read or change", True
        if name == "edit" and (os.path.realpath(resolve(args["path"])) in [os.path.realpath(home.path(f)) for f in SERVER_ONLY]
                               or "/.git/" in os.path.realpath(resolve(args["path"])) + "/"):
            return "config.json, mcp.json and .git are the server's to change; ask the physician", True
        if name == "bash":
            env, secrets = shell_env()
            cmd = as_agent(["bash", "-c", args["command"]])
            p = subprocess.run(cmd, cwd=home.HOME, env=env, capture_output=True,
                               text=True, timeout=args.get("timeout") or 300, errors="replace")
            out = (p.stdout + (("\n[stderr]\n" + p.stderr) if p.stderr.strip() else "")).strip()
            out = mask(out, secrets) + (f"\n[exit {p.returncode}]" if p.returncode else "")
            return cut(out) or "(no output)", p.returncode != 0
        if name == "read":
            path = resolve(args["path"])
            ext = os.path.splitext(path)[1].lower()
            if ext in MEDIA or ext == ".pdf":
                with open(path, "rb") as f:
                    data = base64.b64encode(f.read()).decode()
                kind = "document" if ext == ".pdf" else "image"
                media = "application/pdf" if ext == ".pdf" else MEDIA[ext]
                return [{"type": kind, "source": {"type": "base64", "media_type": media, "data": data}}], False
            with open(path, errors="replace") as f:
                lines = f.readlines()
            start = max(1, args.get("offset") or 1)
            end = start - 1 + (args.get("limit") or 300)
            body = "".join(f"{i}\t{line}" for i, line in enumerate(lines[start - 1:end], start))
            more = f"\n[{len(lines) - end} more lines; offset={end + 1}]" if len(lines) > end else ""
            return cut(body + more) or "(empty file)", False
        if name == "edit":
            path = resolve(args["path"])
            if not args["old"]:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write(args["new"])
                return f"wrote {args['path']}", False
            with open(path) as f:
                text = f.read()
            n = text.count(args["old"])
            if n != 1:
                return f"`old` occurs {n} times in {args['path']}; it must occur exactly once", True
            with open(path, "w") as f:
                f.write(text.replace(args["old"], args["new"]))
            return f"edited {args['path']}", False
        if name == "mcp":
            if not args.get("tool"):
                return mcp.tools(args["server"]), False
            if args.get("args") is None:
                return mcp.schema(args["server"], args["tool"]), False
            out = mcp.call(args["server"], args["tool"], args["args"])
            return cut(out), out.startswith("ERROR: ")
        return f"no tool {name!r}", True
    except subprocess.TimeoutExpired:
        return "timed out; run it in the background or narrow it", True
    except Exception as e:  # a tool error goes back to the model, which can fix its call
        return f"{type(e).__name__}: {e}", True


def summary(name, args):
    """One line for logs and clients."""
    if name == "bash":
        return args.get("command", "")[:200]
    if name == "mcp":
        return f"{args.get('server')} {args.get('tool') or ''}".strip()
    return args.get("path", "") if isinstance(args, dict) else json.dumps(args)[:200]
