"""Acceptance tests: what the office does today, as examples the physician approved. A job runs only while its pass.

A page is specs/<job>/<Name>.md in AgNesse's format: a JSON object, then Markdown with decision tables.

    {"job": "billing-mind", "status": "draft", "observed": "4 days of portal traffic, Dec 7-10"}
    # Estimates for Medicare follow-ups

    | decision:Estimate | | |
    | --- | --- | --- |
    | payer | cpts | total? |
    | Medicare | 92012;92083;92133 | 37.20 |

The fixture `Estimate` is a class in skills/<job>/fixtures.py. For each row the runner sets each input
(`set_<column>` or the attribute), calls `execute()` if there is one, and compares each output column (ending
in `?`) to `<column>()` or the attribute. Columns starting with `#` are comments. A blank expected cell is
shown, not checked.

Approval is a person's, at a terminal: `pos specs approve <page>` stores who approved it and a hash of the page.
A page that changed after approval counts as a draft again, so nobody, the agent included, can quietly
loosen an approved test.
"""
import datetime
import getpass
import glob
import hashlib
import importlib.util
import json
import os
import re
import sys

from . import home

DIR = home.path("specs")


def read(path):
    """(front matter dict, markdown body, raw text)."""
    with open(path) as f:
        text = f.read()
    meta, body = {}, text
    if text.lstrip().startswith("{"):
        dec = json.JSONDecoder()
        meta, end = dec.raw_decode(text.lstrip())
        body = text.lstrip()[end:]
    return meta, body, text


def digest(meta, body):
    """The hash approval covers: the tables and prose, and the job; not the approval fields themselves."""
    keep = {k: v for k, v in meta.items() if k not in ("status", "approved_by", "approved_at", "approved_sha")}
    return hashlib.sha256((json.dumps(keep, sort_keys=True) + body.strip()).encode()).hexdigest()[:16]


def status(meta, body, page=None):
    """approved | changed since approval | draft. Approval is the server's record (records/server/approvals.json),
    never the page's own words: a page can say status: approved and still be a draft."""
    from . import trust
    sha = digest(meta, body)
    if page:
        key = "spec:" + page
        a = trust.approvals().get(key)
        if a is None and not os.path.exists(trust.path("approvals.json") + ".migrated"):
            _migrate()
            a = trust.approvals().get(key)
        if a:
            return "approved" if a["sha"] == sha else "changed since approval"
        return "draft"
    return "approved" if meta.get("status") == "approved" and meta.get("approved_sha") == sha else "draft"


def _migrate():
    """Once: approvals written into pages before the server kept them become the server's record."""
    from . import trust
    for p in pages():
        meta, body, _ = read(p)
        if meta.get("status") == "approved" and meta.get("approved_sha") == digest(meta, body):
            trust.approve("spec:" + os.path.relpath(p, home.HOME), digest(meta, body), meta.get("approved_by", "?"))
    open(trust.path("approvals.json") + ".migrated", "w").close()


def tables(body):
    """Each decision table as (fixture name, columns, rows)."""
    out, lines = [], body.splitlines()
    i = 0
    while i < len(lines):
        cells = split(lines[i])
        fixture_row = cells and re.match(r"(decision:)?[A-Z]\w*$", cells[0]) and not any(cells[1:])
        if fixture_row and i + 2 < len(lines) and set(lines[i + 1].replace("|", "").strip()) <= set("-: "):
            name, cols, rows = cells[0].split(":")[-1], split(lines[i + 2]), []
            i += 3
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split(lines[i]))
                i += 1
            out.append((name, cols, rows))
        else:
            i += 1
    return out


def split(line):
    line = line.strip()
    if not line.startswith("|"):
        return []
    return [c.strip() for c in line.strip("|").split("|")]


def snake(col):
    return re.sub(r"\W+", "_", col.strip().rstrip("?!").lower()).strip("_")


def fixture(job, name):
    path = home.path("skills", job, "fixtures.py")
    spec = importlib.util.spec_from_file_location(f"fixtures_{job.replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    if not hasattr(mod, name):
        raise LookupError(f"no fixture {name} in skills/{job}/fixtures.py")
    return getattr(mod, name)


def same(expected, got):
    if isinstance(got, bool):
        got = "yes" if got else "no"
    if got is None:
        got = ""
    try:
        return abs(float(expected) - float(got)) < 0.005
    except (TypeError, ValueError):
        return expected.strip().lower() == str(got).strip().lower()


def run_page(path):
    """Returns {"page", "status", "passed", "failed", "errors": [lines]}."""
    meta, body, _ = read(path)
    rel = os.path.relpath(path, home.HOME)
    res = {"page": rel, "status": status(meta, body, rel), "passed": 0, "failed": 0, "errors": []}
    job = meta.get("job") or os.path.basename(os.path.dirname(path))
    for name, cols, rows in tables(body):
        try:
            fx = fixture(job, name)()
        except Exception as e:
            res["failed"] += max(1, len(rows))
            res["errors"].append(f"{name}: {type(e).__name__}: {e}")
            continue
        for n, row in enumerate(rows, 1):
            try:
                if hasattr(fx, "reset"):
                    fx.reset()
                for col, val in zip(cols, row):
                    if col.startswith("#") or col.endswith(("?", "!")):
                        continue
                    setter = getattr(fx, "set_" + snake(col), None)
                    setter(val) if setter else setattr(fx, snake(col), val)
                if hasattr(fx, "execute"):
                    fx.execute()
                for col, val in zip(cols, row):
                    if not col.endswith("?"):
                        continue
                    got = getattr(fx, snake(col))
                    got = got() if callable(got) else got
                    if val == "" or same(val, got):
                        res["passed"] += bool(val)
                    else:
                        res["failed"] += 1
                        res["errors"].append(f"{name} row {n}: {col} expected {val!r}, got {got!r}")
            except Exception as e:
                res["failed"] += 1
                res["errors"].append(f"{name} row {n}: {type(e).__name__}: {e}")
    return res


def pages(target=None):
    if target and os.path.isfile(target):
        return [target]
    if target and os.path.isfile(home.path(target)):
        return [home.path(target)]
    root = home.path("specs", target) if target else DIR
    return sorted(glob.glob(os.path.join(root, "**", "*.md"), recursive=True))


def run(target=None):
    return [run_page(p) for p in pages(target)]


def gate(job):
    """May this job run unattended? Only with at least one approved page, and every approved page passing."""
    results = [r for r in run(job) if r["status"] == "approved"]
    if not results:
        return False, f"{job} has no approved specs"
    bad = [r["page"] for r in results if r["failed"]]
    return (not bad), (f"failing: {', '.join(bad)}" if bad else f"{len(results)} approved pages pass")


def approve_page(page, by):
    """Approve one page as `by` (the web app: a physician's token; the CLI: a person at a terminal)."""
    path = page if os.path.isabs(page) else home.path(page)
    if not os.path.realpath(path).startswith(os.path.realpath(DIR) + os.sep):
        raise ValueError("not a spec page")
    meta, body, _ = read(path)
    meta.update(status="approved", approved_by=by, approved_at=datetime.datetime.now().isoformat(timespec="minutes"))
    meta["approved_sha"] = digest(meta, body)
    with open(path, "w") as f:
        f.write(json.dumps(meta, indent=2) + "\n" + body.lstrip("\n"))
    from . import trust
    trust.approve("spec:" + os.path.relpath(path, home.HOME), digest(meta, body), by)
    from .agent import commit
    commit(f"spec {os.path.relpath(path, home.HOME)} approved by {by}")


def approve(target):
    """A person approves, at a terminal. The agent's shell has no terminal, so it cannot."""
    if not sys.stdin.isatty():
        raise SystemExit("approval needs a person at a terminal")
    for p in pages(target):
        meta, body, _ = read(p)
        r = run_page(p)
        rel = os.path.relpath(p, home.HOME)
        print(f"\n{rel}: {r['passed']} pass, {r['failed']} fail\n{body.strip()[:3000]}")
        if r["failed"]:
            print("  failing:\n  " + "\n  ".join(r["errors"][:10]))
        if input(f"Approve {rel}? Type yes: ").strip().lower() != "yes":
            continue
        approve_page(p, os.environ.get("POS_USER") or getpass.getuser())
        print(f"approved {rel}")


def report(results):
    lines = []
    for r in results:
        mark = "ok  " if not r["failed"] else "FAIL"
        lines.append(f"{mark} {r['page']}  [{r['status']}]  {r['passed']} pass, {r['failed']} fail")
        lines += ["       " + e for e in r["errors"][:8]]
    return "\n".join(lines) or "no specs yet: specs/<job>/<Name>.md (see skills/acceptance/SKILL.md)"
