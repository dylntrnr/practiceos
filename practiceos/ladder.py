"""The ladder: each job earns its way from watching to doing.

    watch   it does not do the job. It learns from what staff do (the watcher extension, faxes, the EMR).
    shadow  it does the whole job, but every action is only recorded as a prediction. Staff still do the
            work, and they grade each prediction right or wrong.
    draft   it does the job, and each action waits in a queue until a person approves it. An approval
            counts as right, a rejection as wrong.
    do      it acts alone, while the job's approved specs pass. If they stop passing, the job drops back
            to draft by itself.

Moving up is the physician's call, made when the numbers say it is ready. jobs.json (in git) holds each job's
stage. records/ holds the predictions, the queue and the grades.
"""
import datetime
import json
import os
import shlex
import subprocess
import sys
import uuid

from . import home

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
    try:
        with open(JOBS) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def stage(job):
    return jobs().get(job, {}).get("stage", "watch")


def set_stage(job, to, by):
    if to not in STAGES:
        raise ValueError(f"no stage {to!r}")
    js = jobs()
    if job not in js:
        raise KeyError(f"no job {job!r} in jobs.json")
    was = js[job].get("stage", "watch")
    js[job].update(stage=to, since=now())
    with open(JOBS, "w") as f:
        json.dump(js, f, indent=2)
        f.write("\n")
    log({"at": now(), "job": job, "from": was, "to": to, "by": by})
    from .agent import commit
    commit(f"stage {job}: {was} -> {to} by {by}")
    return js[job]


def log(rec):
    os.makedirs(home.RECORDS, exist_ok=True)
    with open(os.path.join(home.RECORDS, "ladder.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")


# ---------- items: shadow predictions and queued drafts, one JSONL each ----------

def _file(kind):
    return os.path.join(home.RECORDS, f"{kind}.jsonl")


def items(kind):
    """Each item with its latest state (an item is appended again when it is graded or decided)."""
    out = {}
    if os.path.exists(_file(kind)):
        with open(_file(kind)) as f:
            for line in f:
                rec = json.loads(line)
                out[rec["id"]] = {**out.get(rec["id"], {}), **rec}
    return list(out.values())


def pending(kind):
    return [i for i in items(kind) if i.get("state", "open") == "open"]


def _append(kind, rec):
    os.makedirs(home.RECORDS, mode=0o700, exist_ok=True)
    with open(_file(kind), "a") as f:
        f.write(json.dumps(rec) + "\n")


def act(job, summary, detail="", patient=None):
    """Call this in a script right before its side effect. True: do it now. False: it was recorded as a
    prediction (shadow) or queued for approval (draft) instead, and the script must stop."""
    approved = os.environ.get("POS_APPROVED")
    if approved:
        return True
    st = stage(job)
    if st == "do":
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


def grade(item_id, correct, by, note=""):
    """A person says whether a shadow prediction was right."""
    it = next((i for i in items("shadow") if i["id"] == item_id), None)
    if not it:
        raise KeyError(item_id)
    _append("shadow", {"id": item_id, "state": "graded", "correct": bool(correct), "by": by, "note": note, "graded_at": now()})
    _grade(it, correct, by, note)


def decide(item_id, approve, by, note=""):
    """A person approves (it runs now) or rejects a queued draft."""
    it = next((i for i in items("queue") if i["id"] == item_id), None)
    if not it or it.get("state") != "open":
        raise KeyError(item_id)
    result = ""
    if approve:
        env = {**os.environ, "POS_APPROVED": item_id, "POS_USER": by}
        from .tools import shell_env
        env.update({k: v for k, v in shell_env()[0].items() if k not in env})
        p = subprocess.run(it["argv"], cwd=it.get("cwd") or home.HOME, env=env, capture_output=True, text=True, timeout=300)
        result = (p.stdout + p.stderr).strip()[-1500:]
        state = "done" if p.returncode == 0 else "failed"
    else:
        state = "rejected"
    _append("queue", {"id": item_id, "state": state, "by": by, "note": note, "result": result, "decided_at": now()})
    if state != "failed":
        _grade(it, approve, by, note)
    return state, result


def _grade(it, correct, by, note):
    _append("grades", {"id": it["id"], "job": it["job"], "stage": it["stage"], "correct": bool(correct),
                       "by": by, "at": now()})
    if not correct and note:
        _append("corrections", {"id": it["id"], "job": it["job"], "stage": it["stage"], "at": now(), "by": by,
                                "summary": it["summary"], "detail": it.get("detail", "")[:3000], "note": note})


def accuracy(job, st=None):
    """The latest grades (`window` in config, default 50) of this job in its current stage, since it entered it."""
    j = jobs().get(job, {})
    st = st or j.get("stage", "watch")
    since = j.get("since", "")
    window = ((home.load_cfg() or {}).get("ladder", {})).get("window", 50)  # the most recent grades count
    gs = [g for g in items("grades") if g["job"] == job and g["stage"] == st and g["at"] >= since][-window:]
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
