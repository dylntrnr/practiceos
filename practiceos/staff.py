"""Who may use the web app, and as what. One token per person; only its hash is stored.

    pos staff add <id> "<Name>" [--role physician|staff]   prints the person's login link
    pos staff list | remove <id>

The physician moves jobs up the ladder, approves specs and sets the eval baseline. Staff approve drafts,
grade predictions and ask questions. Any token can send watcher events.
"""
import hashlib
import hmac
import json
import os
import secrets

from . import home

OLD = os.path.join(home.RECORDS, "staff.json")  # before records/server/ existed


def _file():
    from . import trust
    f = trust.path("staff.json")
    if not os.path.exists(f) and os.path.exists(OLD):
        os.replace(OLD, f)
    return f
ROLES = ("physician", "staff")


def _load():
    try:
        with open(_file()) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def _save(d):
    f = _file()
    with open(f, "w") as fh:
        json.dump(d, fh, indent=1)
    os.chmod(f, 0o600)


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def add(pid, name, role="staff"):
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if not pid.replace("-", "").replace("_", "").isalnum():
        raise ValueError("an id is letters, digits, - and _")
    d = _load()
    token = secrets.token_urlsafe(24)
    d[pid] = {"name": name, "role": role, "token": _hash(token)}
    _save(d)
    return token


def remove(pid):
    d = _load()
    d.pop(pid, None)
    _save(d)


def people():
    return {k: {"name": v["name"], "role": v["role"]} for k, v in _load().items()}


def check(token):
    """The person a token belongs to, or None."""
    if not token:
        return None
    h = _hash(token)
    for pid, v in _load().items():
        if hmac.compare_digest(v["token"], h):
            return {"id": pid, "name": v["name"], "role": v["role"]}
    return None


def link(token, base=None):
    base = (base or os.environ.get("POS_PUBLIC_URL") or "http://localhost:8740/").rstrip("/") + "/"
    return f"{base}?t={token}"
