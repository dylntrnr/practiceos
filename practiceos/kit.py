"""What the skill scripts share: the home, the audit log, small JSON stores, and HTTP. Standard library only.

A script in a skill does `from practiceos import kit`. Every read or write of a patient's data goes through
kit.audit, so records/audit.jsonl says who touched which chart, when, and why.
"""
import datetime
import getpass
import json
import os
import urllib.error
import urllib.request

from . import home

HOME, RECORDS = home.HOME, home.RECORDS


def cfg():
    return home.load_cfg() or dict(home.DEFAULTS)


def demo():
    """Demo mode: the EMR, the payers, the fax and the phone are local fakes with synthetic patients."""
    return bool(cfg().get("demo")) or os.environ.get("POS_DEMO") == "1"


def records(*parts):
    p = os.path.join(RECORDS, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def audit(action, patient=None, **detail):
    rec = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "action": action,
           "patient": patient, "by": os.environ.get("POS_USER") or getpass.getuser(), **detail}
    with open(records("audit.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


def load(name, default):
    try:
        with open(records(name)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save(name, obj):
    p = records(name)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, p)
    os.chmod(p, 0o600)


def http(method, url, body=None, headers=None, form=None):
    """JSON in, JSON out. `form` sends application/x-www-form-urlencoded (Twilio)."""
    import urllib.parse
    data, hdrs = None, {"accept": "application/json", **(headers or {})}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs["content-type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("content-type", "application/json")
    req = urllib.request.Request(url, data, hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {url.split('?')[0]} -> {e.code}: {e.read().decode(errors='replace')[:400]}")
    return json.loads(raw) if raw.strip() else {}


def act(job, summary, detail="", patient=None):
    """Before a side effect: True to do it now; False when the job's stage records or queues it instead."""
    from . import ladder
    return ladder.act(job, summary, detail, patient)


def check(obj, required=(), allowed=None, what="input"):
    """Refuse input with missing or unknown fields, so nothing is ever dropped without a word."""
    if not isinstance(obj, dict):
        raise SystemExit(f"{what} must be a JSON object")
    missing = [k for k in required if obj.get(k) in (None, "")]
    unknown = sorted(set(obj) - set(allowed)) if allowed is not None else []
    if missing or unknown:
        raise SystemExit(f"{what}: " + "; ".join(filter(None, [
            f"missing {', '.join(missing)}" if missing else "",
            f"unknown {', '.join(unknown)} (allowed: {', '.join(sorted(allowed))})" if unknown else ""])) +
            ". Nothing was written.")
    return obj


def act_auto(action, default_job, summary, detail="", patient=None):
    """Before a side effect of a shared script: the job the owner bound this action to, if any, else the pack's
    own job for it. A home without that job (another pack) gets it refused, as at watch."""
    from . import ladder
    return ladder.act(ladder.job_for(action) or default_job, summary, detail, patient)


def act_for(action, summary, detail="", patient=None):
    """Before a side effect, for a script that serves whichever job the owner bound it to (ladder.job_for)."""
    from . import ladder
    return ladder.act_for(action, summary, detail, patient)


def verdict(job, summary, detail="", patient=None):
    """A judgement for staff to grade, with no side effect of its own (see ladder.verdict)."""
    from . import ladder
    ladder.verdict(job, summary, detail, patient)


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise SystemExit(f"missing {', '.join(missing)}: ask the practice to run `pos secret <folder> <NAME>` "
                         "for each, or use demo mode")
    return [os.environ[n] for n in names]


def day(text):
    """'today', 'tomorrow', 'next business day' or YYYY-MM-DD -> a date string."""
    d = datetime.date.today()
    if text == "today":
        return d.isoformat()
    if text in ("tomorrow", "next"):
        d += datetime.timedelta(days=1)
        if text == "next":
            while d.weekday() >= 5:
                d += datetime.timedelta(days=1)
        return d.isoformat()
    return datetime.date.fromisoformat(text).isoformat()


def out(obj):
    print(json.dumps(obj, indent=1) if not isinstance(obj, str) else obj)
