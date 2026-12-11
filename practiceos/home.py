"""The home: a folder of plain files that holds everything the agent knows, and the one place PHI may live.

    SOUL.md  BODY.md  config.json  mcp.json  skills/  calendar/  users/  problems/   <- in git, never PHI
    inbox/  records/                                                                <- PHI, never in git
"""
import datetime
import glob
import json
import os
import platform
import shutil

SRC = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.abspath(os.path.expanduser(os.environ.get("POS_HOME", "~/.practiceos")))
RECORDS = os.path.join(HOME, "records")  # sessions, audit, outbox, the demo EMR: all PHI goes here
SESSIONS = os.path.join(RECORDS, "sessions")

DEFAULTS = {
    "provider": "anthropic",          # or "openai" for any OpenAI-compatible server (Azure, Bedrock gateway, vLLM)
    "model": "claude-sonnet-5-5",
    "max_tokens": 16000,
    "baa": False,                     # true only once a BAA with the model provider is signed
    "demo": False,                    # synthetic patients only; lets the agent run without a BAA
    "body_in_prompt": 4000,
    "learn_after": 8,                 # tool calls in a turn before the look back; 0 is never
    "compact_at": 100000,             # input tokens before the conversation is cut down to a summary
    "max_steps": 80,
    "practice": "", "owner": "", "npi": "", "timezone": "",
}

GITIGNORE = """# PHI never enters git. Everything about a patient lives under records/ or inbox/.
records/
inbox/
**/.env
connectors/*.env
*.pdf
__pycache__/
"""


def path(*parts):
    return os.path.join(HOME, *parts)


def load_cfg():
    try:
        with open(path("config.json")) as f:
            return {**DEFAULTS, **json.load(f)}
    except FileNotFoundError:
        return None


def save_cfg(cfg):
    with open(path("config.json"), "w") as f:
        json.dump({k: v for k, v in cfg.items()}, f, indent=2)
        f.write("\n")


CORE_TERMS = {"owner_title": "owner", "client": "client", "sensitive": "confidential client data",
              "judgement": "Professional judgement", "work": "the office's routine work", "id_label": "ID"}


def packs():
    """The packs that ship with practiceOS: a domain's starter skills, calendar, specs and evals."""
    out = {}
    for f in sorted(glob.glob(os.path.join(SRC, "packs", "*", "pack.json"))):
        with open(f) as fh:
            out[os.path.basename(os.path.dirname(f))] = json.load(fh)
    return out


def seed_file(rel):
    """Where a home file came from: the home's pack first, then the core seed (None if neither)."""
    pack = (load_cfg() or {}).get("pack")
    roots = [os.path.join(SRC, "packs", pack)] if pack else []
    if pack and pack in packs():
        roots += [os.path.join(SRC, "packs", o) for s, o in packs()[pack].get("include", {}).items() if rel.startswith(s)]
    for root in roots + [os.path.join(SRC, "seed")]:
        p = os.path.join(root, rel)
        if os.path.exists(p):
            return p
    return None


def init(practice, owner, npi="", pack=None):
    """Make a new home: the pack's starter files (if any), then the core seed. Never overwrites what is there."""
    for d in ("skills", "calendar", "specs", "evals", "users", "problems", "inbox/observed", "inbox/fax/done", "records/sessions"):
        os.makedirs(path(d), exist_ok=True)
    os.chmod(path("records"), 0o700)
    os.chmod(path("inbox"), 0o700)
    terms = dict(CORE_TERMS)
    roots = [os.path.join(SRC, "seed")]
    if pack:
        if pack not in packs():
            raise SystemExit(f"no pack {pack!r}; there are: {', '.join(packs())}")
        roots.insert(0, os.path.join(SRC, "packs", pack))
        terms.update({k: v for k, v in packs()[pack].items() if k in CORE_TERMS})
    sources = [(r, "") for r in roots]  # (folder, only this subfolder of it)
    if pack:  # a pack can borrow whole skills from another pack; its own files win
        for sub, other in packs()[pack].get("include", {}).items():
            sources.insert(1, (os.path.join(SRC, "packs", other), sub))
    for seed, only in sources:
        for src in glob.glob(os.path.join(seed, only, "**", "*"), recursive=True):
            rel = os.path.relpath(src, seed)
            if os.path.isfile(src) and "__pycache__" not in src and rel != "pack.json":
                dst = path(rel)
                if not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
    soul = path("SOUL.md")
    with open(soul) as f:
        text = f.read()
    with open(soul, "w") as f:
        for k, v in {"practice": practice, "owner": owner, **terms}.items():
            text = text.replace("{" + k + "}", v)
        f.write(text)
    for name, text in (("BODY.md", ""), (".gitignore", GITIGNORE), ("mcp.json", '{"mcpServers": {}}\n')):
        if not os.path.exists(path(name)):
            with open(path(name), "w") as f:
                f.write(text)
    cfg = load_cfg() or dict(DEFAULTS)
    cfg.update(practice=practice, owner=owner, npi=npi or cfg.get("npi", ""), pack=pack or cfg.get("pack"),
               terms={**terms, **cfg.get("terms", {})})
    save_cfg(cfg)
    return cfg


def secrets():
    """Every NAME=value from the .env files of the home: skills/<name>/.env and connectors/<name>.env."""
    out = {}
    for f in sorted(glob.glob(path("skills", "*", ".env")) + glob.glob(path("connectors", "*.env"))):
        with open(f) as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def servers():
    try:
        with open(path("mcp.json")) as f:
            return json.load(f).get("mcpServers", {})
    except (FileNotFoundError, ValueError):
        return {}


def read(name, limit=None):
    try:
        with open(path(name)) as f:
            text = f.read()
    except FileNotFoundError:
        return ""
    return text[:limit] if limit else text


def prompt(cfg):
    """The system prompt: PROMPT.md with what only the code knows filled in. Same for a whole session, so it caches."""
    with open(os.path.join(SRC, "PROMPT.md")) as f:
        tpl = f.read()
    names = sorted(servers())
    body = read("BODY.md", cfg["body_in_prompt"]).strip() or "(empty: nothing learned yet)"
    skills = len(glob.glob(path("skills", "*", "SKILL.md")))
    now = datetime.datetime.now().astimezone()
    mode = ("DEMO MODE: every patient here is synthetic, and the EMR, payers, fax and phone are simulated by the "
            "skill scripts. Contact no real outside service (no curl to vendor APIs); the scripts are the systems." if cfg.get("demo")
            else "LIVE: real patients. PHI stays in records/ and inbox/.")
    fill = {
        "soul": read("SOUL.md").strip(), "home": HOME, "src": SRC, "body": body, "skills": str(skills),
        "connectors": ", ".join(names) + " (call `mcp` with a server and no tool to list its tools)" if names
        else "none. Add one to mcp.json when a job needs a system with no API script.",
        "practice": cfg.get("practice") or "(not set)", "owner": cfg.get("owner") or "(not set)",
        "npi": cfg.get("npi") or "(not set)", "mode": mode,
        "env": f"{platform.system()} · {now:%A %Y-%m-%d %H:%M %Z}",
        "git": " It is a git repo; the harness commits every change you make outside records/ and inbox/."
        if os.path.isdir(path(".git")) else "",
        **CORE_TERMS, **({"owner_title": "physician", "client": "patient", "sensitive": "PHI",
                          "judgement": "Clinical judgement", "id_label": "NPI",
                          "work": "intake, charts, eligibility, estimates, outreach, billing"}
                         if cfg.get("pack") is None and os.path.isdir(path("skills", "billing-mind")) else {}),
        **cfg.get("terms", {}),
    }
    for k, v in fill.items():
        tpl = tpl.replace("{" + k + "}", v)
    return tpl
