"""Watch the old system before replacing it: import recordings of how the office works today.

Record the traffic of the systems staff use (the PM/EMR web app, payer portals, the fax service's site) with a
man-in-the-middle proxy, or export it from the browser:

    mitmdump --set hardump=~/.practiceos/inbox/observed/frontdesk-monday.har    (mitmproxy 10+)
    Chrome or Edge DevTools → Network → "Export HAR"

`pos observe import <file.har>` keeps what shows behavior (when, which system, which page, which fields went in,
what came back) in records/observed/ and drops credentials: cookies, auth headers and password fields. The rest
is PHI and stays under records/. `pos observe` prints a short summary of the flows, which is where the agent
starts when it drafts specs.
"""
import collections
import datetime
import glob
import json
import os
import re
import urllib.parse

from . import home

OUT = os.path.join(home.RECORDS, "observed")
SECRET = re.compile(r"pass|pwd|token|secret|auth|cookie|session|csrf|otp|mfa|ssn", re.I)
STATIC = re.compile(r"\.(js|css|png|jpe?g|gif|svg|woff2?|ttf|ico|map)(\?|$)", re.I)
BODY = 2000


def clean_fields(pairs):
    return {k: ("[secret]" if SECRET.search(k) else v[:200]) for k, v in pairs}


def body_of(post):
    if not post:
        return None
    if post.get("params"):
        return clean_fields((p["name"], p.get("value", "")) for p in post["params"])
    text = post.get("text") or ""
    if "json" in (post.get("mimeType") or ""):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return {k: ("[secret]" if SECRET.search(k) else v) for k, v in data.items()}
        except ValueError:
            pass
    if "x-www-form-urlencoded" in (post.get("mimeType") or ""):
        return clean_fields(urllib.parse.parse_qsl(text))
    return text[:BODY]


def import_har(path, label=None):
    with open(path) as f:
        har = json.load(f)
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    label = label or os.path.splitext(os.path.basename(path))[0]
    dest = os.path.join(OUT, f"{label}.jsonl")
    kept = 0
    with open(dest, "w") as out:
        for e in har.get("log", {}).get("entries", []):
            req, resp = e["request"], e.get("response", {})
            if STATIC.search(req["url"]) or req["method"] == "OPTIONS":
                continue
            u = urllib.parse.urlsplit(req["url"])
            content = resp.get("content", {})
            text = content.get("text") or ""
            kind = content.get("mimeType", "")
            rec = {"at": e.get("startedDateTime"), "method": req["method"], "host": u.netloc, "path": u.path,
                   "query": clean_fields(urllib.parse.parse_qsl(u.query)), "sent": body_of(req.get("postData")),
                   "status": resp.get("status"), "type": kind.split(";")[0],
                   "got": text[:BODY] if ("json" in kind or "text" in kind) and "html" not in kind else None}
            out.write(json.dumps(rec) + "\n")
            kept += 1
    os.chmod(dest, 0o600)
    from . import kit
    kit.audit("observe.import", None, file=os.path.basename(path), requests=kept)
    return f"kept {kept} requests in {os.path.relpath(dest, home.HOME)} (static files and credentials dropped)"


def shape(path):
    """/patients/88213/insurance/4 -> /patients/{n}/insurance/{n}: one flow, whoever the patient was."""
    return re.sub(r"/(\d+|[0-9a-f]{8,}(-[0-9a-f]{4,})*)(?=/|$)", "/{n}", path, flags=re.I)


def summary(top=40):
    files = sorted(glob.glob(os.path.join(OUT, "*.jsonl")))
    if not files:
        return ("nothing observed yet. Record the old system with mitmproxy or a browser HAR export, then "
                "`pos observe import <file.har>`.")
    flows, days, writes = collections.Counter(), collections.defaultdict(set), collections.Counter()
    for f in files:
        for line in open(f):
            r = json.loads(line)
            key = f"{r['method']:6} {r['host']}{shape(r['path'])}"
            flows[key] += 1
            if r.get("at"):
                days[key].add(r["at"][:10])
            if r["method"] in ("POST", "PUT", "PATCH") and isinstance(r.get("sent"), dict):
                writes[key + "  fields: " + ", ".join(sorted(r["sent"])[:12])] += 1
    lines = [f"{len(files)} recordings, {sum(flows.values())} requests, {len(flows)} distinct flows",
             "", "Most frequent flows (count, days seen):"]
    lines += [f"{n:5}  {len(days[k])}d  {k}" for k, n in flows.most_common(top)]
    lines += ["", "What staff send (writes, with field names):"]
    lines += [f"{n:5}  {k}" for k, n in writes.most_common(top // 2)]
    lines += ["", f"Details: grep in {os.path.relpath(OUT, home.HOME)}/*.jsonl (PHI: never copy into specs).",
              f"Summarized {datetime.date.today()}."]
    return "\n".join(lines)
