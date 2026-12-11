"""Job discovery: find the work people repeat, so practiceOS can offer to learn it.

Nobody has to define jobs up front. The watchers (browser extension, desktop watcher) record what staff do as
steps: which app, which screen, which button, which field. This finds sequences of steps that recur, on several
days, and offers each as a candidate job:

    "Seen 23 times over 5 days (jo): cms /conflicts/search → [Search] → cms /clients/new → [Save] → docs [Generate]"

A person turns a candidate into a job (`pos jobs accept <id>` or the Jobs screen). From then on it climbs the ladder
like any other, and every past occurrence is an example of how it is done here: what was seen, what was decided.

    pos discover [--new] [--min 4] [--days 2]   candidates; --new prints only those not yet shown
    pos discover show <id> [--n 5]              its occurrences, step by step, with the values entered (PHI: stays here)

The mining is plain frequent-sequence counting over step tokens (values left out), longest first, so it is cheap,
deterministic, and the same on any machine. Naming a candidate and writing its skill is the agent's work.
"""
import collections
import datetime
import glob
import hashlib
import json
import os
import re

from . import home

OBS = os.path.join(home.RECORDS, "observed")
OUT = os.path.join(home.RECORDS, "discovery")
GAP = 15 * 60  # seconds: a longer pause starts a new stretch of work


def shape(path):
    """A path with its record ids taken out (/matters/M0003/deadlines -> /matters/{id}/deadlines): any segment that
    mixes digits in, or is a long hex/uuid, is an id, so one screen is one screen whichever record is open."""
    return re.sub(r"/(?=[^/]*\d)[A-Za-z0-9_.:-]{2,}(?=/|$)", "/{id}", path or "")


def token(e):
    """One step, without its values: what kind, where, and which button or field."""
    t = f"{e.get('method', '?')} {e.get('host', '')}{shape(e.get('path'))}"
    if e.get("method") in ("CLICK", "INPUT", "SUBMIT", "EVENT") and e.get("label"):
        t += f" [{e['label']}]"
    return t


def load_events():
    out = []
    for f in sorted(glob.glob(os.path.join(OBS, "*.jsonl"))):
        with open(f) as fh:
            for line in fh:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def stretches(events):
    """Each device's events in time order, cut where it paused for longer than GAP."""
    by_dev = collections.defaultdict(list)
    for e in events:
        by_dev[e.get("device") or "?"].append(e)
    out = []
    for dev, evs in by_dev.items():
        evs.sort(key=lambda e: e.get("at") or "")
        cur, last = [], None
        for e in evs:
            try:
                t = datetime.datetime.fromisoformat((e.get("at") or "").replace("Z", "+00:00")).timestamp()
            except ValueError:
                t = last or 0
            if cur and last is not None and t - last > GAP:
                out.append((dev, cur))
                cur = []
            cur.append(e)
            last = t
        if cur:
            out.append((dev, cur))
    return out


def mine(events, min_count=4, min_days=2, max_len=30, min_len=3):
    """Recurring step sequences, longest first; an occurrence is counted once, in the longest sequence it fits."""
    seqs = [(dev, evs, [token(e) for e in evs]) for dev, evs in stretches(events)]
    used = [[False] * len(toks) for _, _, toks in seqs]
    found = []
    for n in range(max_len, min_len - 1, -1):
        where = collections.defaultdict(list)
        for si, (_, _, toks) in enumerate(seqs):
            for i in range(len(toks) - n + 1):
                if not any(used[si][i:i + n]):
                    where[tuple(toks[i:i + n])].append((si, i))
        for gram, occ in sorted(where.items(), key=lambda kv: -len(kv[1])):
            occ = [(si, i) for si, i in occ if not any(used[si][i:i + n])]  # earlier picks may have taken some
            free, last_end = [], {}
            for si, i in sorted(occ):  # no overlapping occurrences within one stretch
                if i >= last_end.get(si, -1):
                    free.append((si, i))
                    last_end[si] = i + n
            days = {(seqs[si][1][i].get("at") or "")[:10] for si, i in free}
            if len(free) < min_count or len(days) < min_days:
                continue
            if len(set(t.split(" ")[1].split("/")[0] for t in gram)) == 1 and all(t.startswith("NAV") for t in gram):
                continue  # only moving between screens of one app: not a job
            tri = [gram[k:k + 3] for k in range(len(gram) - 2)]
            if len(set(tri)) < len(tri):
                continue  # the same steps twice inside: back-to-back repetitions of a shorter job, not a job
            for si, i in free:
                for k in range(i, i + n):
                    used[si][k] = True
            instances = [seqs[si][1][i:i + n] for si, i in free]
            found.append({"id": hashlib.sha1("\n".join(gram).encode()).hexdigest()[:8], "steps": list(gram),
                          "count": len(free), "days": sorted(days), "devices": sorted({seqs[si][0] for si, _ in free}),
                          "apps": sorted({t.split(" ")[1].split("/")[0] for t in gram}),
                          "fields": fields(instances), "instances": instances})
    return sorted(merge(found), key=lambda c: -c["count"] * len(c["steps"]))


def core(a, b):
    """The longest run of steps two sequences share, in order and unbroken."""
    best, at = 0, 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, at = cur[j], i
        prev = cur
    return a[at - best:at]


def merge(found, share=0.8):
    """Variants of one job (a stray step before or after it, one optional step) become one candidate: the steps they
    share, with all their occurrences."""
    out = []
    for c in sorted(found, key=lambda c: -c["count"]):
        for m in out:
            k = core(m["steps"], c["steps"])
            if len(k) >= share * min(len(m["steps"]), len(c["steps"])) and len(k) >= 3:
                m["steps"] = k
                m["count"] += c["count"]
                m["days"] = sorted(set(m["days"]) | set(c["days"]))
                m["devices"] = sorted(set(m["devices"]) | set(c["devices"]))
                m["apps"] = sorted({t.split(" ")[1].split("/")[0] for t in k})
                m["instances"] += c["instances"]
                m["fields"] = fields(m["instances"])
                m["id"] = hashlib.sha1("\n".join(k).encode()).hexdigest()[:8]
                break
        else:
            out.append(c)
    return out


def fields(instances):
    """For each field that gets a value, how many distinct values: 1 is a constant, many is what varies."""
    vals = collections.defaultdict(set)
    for inst in instances:
        for e in inst:
            if e.get("method") == "INPUT" and e.get("label"):
                vals[e["label"]].add(str(e.get("value")))
            for k, v in (e.get("sent") or {}).items() if isinstance(e.get("sent"), dict) else []:
                vals[k].add(str(v))
    return {k: len(v) for k, v in sorted(vals.items())}


def describe(c):
    steps = " → ".join(s.split(" ", 1)[1] if s.startswith("NAV") else s.split(" ", 1)[1].split("/")[0] + " " +
                       (s[s.index("["):] if "[" in s else s.split(" ", 1)[1]) for s in c["steps"])
    varies = [k for k, n in c["fields"].items() if n > 1]
    return (f"[{c['id']}] seen {c['count']} times over {len(c['days'])} days ({', '.join(c['devices'])}), "
            f"{len(c['steps'])} steps in {', '.join(c['apps'])}\n    {steps}\n"
            + (f"    fields that vary: {', '.join(varies)}\n" if varies else ""))


def run(new_only=False, min_count=4, min_days=2):
    found = mine(load_events(), min_count, min_days)
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    with open(os.path.join(OUT, "candidates.json"), "w") as f:
        json.dump(found, f)
    seen_f = os.path.join(OUT, "shown.json")
    seen = set(json.load(open(seen_f))) if os.path.exists(seen_f) else set()
    known = {j.get("discovered_from") for j in _jobs().values()} | dismissed()
    show = [c for c in found if c["id"] not in known and (not new_only or c["id"] not in seen)]
    with open(seen_f, "w") as f:
        json.dump(sorted(seen | {c["id"] for c in show}), f)
    return show


def candidates():
    p = os.path.join(OUT, "candidates.json")
    return json.load(open(p)) if os.path.exists(p) else []


def show(cid, n=5):
    c = next((c for c in candidates() if c["id"] == cid), None)
    if not c:
        raise SystemExit(f"no candidate {cid}: run `pos discover` first")
    lines = [describe(c)]
    for k, inst in enumerate(c["instances"][:n], 1):
        lines.append(f"--- occurrence {k} ({(inst[0].get('at') or '')[:16]}, {inst[0].get('device')})")
        for e in inst:
            extra = f" = {e['value']!r}" if e.get("value") not in (None, "") else ""
            extra += f" {json.dumps(e['sent'])}" if e.get("sent") else ""
            lines.append(f"  {token(e)}{extra}")
    return "\n".join(lines)


def _jobs():
    try:
        with open(home.path("jobs.json")) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


# ---------- proposals: the agent names a candidate; a person accepts it ----------

def proposals():
    p = os.path.join(OUT, "proposals.json")
    return json.load(open(p)) if os.path.exists(p) else {}


def propose(cid, job, title, about):
    """The agent's proposal for a candidate: a job name (kebab-case), a title and one line about it."""
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,40}", job):
        raise SystemExit("a job name is kebab-case, like conflict-check")
    if not any(c["id"] == cid for c in candidates()):
        raise SystemExit(f"no candidate {cid}")
    p = proposals()
    p[cid] = {"job": job, "title": title.strip()[:80], "about": about.strip()[:300],
              "at": datetime.datetime.now().isoformat(timespec="minutes")}
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    with open(os.path.join(OUT, "proposals.json"), "w") as f:
        json.dump(p, f, indent=1)
    return p[cid]


def dismissed():
    from . import trust
    return set(trust.load("dismissed-candidates.json", []))


def dismiss(cid, by):
    from . import trust
    trust.save("dismissed-candidates.json", sorted(dismissed() | {cid}))
    trust.append("ladder.jsonl", {"at": datetime.datetime.now().isoformat(timespec="seconds"), "dismissed": cid, "by": by})


def accept(cid, by):
    """A person makes a candidate a job: it starts at watch, with the candidate's occurrences as its examples."""
    from . import ladder, trust
    c = next((c for c in candidates() if c["id"] == cid), None)
    if not c:
        raise KeyError(cid)
    prop = proposals().get(cid) or {"job": f"job-{cid}", "title": f"Discovered job {cid}",
                                     "about": "A job practiceOS found in how staff work."}
    js = _jobs()
    if prop["job"] in js:
        raise ValueError(f"there is already a job {prop['job']}")
    js[prop["job"]] = {"title": prop["title"], "about": prop["about"], "sites": c["apps"], "discovered_from": cid,
                       "steps": c["steps"]}
    with open(home.path("jobs.json"), "w") as f:
        json.dump(js, f, indent=2)
        f.write("\n")
    trust.set_stage(prop["job"], "watch")
    ladder.log({"at": ladder.now(), "job": prop["job"], "from": None, "to": "watch", "by": by, "discovered_from": cid})
    from .agent import commit
    commit(f"job {prop['job']} accepted by {by} (discovered {cid})")
    return {"job": prop["job"], **js[prop["job"]], "stage": "watch"}


def view():
    """Candidates not yet a job or dismissed, with the agent's proposal where there is one: for the Jobs screen."""
    props, known = proposals(), {j.get("discovered_from") for j in _jobs().values()} | dismissed()
    return [{"id": c["id"], "count": c["count"], "days": len(c["days"]), "devices": c["devices"], "apps": c["apps"],
             "steps": c["steps"], "varies": [k for k, n in c["fields"].items() if n > 1],
             "proposal": props.get(c["id"])} for c in candidates() if c["id"] not in known]


def main(args):
    a = list(args)
    num = lambda flag, d: int(a[a.index(flag) + 1]) if flag in a else d  # noqa: E731
    if a[:1] == ["show"]:
        return print(show(a[1], num("--n", 5)))
    if a[:1] == ["propose"]:
        return print(json.dumps(propose(a[1], a[2], a[3], a[4] if len(a) > 4 else "")))
    found = run("--new" in a, num("--min", 4), num("--days", 2))
    if found:
        print("\n".join(describe(c) for c in found).rstrip())
        print("\nName each with `pos discover propose <id> <job-name> \"<Title>\" \"<one line about it>\"`;"
              " `pos discover show <id>` shows its occurrences.")
    elif "--new" not in a:
        print("no recurring work found yet: the watchers need a few days of activity")
