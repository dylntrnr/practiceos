"""The ladder: each job earns its way from watching to doing.

    watch   it does not do the job. It learns from what staff do (the watcher extension, faxes, the EMR).
    shadow  it does the whole job, but every action is only recorded as a prediction. Staff still do the
            work, and they grade each prediction right or wrong.
    draft   it does the job, and each action waits in a queue until a person approves it. An approval
            counts as right, a rejection as wrong.
    do      it acts alone, while the job's approved specs pass. If they stop passing, the job drops back
            to draft by itself.

Moving up is the physician's call, made when the numbers say it is ready. jobs.json (in git) holds what each job
is; its stage, the approvals, the grades and the decisions live in records/server/ (trust.py), which only the
server writes. The agent's own records/ files hold just the items it proposed.

At `do`, a share of actions (`spot_rate` in config, default 10%) also goes to staff to grade after the fact. If
the spot-checked accuracy falls under the bar, the job drops back to draft by itself.
"""
import datetime
import json
import os
import random
import shlex
import subprocess
import sys
import uuid

from . import home, trust

STAGES = ["watch", "shadow", "draft", "do"]
NAMES = {"watch": "Learning", "shadow": "Practicing", "draft": "Needs approval", "do": "Doing it"}
NEEDS = {  # to leave a stage for the next: graded actions in this stage, and the rate of right ones
    "shadow": {"graded": 20, "rate": 0.80},
    "draft": {"graded": 30, "rate": 0.95},
}
JOBS = os.path.join(home.HOME, "jobs.json")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def jobs():
    """What each job is (jobs.json), with its stage from the server's own record."""
    try:
        with open(JOBS) as f:
            js = json.load(f)
    except (FileNotFoundError, ValueError):
        return {}
    st = trust.stages()
    for k, v in js.items():
        v.update(st.get(k, {"stage": "watch", "since": ""}))
    return js


def stage(job):
    return jobs().get(job, {}).get("stage", "watch")


def cfg_ladder():
    return (home.load_cfg() or {}).get("ladder", {})


def set_stage(job, to, by):
    if to not in STAGES:
        raise ValueError(f"no stage {to!r}")
    js = jobs()
    if job not in js:
        raise KeyError(f"no job {job!r} in jobs.json")
    was = js[job].get("stage", "watch")
    trust.set_stage(job, to)
    log({"at": now(), "job": job, "from": was, "to": to, "by": by})
    return {**js[job], **trust.stages()[job]}


def log(rec):
    trust.append("ladder.jsonl", rec)


# ---------- items: shadow predictions and queued drafts, one JSONL each ----------

def _file(kind):
    return os.path.join(home.RECORDS, f"{kind}.jsonl")


def items(kind):
    """Each proposed item with its latest state. The agent's file says only what it proposed: the first record
    of each id, with no say in its state; grades and decisions come from the server's record."""
    out = {}
    if os.path.exists(_file(kind)):
        with open(_file(kind)) as f:
            for line in f:
                rec = json.loads(line)
                if rec.get("id") and rec["id"] not in out and "summary" in rec:
                    out[rec["id"]] = {**{k: v for k, v in rec.items() if k not in ("state", "correct", "by")},
                                      "state": "open"}
    for d in trust.lines("decisions.jsonl"):
        if d.get("kind") == kind and d.get("id") in out:
            out[d["id"]].update({k: v for k, v in d.items() if k != "kind"})
    return list(out.values())


def pending(kind):
    """Open items. A draft older than `queue_ttl_hours` (default 24) expires instead: yesterday's text or
    estimate is stale, and sending it late would be wrong. Expiring is not a grade."""
    out = [i for i in items(kind) if i.get("state", "open") == "open"]
    if kind == "queue":
        ttl = (home.load_cfg() or {}).get("queue_ttl_hours", 24)
        cutoff = (datetime.datetime.now().astimezone() - datetime.timedelta(hours=ttl)).isoformat(timespec="seconds")
        for i in [i for i in out if i.get("at", "") < cutoff]:
            expire(i["id"], "practiceOS", f"older than {ttl} hours")
        out = [i for i in out if i.get("at", "") >= cutoff]
    return out


def expire(item_id, by, reason=""):
    """Take a draft off the queue without running it and without counting it right or wrong."""
    trust.append("decisions.jsonl", {"kind": "queue", "id": item_id, "state": "expired", "by": by, "note": reason,
                                     "decided_at": now()})


def _append(kind, rec):
    os.makedirs(home.RECORDS, mode=0o700, exist_ok=True)
    with open(_file(kind), "a") as f:
        f.write(json.dumps(rec) + "\n")


def act(job, summary, detail="", patient=None):
    """Call this in a script right before its side effect. True: do it now. False: it was recorded as a
    prediction (shadow) or queued for approval (draft) instead, and the script must stop."""
    approved = os.environ.get("POS_APPROVED")
    if approved:
        # the proof is the server's record of the approval, which the agent cannot write; replaying an action
        # already done is refused because its last state is then "done", not "approved"
        ok = [d for d in trust.lines("decisions.jsonl") if d.get("id") == approved and d.get("kind") == "queue"]
        if not ok or ok[-1].get("state") != "approved":
            raise SystemExit(f"no approval on record for {approved}: nothing was done")
        return True
    st = stage(job)
    if st == "do":
        rate = (home.load_cfg() or {}).get("spot_rate", 0.1)
        if random.random() < rate:  # done now, and also shown to staff to grade after the fact
            _append("shadow", {"id": uuid.uuid4().hex[:10], "job": job, "stage": "do", "at": now(),
                               "summary": "[spot check, already done] " + summary,
                               "detail": detail if isinstance(detail, str) else json.dumps(detail, indent=1),
                               "patient": patient})
        return True
    if st == "watch":
        raise SystemExit(f"{job} is still at the watch stage: practiceOS learns this job and does not do it yet. "
                         "Leave it to staff.")
    kind = "shadow" if st == "shadow" else "queue"
    rec = {"id": uuid.uuid4().hex[:10], "job": job, "stage": st, "at": now(), "summary": summary,
           "detail": detail if isinstance(detail, str) else json.dumps(detail, indent=1),
           "patient": patient, "state": "open", "argv": [sys.executable, *sys.argv], "cwd": os.getcwd()}
    _append(kind, rec)
    if kind == "shadow":
        print(f"[shadow] {job} is practicing: recorded, NOT done: {summary}. Staff do it; they grade this.")
    else:
        print(f"[draft] queued for approval, NOT done yet: {summary} (item {rec['id']}).")
    return False


def actions_sha(actions):
    import hashlib
    return hashlib.sha256(json.dumps(sorted(actions or [])).encode()).hexdigest()[:16]


def job_for(action):
    """Which job an action belongs to, by the job definitions a person approved (`actions` in jobs.json, as
    approved): the most cautious stage wins when several claim it, so moving an action into a more trusted job
    does nothing until the owner approves that job's new definition."""
    hits = []
    for job, j in jobs().items():
        acts = j.get("actions") or []
        if acts and trust.approved("job:" + job, actions_sha(acts)) and any(action.startswith(a) for a in acts):
            hits.append(job)
    return min(hits, key=lambda k: STAGES.index(jobs()[k].get("stage", "watch"))) if hits else None


def act_for(action, summary, detail="", patient=None):
    """kit.act for a script whose job isn't fixed in code (a pack's generic script used by a discovered job)."""
    job = job_for(action)
    if not job:
        raise SystemExit(f"no accepted job covers `{action}` yet: staff do this one. (A job's `actions` in jobs.json "
                         "count once the owner approves its definition on the Tests screen.)")
    return act(job, summary, detail, patient)


def job_page(job):
    """A job's definition as a page the owner reads and approves, like a spec."""
    j = jobs()[job]
    acts = j.get("actions") or []
    body = (f"# Job: {j.get('title', job)}\n\n{j.get('about', '')}\n\n**What staff were seen doing** (each time):\n\n"
            + "\n".join(f"1. `{s}`" for s in j.get("steps", [])) + "\n\n**Actions it may take** (script commands; each still "
            "follows the job's stage):\n\n" + ("\n".join(f"- `{a}`" for a in acts) or "- (none yet)")
            + "\n\nApprove this when the actions are the right ones for this job, and no more.")
    sha = actions_sha(acts)
    a = trust.approvals().get("job:" + job)
    status = "approved" if a and a["sha"] == sha else ("changed since approval" if a else "draft")
    return {"page": f"jobs/{job}", "job": job, "status": status, "passed": 0, "failed": 0, "errors": [],
            "body": body, "kind": "job"}


def approve_job(job, by):
    trust.approve("job:" + job, actions_sha(jobs()[job].get("actions")), by)


def verdict(job, summary, detail="", patient=None):
    """A judgement that changes nothing by itself (a coverage verdict, an estimate figure) but that staff should
    be able to grade: at shadow and draft it is shown to grade; at do it is spot-checked like an action."""
    st = stage(job)
    if st == "watch":
        return
    rate = 1.0 if st in ("shadow", "draft") else (home.load_cfg() or {}).get("spot_rate", 0.1)
    if random.random() < rate:
        _append("shadow", {"id": uuid.uuid4().hex[:10], "job": job, "stage": st, "at": now(),
                           "summary": ("[spot check] " if st == "do" else "[my call] ") + summary,
                           "detail": detail if isinstance(detail, str) else json.dumps(detail, indent=1),
                           "patient": patient})


def _uid(user):
    import pwd
    try:
        return pwd.getpwnam(user).pw_uid
    except KeyError:
        return None


def grade(item_id, correct, by, note=""):
    """A person says whether a prediction (or a spot-checked action) was right."""
    it = next((i for i in items("shadow") if i["id"] == item_id), None)
    if not it or it.get("state") != "open":
        raise KeyError(item_id)
    trust.append("decisions.jsonl", {"kind": "shadow", "id": item_id, "state": "graded", "correct": bool(correct),
                                     "by": by, "note": note, "graded_at": now()})
    _grade(it, correct, by, note)


def decide(item_id, approve, by, note=""):
    """A person approves (it runs now) or rejects a queued draft."""
    it = next((i for i in items("queue") if i["id"] == item_id), None)
    if not it or it.get("state") != "open":
        raise KeyError(item_id)
    if approve and it["id"] not in [p["id"] for p in pending("queue")]:  # it went stale since someone listed it
        raise KeyError(f"{item_id} expired: it is older than queue_ttl_hours and was not sent")
    result = ""
    if approve:
        trust.append("decisions.jsonl", {"kind": "queue", "id": item_id, "state": "approved", "by": by, "at": now()})
        env = {**os.environ, "POS_APPROVED": item_id, "POS_USER": by}
        from .tools import shell_env
        env.update({k: v for k, v in shell_env()[0].items() if k not in env})
        from .tools import as_agent  # the approved command runs with the agent's rights, never the server's
        p = subprocess.run(as_agent(it["argv"]), cwd=it.get("cwd") or home.HOME, env=env, capture_output=True, text=True,
                           timeout=300)
        result = (p.stdout + p.stderr).strip()[-1500:]
        state = "done" if p.returncode == 0 else "failed"
    else:
        state = "rejected"
    trust.append("decisions.jsonl", {"kind": "queue", "id": item_id, "state": state, "by": by, "note": note,
                                     "result": result, "decided_at": now()})
    if state != "failed":
        _grade(it, approve, by, note)
    return state, result


def _grade(it, correct, by, note):
    trust.append("grades.jsonl", {"id": it["id"], "job": it["job"], "stage": it["stage"], "correct": bool(correct),
                                  "by": by, "at": now()})
    if not correct and note:
        _append("corrections", {"id": it["id"], "job": it["job"], "stage": it["stage"], "at": now(), "by": by,
                                "summary": it["summary"], "detail": it.get("detail", "")[:3000], "note": note})


def accuracy(job, st=None):
    """The latest grades (`window` in config, default 50) of this job in its current stage, since it entered it."""
    j = jobs().get(job, {})
    st = st or j.get("stage", "watch")
    since = j.get("since", "")
    window = cfg_ladder().get("window", 50)  # the most recent grades count
    gs = [g for g in trust.lines("grades.jsonl") if g["job"] == job and g["stage"] == st and g["at"] >= since][-window:]
    right = sum(g["correct"] for g in gs)
    return {"graded": len(gs), "correct": right, "rate": round(right / len(gs), 3) if gs else None}


def observed(job, days=7):
    """Watcher events in the last days on this job's sites (all sites when the job names none)."""
    import glob
    sites = set(jobs().get(job, {}).get("sites", []))
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)).isoformat()
    n = 0
    for f in glob.glob(os.path.join(home.RECORDS, "observed", "watch-*.jsonl")):
        with open(f) as fh:
            for line in fh:
                e = json.loads(line)
                if e.get("at", "") >= cutoff[:19] and (not sites or e.get("host") in sites):
                    n += 1
    return n


def next_step(job):
    """What the job needs to move up, and whether it is ready."""
    st = stage(job)
    i = STAGES.index(st)
    if i == len(STAGES) - 1:
        return {"stage": None, "ready": False, "needs": []}
    to, needs = STAGES[i + 1], []
    if st == "watch":
        n = observed(job, 30)
        want = ((home.load_cfg() or {}).get("ladder", {}).get("watch", {})).get("observed", 200)
        if n < want:
            needs.append(f"See staff do it more: {n} actions observed in 30 days; {want} is a good start")
    else:
        acc = accuracy(job)
        want = {**NEEDS.get(st, {}), **((home.load_cfg() or {}).get("ladder", {}).get(st, {}))}
        if acc["graded"] < want.get("graded", 0):
            needs.append(f"{want['graded'] - acc['graded']} more graded {'predictions' if st == 'shadow' else 'approvals'}"
                         f" ({acc['graded']} of {want['graded']})")
        if acc["rate"] is not None and acc["rate"] < want.get("rate", 0):
            needs.append(f"Accuracy {acc['rate']:.0%}; needs {want['rate']:.0%}")
        if to == "do":
            from . import specs
            ok, why = specs.gate(job)
            if not ok:
                needs.append(f"Approved specs that pass ({why})")
    return {"stage": to, "ready": not needs, "needs": needs}


def may_run(job):
    """For the calendar: may this job's scheduled work run now? Demotes a job in `do` whose specs broke."""
    st = stage(job)
    if st == "watch":
        return False, f"{job} is still learning (watch)"
    if st == "do":
        from . import specs
        ok, why = specs.gate(job)
        if not ok:
            set_stage(job, "draft", "practiceOS (specs stopped passing)")
            return True, f"{job} dropped to draft: {why}"
        acc, want = accuracy(job), {"graded": 10, "rate": 0.9, **cfg_ladder().get("do", {})}
        if acc["graded"] >= want["graded"] and acc["rate"] < want["rate"]:
            set_stage(job, "draft", "practiceOS (spot checks fell under the bar)")
            return True, f"{job} dropped to draft: spot checks {acc['correct']} of {acc['graded']} right"
    return True, f"{job} at {st}"


def summary():
    lines = []
    for job, j in jobs().items():
        acc, nx = accuracy(job), next_step(job)
        rate = f"{acc['correct']}/{acc['graded']} right" if acc["graded"] else "no grades yet"
        lines.append(f"{job:18} {j.get('stage', 'watch'):6} ({NAMES[j.get('stage', 'watch')]}), {rate}"
                     + (f"; next {nx['stage']}: " + ("ready" if nx["ready"] else "; ".join(nx["needs"])) if nx["stage"] else ""))
    return "\n".join(lines) or "no jobs.json"


def describe_argv(argv):
    return " ".join(shlex.quote(a) for a in argv[1:])
