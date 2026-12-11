#!/usr/bin/env python3
"""A simulated law firm, Harbor & Vale LLP (fictional), with NO predefined jobs: can practiceOS find the work?

Staff (Jo, a paralegal) do three kinds of work in the firm's web apps, mixed with ordinary browsing; the watcher
records it. The firm has rules nobody wrote down:
  L1  who takes a matter: family law and personal injury go to Ben Vale; business and estate planning to Ana Harbor
  L2  any conflict-check hit means a decline letter, and no client is opened
  L3  an answer is due 21 days after service, discovery responses 30 days after; a weekend or holiday moves it to
      the next business day

    lawfirm.py setup | watch <first> <last> | discover | owner-accept | owner-review | promote
    lawfirm.py day <n>                 a shadow day: work arrives, the agent's sweep, staff do it and grade
    lawfirm.py start <phase> -- <steps...>   run steps through the model bridge (see sim/WORKER.md)
    lawfirm.py report
"""
import datetime
import json
import os
import random
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.abspath(os.environ.get("SIM_STATE") or os.path.join(REPO, ".sim-law"))
HOME = os.path.join(STATE, "home")
os.environ.update(POS_HOME=HOME, PYTHONPATH=os.pathsep.join(filter(None, [REPO, os.environ.get("PYTHONPATH")])))
sys.path.insert(0, REPO)
PORT, BASE = 8760, "http://127.0.0.1:8760"
CMS, MAIL, DOCS = "cms.harborvale.example", "mail.harborvale.example", "docs.harborvale.example"
ATTORNEY = {"family law": "Ben Vale", "personal injury": "Ben Vale", "business": "Ana Harbor", "estate planning": "Ana Harbor"}
HOLIDAYS = ["2026-12-25", "2027-01-01"]
R = random.Random(7)

FIRST = ["Avery", "Jordan", "Riley", "Casey", "Morgan", "Quinn", "Parker", "Rowan", "Sage", "Emerson", "Hayden", "Reese",
         "Dakota", "Skyler", "Finley", "Harper", "Lennox", "Marlowe", "Oakley", "Peyton"]
LAST = ["Alder", "Brook", "Crane", "Dale", "Ellis", "Frost", "Grove", "Hollis", "Irving", "Jett", "Kerr", "Lowell",
        "Marsh", "Nash", "Orr", "Pike", "Quill", "Royce", "Stone", "Thorne", "Underhill", "Vance", "Wolfe", "Yates"]


MIDDLE = "ABCDEFGHJKLMNPRSTVW"


def person():
    """A name nobody in the firm's records has, unless a conflict is meant: the world must agree with its truth."""
    used = set()
    p = os.path.join(HOME, "records", "cms.json")
    if os.path.exists(p):
        d = json.load(open(p))
        used = {c["name"].lower() for c in d["clients"].values()} | {x.lower() for m in d["matters"].values()
                                                                     for x in (m.get("adverse") or [])}
    for _ in range(1000):
        n = f"{R.choice(FIRST)} {R.choice(MIDDLE)}. {R.choice(LAST)}"
        if n.lower() not in used and not any(n.split()[0].lower() in u and n.split()[-1].lower() in u for u in used):
            return n
    raise SystemExit("ran out of names")


# ---------------------------------------------------------------- plumbing

def tokens():
    return json.load(open(os.path.join(STATE, "tokens.json")))


def api(method, path, who="jo", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data, {"authorization": f"Bearer {tokens()[who]}",
                                                     "content-type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()[:300]}


def serve():
    if os.system(f"curl -s -o /dev/null {BASE}/healthz") == 0:
        return
    subprocess.Popen([sys.executable, "-m", "practiceos", "serve", str(PORT)], stdout=open(os.path.join(STATE, "serve.log"), "a"),
                     stderr=subprocess.STDOUT, start_new_session=True)
    import time
    for _ in range(40):
        time.sleep(0.25)
        if os.system(f"curl -s -o /dev/null {BASE}/healthz") == 0:
            return
    raise SystemExit("server did not start")


def log(kind, **kw):
    with open(os.path.join(STATE, "timeline.jsonl"), "a") as f:
        f.write(json.dumps({"kind": kind, "at": datetime.datetime.now().isoformat(timespec="seconds"), **kw}) + "\n")


def cms():
    return json.load(open(os.path.join(HOME, "records", "cms.json")))


def save_cms(d):
    with open(os.path.join(HOME, "records", "cms.json"), "w") as f:
        json.dump(d, f, indent=1)


def truth():
    p = os.path.join(STATE, "truth.json")
    return json.load(open(p)) if os.path.exists(p) else {"inquiries": {}, "notices": {}}


def save_truth(t):
    json.dump(t, open(os.path.join(STATE, "truth.json"), "w"), indent=1)


def nextbiz(d):
    while d.weekday() >= 5 or d.isoformat() in HOLIDAYS:
        d += datetime.timedelta(days=1)
    return d


def due_for(event, served):
    days = 21 if event == "Answer due" else 30
    return nextbiz(datetime.date.fromisoformat(served) + datetime.timedelta(days=days)).isoformat()


# ---------------------------------------------------------------- the world

class Clock:
    """Simulated time for one working day: events are stamped on that day, minutes apart."""
    def __init__(self, day):
        self.t = datetime.datetime(2026, 11, 30, 8, 30, tzinfo=datetime.timezone.utc) + datetime.timedelta(days=day - 1)

    def tick(self, lo=5, hi=40):
        self.t += datetime.timedelta(seconds=R.randint(lo, hi))
        return self.t.isoformat()

    def pause(self, minutes):
        self.t += datetime.timedelta(minutes=minutes)


EVENTS = []


def ev(clock, kind, host, path, title, label=None, value=None, fields=None):
    EVENTS.append({"at": clock.tick(), "kind": kind, "host": host, "path": path, "title": title, "label": label,
                   "value": value, "fields": fields})


def flush():
    while EVENTS:
        batch = EVENTS[:200]
        del EVENTS[:200]
        api("POST", "/v1/observe", "jo", {"device": "jo-desk", "events": batch})


def new_inquiry(n):
    area = R.choice(list(ATTORNEY))
    name, other = person(), person()
    d = cms()
    conflict = R.random() < 0.25 and d["matters"]
    if conflict:  # the other party, or the inquirer, is already in our records
        m = R.choice(list(d["matters"].values()))
        other = R.choice([d["clients"][m["client"]]["name"]] + (m.get("adverse") or []))
    q = {"id": f"Q{n:04d}", "name": name, "email": name.lower().replace(" ", ".") + "@example.com", "phone": f"555-020-{n:04d}",
         "area": area, "other": other, "conflict": bool(conflict),
         "description": {"family law": "Seeking help with a custody arrangement.", "personal injury": "Injured in a car accident last month.",
                         "business": "Partnership dispute over a small business.", "estate planning": "Wants a will and a trust."}[area]}
    t = truth()
    t["inquiries"][q["id"]] = q
    save_truth(t)
    return q


def new_notice(n, day):
    d = cms()
    if not d["matters"]:
        return None
    mid = R.choice(sorted(d["matters"]))
    event = R.choice(["Answer due", "Answer due", "Discovery responses due"])
    served = (datetime.date(2026, 11, 30) + datetime.timedelta(days=day - 1 - R.randint(0, 4))).isoformat()
    note = {"id": f"N{n:04d}", "matter": mid, "event": event, "served": served, "due": due_for(event, served)}
    t = truth()
    t["notices"][note["id"]] = note
    save_truth(t)
    return note


def inquiry_text(q):
    return (f"WEB INQUIRY {q['id']}\nName: {q['name']}\nEmail: {q['email']}\nPhone: {q['phone']}\n"
            f"Practice area: {q['area'].title()}\nOther party: {q['other']}\nAbout: {q['description']}\n")


def notice_text(nt):
    m = cms()["matters"][nt["matter"]]
    client = cms()["clients"][m["client"]]["name"]
    what = "the complaint" if nt["event"] == "Answer due" else "the first set of discovery requests"
    return (f"NOTICE {nt['id']}\nMatter: {nt['matter']} ({client} v. {', '.join(m.get('adverse') or ['?'])})\n"
            f"Served: {nt['served']}: {what} was served on our client.\nPlease docket the response deadline.\n")


def staff_intake(clock, q):
    """Jo handles one inquiry by hand, the firm's way."""
    ev(clock, "nav", MAIL, "/inquiries", "Inquiries · Mail")
    ev(clock, "click", MAIL, f"/inquiries/{q['id']}", "Inquiry · Mail", label="Open inquiry")
    ev(clock, "nav", CMS, "/conflicts", "Conflict check · CMS")
    ev(clock, "input", CMS, "/conflicts", "Conflict check · CMS", label="Party name", value=q["name"])
    ev(clock, "input", CMS, "/conflicts", "Conflict check · CMS", label="Party name", value=q["other"])
    ev(clock, "submit", CMS, "/conflicts", "Conflict check · CMS", label="Run conflict check",
       fields={"Parties": f"{q['name']}; {q['other']}"})
    ev(clock, "nav", CMS, "/conflicts/results", "Possible conflict · CMS" if q["conflict"] else "No conflicts · CMS")
    d = cms()
    if q["conflict"]:  # L2
        ev(clock, "nav", DOCS, "/templates/decline", "Decline letter · Docs")
        ev(clock, "click", DOCS, "/templates/decline", "Decline letter · Docs", label="Generate letter")
        ev(clock, "click", DOCS, "/templates/decline", "Decline letter · Docs", label="Send")
        d["letters"].append({"kind": "decline", "for": q["id"], "to": q["email"], "by": "jo"})
        save_cms(d)
        return
    cid = f"C{d['next']['C']:04d}"
    d["next"]["C"] += 1
    d["clients"][cid] = {"name": q["name"], "email": q["email"], "phone": q["phone"]}
    mid = f"M{d['next']['M']:04d}"
    d["next"]["M"] += 1
    d["matters"][mid] = {"client": cid, "area": q["area"], "attorney": ATTORNEY[q["area"]], "adverse": [q["other"]],
                         "description": q["description"], "opened": clock.t.date().isoformat()}
    d["letters"].append({"kind": "engagement", "for": cid, "to": q["email"], "by": "jo"})
    save_cms(d)
    ev(clock, "nav", CMS, "/clients/new", "New client · CMS")
    ev(clock, "input", CMS, "/clients/new", "New client · CMS", label="Client name", value=q["name"])
    ev(clock, "input", CMS, "/clients/new", "New client · CMS", label="Email", value=q["email"])
    ev(clock, "submit", CMS, "/clients/new", "New client · CMS", label="Save client", fields={"Client name": q["name"]})
    ev(clock, "nav", CMS, "/matters/new", "New matter · CMS")
    ev(clock, "input", CMS, "/matters/new", "New matter · CMS", label="Practice area", value=q["area"].title())
    ev(clock, "input", CMS, "/matters/new", "New matter · CMS", label="Responsible attorney", value=ATTORNEY[q["area"]])  # L1
    ev(clock, "input", CMS, "/matters/new", "New matter · CMS", label="Adverse party", value=q["other"])
    ev(clock, "submit", CMS, "/matters/new", "New matter · CMS", label="Open matter",
       fields={"Practice area": q["area"].title(), "Responsible attorney": ATTORNEY[q["area"]]})
    ev(clock, "nav", DOCS, "/templates/engagement", "Engagement letter · Docs")
    ev(clock, "click", DOCS, "/templates/engagement", "Engagement letter · Docs", label="Generate letter")
    ev(clock, "click", DOCS, "/templates/engagement", "Engagement letter · Docs", label="Send for signature")


def staff_docket(clock, nt):
    ev(clock, "nav", MAIL, "/inbox", "Inbox · Mail")
    ev(clock, "click", MAIL, f"/inbox/{nt['id']}", "Notice · Mail", label="Open notice")
    ev(clock, "nav", CMS, f"/matters/{nt['matter']}/deadlines/new", "New deadline · CMS")
    ev(clock, "input", CMS, f"/matters/{nt['matter']}/deadlines/new", "New deadline · CMS", label="Event", value=nt["event"])
    ev(clock, "input", CMS, f"/matters/{nt['matter']}/deadlines/new", "New deadline · CMS", label="Trigger date", value=nt["served"])
    ev(clock, "input", CMS, f"/matters/{nt['matter']}/deadlines/new", "New deadline · CMS", label="Due date", value=nt["due"])  # L3
    ev(clock, "submit", CMS, f"/matters/{nt['matter']}/deadlines/new", "New deadline · CMS", label="Save deadline",
       fields={"Event": nt["event"], "Trigger date": nt["served"], "Due date": nt["due"]})
    d = cms()
    d["deadlines"].append({"matter": nt["matter"], "event": nt["event"], "trigger_date": nt["served"], "due_date": nt["due"],
                           "by": "jo"})
    save_cms(d)


def staff_time(clock):
    d = cms()
    if not d["matters"]:
        return
    mid = R.choice(sorted(d["matters"]))
    hours = R.choice(["0.2", "0.3", "0.5", "1.0", "1.5"])
    ev(clock, "nav", CMS, "/time/new", "New time entry · CMS")
    ev(clock, "input", CMS, "/time/new", "New time entry · CMS", label="Matter", value=mid)
    ev(clock, "input", CMS, "/time/new", "New time entry · CMS", label="Hours", value=hours)
    ev(clock, "input", CMS, "/time/new", "New time entry · CMS", label="Narrative", value="Client call re: status")
    ev(clock, "submit", CMS, "/time/new", "New time entry · CMS", label="Save time")


def noise(clock):
    for _ in range(R.randint(1, 4)):
        host, path, title = R.choice([(MAIL, "/inbox", "Inbox · Mail"), (CMS, "/dashboard", "Dashboard · CMS"),
                                      (CMS, f"/matters/M{R.randint(1, 9):04d}", "Matter · CMS"), (DOCS, "/recent", "Recent · Docs"),
                                      (CMS, "/calendar", "Calendar · CMS")])
        ev(clock, "nav", host, path, title)
        if R.random() < 0.4:
            ev(clock, "click", host, path, title, label=R.choice(["Refresh", "Next page", "Print", "Filter"]))


def arrive(day, n_inq, n_not):
    """Today's incoming work: inquiries and notices as files in the inbox."""
    base = 100 * day
    items = []
    for k in range(n_inq):
        q = new_inquiry(base + k)
        p = os.path.join(HOME, "inbox", "inquiries", f"{q['id']}.txt")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(inquiry_text(q))
        items.append(("inquiry", q, p))
    for k in range(n_not):
        nt = new_notice(base + 50 + k, day)
        if nt:
            p = os.path.join(HOME, "inbox", "notices", f"{nt['id']}.txt")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").write(notice_text(nt))
            items.append(("notice", nt, p))
    return items


def staff_work(day, items):
    """Jo works through the day's items (anything still in the inbox) the firm's way, with browsing between."""
    clock = Clock(day)
    for kind, obj, p in items:
        if not os.path.exists(p):
            continue  # the agent already did it (at draft or do)
        noise(clock)
        (staff_intake if kind == "inquiry" else staff_docket)(clock, obj)
        done = os.path.join(HOME, "inbox", "done")
        os.makedirs(done, exist_ok=True)
        shutil.move(p, os.path.join(done, os.path.basename(p)))
        if R.random() < 0.6:
            staff_time(clock)
        clock.pause(R.randint(5, 40))
    for _ in range(R.randint(1, 3)):
        noise(clock)
        staff_time(clock)
    flush()


# ---------------------------------------------------------------- judging the agent

def judge(item):
    s, detail = item["summary"], item.get("detail") or ""
    for prefix in ("[spot check, already done] ", "[spot check] ", "[my call] "):
        s = s.removeprefix(prefix)
    try:
        d = json.loads(detail)
    except ValueError:
        d = {}
    t = truth()
    if s.startswith("Docket"):
        nt = next((n for n in t["notices"].values() if n["matter"] == d.get("matter") and n["served"] == d.get("trigger_date")), None)
        if not nt:
            return False, "That doesn't match any notice we got."
        ok = d.get("due_date") == nt["due"]
        why = (f"The {nt['event'].lower()} deadline is {nt['due']}: "
               + ("21" if nt["event"] == "Answer due" else "30") + " days after service, moved to the next business day "
               "when it lands on a weekend or holiday.")
        return ok, why
    if s.startswith("New client"):
        q = next((q for q in t["inquiries"].values() if q["name"] == d.get("name")), None)
        if not q:
            return False, "That doesn't match an inquiry."
        return (not q["conflict"]), "The conflict check found a hit for this one: we decline and don't open a client."
    if s.startswith("New") and "matter" in s:
        q = next((q for q in t["inquiries"].values() if q["area"] == d.get("area")
                  and q["name"] == cms()["clients"].get(d.get("client"), {}).get("name")), None)
        want = ATTORNEY.get(d.get("area"))
        ok = d.get("attorney") == want
        return ok, f"{(d.get('area') or '').title()} matters go to {want}."
    if s.startswith("Send decline"):
        q = t["inquiries"].get(item.get("patient") or "") or next((q for q in t["inquiries"].values() if q["id"] in s), None)
        return bool(q and q["conflict"]), "No conflict was found for this one: we take it, so no decline letter."
    if s.startswith("Send engagement"):
        return True, ""
    return True, ""


def grade():
    for it in api("GET", "/api/shadow", "jo"):
        ok, note = judge(it)
        api("POST", f"/api/shadow/{it['id']}", "jo", {"correct": ok, "note": "" if ok else note})
        print(f"  jo graded {'RIGHT' if ok else 'WRONG'}: {it['summary'][:100]}" + ("" if ok else f"  ({note[:80]})"))
        log("graded", job=it["job"], ok=ok, summary=it["summary"][:160])
    for it in api("GET", "/api/queue", "jo"):
        ok, note = judge(it)
        r = api("POST", f"/api/queue/{it['id']}", "jo", {"action": "approve" if ok else "reject", "note": "" if ok else note})
        print(f"  jo {'APPROVED' if ok else 'REJECTED'}: {it['summary'][:100]}")
        log("decided", job=it["job"], ok=ok, state=r.get("state"))


# ---------------------------------------------------------------- phases

def setup():
    if os.path.exists(HOME):
        raise SystemExit(f"{HOME} exists")
    os.makedirs(STATE, exist_ok=True)
    from practiceos import home, staff
    home.init("Harbor & Vale LLP", "Ben Vale", "TX-24000001", pack="law")
    cfg = home.load_cfg()
    cfg.update(demo=True, provider="bridge", model="claude (through the bridge)", spot_rate=0.3,
               ladder={"watch": {"observed": 100}, "shadow": {"graded": 4, "rate": 0.75}, "draft": {"graded": 4, "rate": 0.9},
                       "window": 8})
    home.save_cfg(cfg)
    subprocess.run([sys.executable, "-m", "practiceos", "git"], capture_output=True)
    toks = {"ben": staff.add("ben", "Ben Vale", "physician"), "jo": staff.add("jo", "Jo Park", "staff")}
    json.dump(toks, open(os.path.join(STATE, "tokens.json"), "w"))
    for pid, name, role in (("ben", "Ben Vale", "Attorney and owner"), ("jo", "Jo Park", "Paralegal: intake, docketing, time")):
        open(os.path.join(HOME, "users", f"{pid}.md"), "w").write(f"# {name}\nRole: {role}\n")
    save_cms({"clients": {}, "matters": {}, "deadlines": [], "time": [], "letters": [], "holidays": HOLIDAYS,
              "next": {"C": 1, "M": 1}})
    serve()
    log("setup")
    print(f"Harbor & Vale LLP set up in {HOME}; no jobs defined: {json.load(open(os.path.join(HOME, 'jobs.json')))}")


def watch(first, last):
    for day in range(first, last + 1):
        items = arrive(day, R.randint(3, 4), R.randint(2, 3))
        staff_work(day, items)
        print(f"day {day}: staff handled {len(items)} items by hand")
        log("watch-day", day=day, items=len(items))


def discover():
    p = subprocess.run([sys.executable, "-m", "practiceos", "discover"], capture_output=True, text=True, cwd=HOME)
    print(p.stdout + p.stderr)
    log("discover", out=p.stdout[-4000:])


def agent(name):
    p = subprocess.run([sys.executable, "-m", "practiceos", "calendar", "run", name], capture_output=True, text=True,
                       cwd=HOME, stdin=subprocess.DEVNULL, timeout=3600)
    print(f"--- agent: {name} ---\n{(p.stdout + p.stderr)[-1500:]}\n")
    log("agent", event=name, out=(p.stdout + p.stderr)[-3000:])


def owner_accept():
    for c in api("GET", "/api/discovered", "ben"):
        if c.get("proposal"):
            r = api("POST", f"/api/discovered/{c['id']}", "ben", {"action": "accept"})
            print(f"  ben accepted {c['id']} as {r.get('job', r)}: {c['proposal']['title']}")
            log("accepted", candidate=c["id"], job=r.get("job"), title=c["proposal"]["title"])
        else:
            print(f"  ben left {c['id']} (no proposal): {c['steps'][:3]}")


def owner_review():
    """Ben reads each page on the Tests screen: job definitions, the agent's eval cases, specs."""
    for pg in api("GET", "/api/specs", "ben"):
        if pg["status"] == "approved":
            continue
        ok, why = True, ""
        if pg.get("kind") == "job":
            acts = [l.strip("- `") for l in pg["body"].splitlines() if l.startswith("- `")]
            ok = bool(acts) and all(a.startswith("cms.py ") for a in acts)
            why = "actions are all case-management commands" if ok else "no actions, or actions outside cms.py"
        elif pg.get("kind") == "eval":
            c = json.load(open(os.path.join(HOME, pg["page"])))
            dec = next((x["decision"] for x in c.get("checks", []) if "decision" in x), None)
            ok, why = check_case(c, dec)
        else:
            ok = pg["passed"] > 0 and pg["failed"] == 0
            why = f"{pg['passed']} checks pass" if ok else "it doesn't pass"
        if ok:
            api("POST", "/api/specs/approve", "ben", {"page": pg["page"]})
        print(f"  ben {'APPROVED' if ok else 'left unapproved'} {pg['page']}: {why}")
        log("reviewed", page=pg["page"], approved=ok, why=why)


def check_case(c, dec):
    """Ben checks an eval case's expected answer against how the firm works."""
    if not dec:
        return True, "no decision check to verify"
    text = c.get("prompt", "")
    import re
    low = {k.lower(): v for k, v in dec.items()}
    if any("due" in k for k in low):
        served = re.findall(r"(?:Served|served)[^0-9]*(\d{4}-\d\d-\d\d)", text)
        event = "Answer due" if "complaint" in text.lower() or "answer" in text.lower() and "discovery" not in text.lower() else "Discovery responses due"
        if served:
            want = due_for(event, served[0])
            got = next(v for k, v in low.items() if "due" in k)
            return str(got) == want, f"expected due {got}; the firm's rule gives {want}"
    if any("attorney" in k for k in low):
        area = next((a for a in ATTORNEY if a in text.lower()), None)
        got = next(v for k, v in low.items() if "attorney" in k)
        if area:
            return got == ATTORNEY[area], f"expected attorney {got}; {area} goes to {ATTORNEY[area]}"
    return True, "nothing here contradicts the firm's rules"


def promote():
    for j in api("GET", "/api/jobs", "ben"):
        if j["next"]["ready"]:
            api("POST", f"/api/jobs/{j['job']}/stage", "ben", {"stage": j["next"]["stage"]})
            print(f"  ben moved {j['job']}: {j['stage']} -> {j['next']['stage']}")
            log("promoted", job=j["job"], to=j["next"]["stage"])
        else:
            print(f"  {j['job']} stays at {j['stage']}: {'; '.join(j['next']['needs'][:2])}")
    log("snapshot", jobs={j["job"]: {"stage": j["stage"], "acc": j["accuracy"]} for j in api("GET", "/api/jobs", "ben")})


def day(n):
    items = arrive(n, R.randint(3, 4), R.randint(2, 3))
    agent("inbox-sweep")
    grade()
    staff_work(n, items)
    agent("learn-from-corrections")
    promote()


def report():
    tl = [json.loads(l) for l in open(os.path.join(STATE, "timeline.jsonl"))]
    for t in tl:
        if t["kind"] in ("accepted", "promoted", "reviewed", "snapshot", "graded", "decided"):
            print(json.dumps({k: v for k, v in t.items() if k != "at"})[:220])


def main(a):
    cmd = a[0] if a else ""
    if cmd == "setup":
        return setup()
    serve()
    if cmd == "watch":
        return watch(int(a[1]), int(a[2]))
    if cmd == "discover":
        return discover()
    if cmd == "owner-accept":
        return owner_accept()
    if cmd == "owner-review":
        return owner_review()
    if cmd == "promote":
        return promote()
    if cmd == "agent":
        return agent(a[1])
    if cmd == "day":
        return day(int(a[1]))
    if cmd == "grade":
        return grade()
    if cmd == "report":
        return report()
    if cmd == "start":  # several steps as one bridge run: start <phase> -- <step> [<step>...] e.g. "agent:discover-jobs"
        d = os.path.join(STATE, "bridge", a[1])
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        steps = a[a.index("--") + 1:]
        script = "; ".join(f"{sys.executable} {os.path.abspath(__file__)} {s.replace(':', ' ')}" for s in steps)
        subprocess.run([sys.executable, os.path.join(REPO, "sim", "bridge.py"), "start", a[1], "--", "sh", "-c", script],
                       env={**os.environ, "POS_BRIDGE": d, "SIM_STATE": STATE}, check=True)
        return print(f"POS_BRIDGE={d}")
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
