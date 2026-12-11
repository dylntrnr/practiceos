#!/usr/bin/env python3
"""The firm's case-management system as one command. See SKILL.md. Local store: records/cms.json."""
import datetime
import json
import sys

from practiceos import kit

CLIENT = {"name", "email", "phone", "address"}
MATTER = {"client", "area", "attorney", "adverse", "description", "related"}
DEADLINE = {"event", "trigger_date", "due_date", "rule"}
TIME = {"matter", "date", "hours", "narrative"}
LETTER = {"to", "summary"}


def db():
    return kit.load("cms.json", {"clients": {}, "matters": {}, "deadlines": [], "time": [], "letters": [],
                                 "holidays": [], "next": {"C": 1, "M": 1}})


def save(d):
    kit.save("cms.json", d)


def new_id(d, kind):
    n = d["next"][kind]
    d["next"][kind] += 1
    return f"{kind}{n:04d}"


def matches(a, b):
    a, b = a.lower().replace(",", " ").split(), b.lower().replace(",", " ").split()
    return bool(a) and all(any(w == x or (len(w) > 3 and x.startswith(w)) for x in b) for w in a)


def conflicts(parties):
    d, hits = db(), []
    for p in parties:
        for cid, c in d["clients"].items():
            if matches(p, c["name"]):
                hits.append({"party": p, "is": "client", "client": cid, "name": c["name"]})
        for mid, m in d["matters"].items():
            for role in ("adverse", "related"):
                for x in m.get(role) or []:
                    if matches(p, x):
                        hits.append({"party": p, "is": f"{role} party", "matter": mid, "name": x,
                                     "client": m["client"]})
    return hits


def nextbiz(day):
    d = datetime.date.fromisoformat(day)
    hol = set(db().get("holidays", []))
    while d.weekday() >= 5 or d.isoformat() in hol:
        d += datetime.timedelta(days=1)
    return d.isoformat()


def change(action, summary, detail, who=None):
    """Every change is an action some approved job must own; the job's stage decides what happens."""
    return kit.act_for(f"cms.py {action}", summary, detail, who)


def predicted(kind):
    """When a change is only recorded (shadow) or queued (draft), a placeholder id lets the next step of the same
    job be predicted too, e.g. the matter for a client that does not exist yet."""
    import uuid
    return f"{kind}-pending-{uuid.uuid4().hex[:6]}"


def known(d, kind, rid):
    return rid in d["clients" if kind == "C" else "matters"] or str(rid).startswith(f"{kind}-pending-")


def main(a):
    if not a:
        sys.exit(__doc__)
    d = db()
    if a[0] == "clients":
        part = a[a.index("--name") + 1] if "--name" in a else ""
        return kit.out([{"id": k, **v} for k, v in d["clients"].items() if part.lower() in v["name"].lower()])
    if a[0] == "conflicts":
        parties = [a[i + 1] for i, x in enumerate(a) if x == "--party"]
        if not parties:
            sys.exit("give at least one --party")
        kit.audit("cms.conflicts", None, parties=len(parties))
        return kit.out(conflicts(parties))
    if a[0] == "matter" and len(a) == 2:
        return kit.out({"id": a[1], **d["matters"][a[1]]})
    if a[0] == "deadlines":
        rows = d["deadlines"]
        if "--matter" in a:
            rows = [r for r in rows if r["matter"] == a[a.index("--matter") + 1]]
        if "--due-before" in a:
            rows = [r for r in rows if r["due_date"] < a[a.index("--due-before") + 1]]
        return kit.out(rows)
    if a[0] == "nextbiz":
        return print(nextbiz(a[1]))
    if a[:2] == ["client", "create"]:
        c = kit.check(json.loads(a[2]), ("name",), CLIENT, "client")
        if not change("client create", f"New client: {c['name'][:1]}. ({c.get('email', 'no email')[:3]}...)", c):
            return kit.out({"id": predicted("C"), "note": "not created yet: use this id for this job's next steps"})
        cid = new_id(d, "C")
        d["clients"][cid] = c
        save(d)
        kit.audit("cms.client.create", cid)
        return kit.out({"id": cid})
    if a[:2] == ["matter", "create"]:
        m = kit.check(json.loads(a[2]), ("client", "area", "attorney"), MATTER, "matter")
        if not known(d, "C", m["client"]):
            sys.exit(f"no client {m['client']}")
        if not change("matter create", f"New {m['area']} matter for {m['client']}, attorney {m['attorney']}", m, m["client"]):
            return kit.out({"id": predicted("M"), "note": "not opened yet: use this id for this job's next steps"})
        if str(m["client"]).startswith("C-pending-"):
            sys.exit("that client is not created yet; this step runs once its approval has run")
        mid = new_id(d, "M")
        d["matters"][mid] = {**m, "opened": datetime.date.today().isoformat()}
        save(d)
        kit.audit("cms.matter.create", m["client"], matter=mid)
        return kit.out({"id": mid})
    if a[:2] == ["deadline", "add"]:
        mid, dl = a[2], kit.check(json.loads(a[3]), ("event", "trigger_date", "due_date"), DEADLINE, "deadline")
        if mid not in d["matters"]:
            sys.exit(f"no matter {mid}")
        for k in ("trigger_date", "due_date"):
            datetime.date.fromisoformat(dl[k])
        if not change("deadline add", f"Docket {dl['event']} for {mid}: due {dl['due_date']} (trigger {dl['trigger_date']})",
                      {"matter": mid, **dl}, d["matters"][mid]["client"]):
            return
        d["deadlines"].append({"matter": mid, **dl})
        save(d)
        kit.audit("cms.deadline.add", d["matters"][mid]["client"], matter=mid)
        return kit.out({"docketed": mid, "due_date": dl["due_date"]})
    if a[:2] == ["time", "add"]:
        t = kit.check(json.loads(a[2]), ("matter", "date", "hours", "narrative"), TIME, "time entry")
        if not change("time add", f"Time {t['hours']}h on {t['matter']}: {t['narrative'][:60]}", t):
            return
        d["time"].append(t)
        save(d)
        return kit.out({"logged": t["matter"]})
    if a[0] == "letter" and len(a) == 4 and a[1] in ("engagement", "decline"):
        body = kit.check(json.loads(a[3]), ("to",), LETTER, "letter")
        if not change(f"letter {a[1]}", f"Send {a[1]} letter for {a[2]}", body, a[2]):
            return
        d["letters"].append({"kind": a[1], "for": a[2], **body, "at": datetime.datetime.now().isoformat(timespec="minutes")})
        save(d)
        kit.audit(f"cms.letter.{a[1]}", a[2])
        return kit.out({"queued": a[1], "for": a[2]})
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
