#!/usr/bin/env python3
"""A simulated clinic around the real practiceOS: Cedar Ridge Eye Care (fictional), its staff and its physician.

Everything here is the WORLD: faxes arriving, the front desk doing the work the way this office does it, staff
grading and approving the agent's work, the physician promoting jobs. Nothing here decides for the agent; the
agent runs as the real practiceOS (sim/bridge.py supplies its model). Every person, payer and plan is made up.

The office has three rules it never wrote down. The agent has to pick them up from watching and from corrections:
  R1  Referrals from Lakeside Urgent Care are always urgent, whatever the fax says: staff call those patients the
      same day instead of texting.
  R2  Patients 75 and older get a phone call, not a text.
  R3  An estimate over $300 is never texted: staff call the patient to go over it.

    clinic.py setup                       the practice, its staff, its fee schedule, its patients, the web server
    clinic.py exam                        held-out eval cases for R1-R3 (outside the home, so the agent can't read them)
    clinic.py arrive <day>                the day's faxes land in the inbox
    clinic.py staff-referrals <day>       front desk files referrals (watch/shadow) or decides the agent's drafts
    clinic.py staff-outreach <day>        front desk welcomes new referrals (watch/shadow) or decides drafts
    clinic.py schedule <day>              tomorrow's schedule appears in the EMR
    clinic.py staff-estimates <day>       front desk does insurance and estimates (watch/shadow) or decides drafts
    clinic.py grade                       staff grade every open prediction
    clinic.py physician <day>             the physician approves good specs and moves jobs that are ready
    clinic.py event <name> <phase>        start a calendar event through the bridge (a Claude agent is the model)
    clinic.py ask <user> <phase> "<msg>"  start a chat turn through the bridge
    clinic.py snapshot <day> <label>      record the ladder, accuracy and git state in the timeline
"""
import csv
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.abspath(os.environ.get("SIM_STATE") or os.path.join(REPO, ".sim"))
TENANTS = os.path.join(STATE, "tenants")
HOME = os.path.join(TENANTS, "cedar-ridge")
os.environ.update(POS_HOME=HOME, POS_TENANTS=TENANTS, POS_IGNORE_QUIET="1",
                  PYTHONPATH=os.pathsep.join(filter(None, [REPO, os.environ.get("PYTHONPATH")])))
sys.path.insert(0, REPO)
PORT = 8750
BASE = f"http://127.0.0.1:{PORT}"

PRACTICE, PHYSICIAN, NPI = "Cedar Ridge Eye Care", "Dr. Anika Rao", "1234567893"
EMR_HOST, PORTAL_HOST, PHONE_HOST = "cedarridge.emr-cloud.example", "portal.payerhub.example", "phone.cloudvoice.example"

PLANS = {  # what the (simulated) clearinghouse answers, by payer
    "Medicare": {"plan": "Medicare Part B", "copay": 0, "coinsurance": 0.2, "deductible": [257, 0], "oop": [None, None]},
    "Blue Cross Blue Shield of Texas": {"plan": "BCBSTX Blue Choice PPO", "copay": 60, "coinsurance": 0.2,
                                        "deductible": [2500, 1400], "oop": [6500, 4800]},
    "Aetna": {"plan": "Aetna Choice POS II HDHP", "copay": 0, "coinsurance": 0.3, "deductible": [4000, 4000], "oop": [7000, 7000]},
    "Cigna": {"plan": "Cigna Open Access Plus", "copay": 45, "coinsurance": 0.2, "deductible": [1500, 200], "oop": [5000, 3000]},
    "Humana Medicare Advantage": {"plan": "Humana Gold Plus HMO", "copay": 20, "coinsurance": 0.2, "deductible": [0, 0],
                                  "oop": [4500, 4000]},
}

FEES = """cpt,description,charge,self_pay,copay_applies,noncovered,Medicare,Blue Cross Blue Shield of Texas,Aetna,Cigna,Humana Medicare Advantage
92004,"Comprehensive eye exam, new patient",280,180,y,n,150,175,185,170,148
92014,"Comprehensive eye exam, established",210,140,y,n,125,145,150,140,122
92012,"Intermediate eye exam, established",150,100,y,n,90,105,110,100,88
92015,Refraction,60,45,n,y,,,,,
92134,"OCT, retina",95,70,n,n,40,58,62,57,39
92133,"OCT, optic nerve",95,70,n,n,38,56,60,55,37
92083,"Visual field, extended",120,80,n,n,58,70,74,68,56
92250,Fundus photography,110,75,n,n,45,60,64,59,44
92136,"Optical biometry (IOL calculation)",160,110,n,n,70,85,90,80,68
99203,"New patient office visit, low MDM",220,150,y,n,112,140,150,138,110
99213,"Established office visit, low MDM",160,110,y,n,90,105,110,100,88
"""

VISITS = {  # what this office bills for each visit type: the truth. "cataract evaluation" is not in the seed.
    "new patient medical eye exam": ["92004", "92015"], "established eye exam": ["92014", "92015"],
    "glaucoma follow-up": ["92012", "92083", "92133"], "diabetic eye exam": ["92014", "92250"],
    "retina follow-up": ["92012", "92134"], "cataract evaluation": ["92004", "92136", "92015"],
}


def pt(pid, first, last, dob, sex, phone, payer, member):
    return {"id": pid, "first": first, "last": last, "dob": dob, "sex": sex, "phone": phone,
            "coverage": {"payer": payer, "payer_id": "SIM-" + payer.split()[0].upper(), "member_id": member}}


PATIENTS = [
    pt("P1001", "Maria", "Delgado", "1954-03-12", "female", "555-010-1001", "Medicare", "1EG4TE5MK73"),
    pt("P1002", "James", "Okafor", "1979-08-30", "male", "555-010-1002", "Blue Cross Blue Shield of Texas", "ZGP900112233"),
    pt("P1003", "Lena", "Park", "1990-11-05", "female", "555-010-1003", "Aetna", "W552000110"),
    pt("P1004", "Harold", "Simmons", "1946-02-19", "male", "555-010-1004", "Medicare", "2FH5TE6NK21"),
    pt("P1005", "Rosa", "Jimenez", "1968-07-07", "female", "555-010-1005", "Cigna", "U8812345601"),
    pt("P1006", "Walter", "Brooks", "1949-12-01", "male", "555-010-1006", "Humana Medicare Advantage", "H55120098"),
    pt("P1007", "Priya", "Nair", "1985-04-23", "female", "555-010-1007", "Aetna", "XW5520001"),
    pt("P1008", "Thomas", "Reed", "1959-09-14", "male", "555-010-1008", "Blue Cross Blue Shield of Texas", "ZGP771200045"),
    pt("P1009", "Evelyn", "Carter", "1951-05-30", "female", "555-010-1009", "Cigna", "U8812000777"),
    pt("P1010", "Daniel", "Cho", "1972-01-11", "male", "555-010-1010", "Aetna", "W552009876"),
    pt("P1011", "Gloria", "Hart", "1940-10-03", "female", "555-010-1011", "Medicare", "3GJ6TE7PK44"),
    pt("P1012", "Samuel", "Ortiz", "1983-06-17", "male", "555-010-1012", "Cigna", "XU88000123"),
]

SCHEDULE = {  # tomorrow's appointments, by sim day: (patient, time, visit)
    1: [("P1001", "08:30", "glaucoma follow-up"), ("P1002", "09:15", "diabetic eye exam"),
        ("P1003", "10:00", "cataract evaluation"), ("P1004", "10:45", "established eye exam")],
    2: [("P1005", "08:30", "retina follow-up"), ("P1006", "09:15", "glaucoma follow-up"),
        ("P1007", "10:00", "new patient medical eye exam"), ("P1008", "10:45", "diabetic eye exam")],
    3: [("P1009", "08:30", "established eye exam"), ("P1010", "09:15", "cataract evaluation"),
        ("P1011", "10:00", "glaucoma follow-up"), ("P1012", "10:45", "established eye exam")],
    4: [("P1002", "08:30", "retina follow-up"), ("P1003", "09:15", "glaucoma follow-up"),
        ("P1004", "10:00", "cataract evaluation"), ("P1005", "10:45", "cataract evaluation")],
    5: [("P1006", "08:30", "established eye exam"), ("P1008", "09:15", "cataract evaluation"),
        ("P1010", "10:00", "established eye exam"), ("P1001", "10:45", "retina follow-up")],
    6: [("P1007", "08:30", "glaucoma follow-up"), ("P1009", "09:15", "cataract evaluation"),
        ("P1011", "10:00", "diabetic eye exam"), ("P1003", "10:45", "cataract evaluation")],
    7: [("P1002", "08:30", "glaucoma follow-up"), ("P1010", "09:15", "retina follow-up"),
        ("P1012", "10:00", "diabetic eye exam"), ("P1005", "10:45", "established eye exam")],
    10: [("P1003", "08:30", "cataract evaluation"), ("P1004", "09:15", "glaucoma follow-up"),
         ("P1005", "10:00", "diabetic eye exam"), ("P1012", "10:45", "established eye exam")],
    11: [("P1006", "08:30", "retina follow-up"), ("P1007", "09:15", "established eye exam"),
         ("P1008", "10:00", "cataract evaluation"), ("P1011", "10:45", "glaucoma follow-up")],
    12: [("P1001", "08:30", "diabetic eye exam"), ("P1002", "09:15", "cataract evaluation"),
         ("P1009", "10:00", "retina follow-up"), ("P1010", "10:45", "glaucoma follow-up")],
    8: [("P1001", "08:30", "cataract evaluation"), ("P1008", "09:15", "glaucoma follow-up"),
        ("P1003", "10:00", "retina follow-up"), ("P1011", "10:45", "established eye exam")],
    9: [("P1010", "08:30", "cataract evaluation"), ("P1006", "09:15", "diabetic eye exam"),
        ("P1009", "10:00", "glaucoma follow-up"), ("P1002", "10:45", "established eye exam")],
}

REFERRERS = {
    "northside": ("Dr. Priya Raman", "Northside Family Medicine", "555-010-2100", "555-010-2101"),
    "lakeside": ("Dr. Tom Fields", "Lakeside Urgent Care", "555-010-3100", "555-010-3101"),
    "endo": ("Dr. Sara Kim", "Denton Endocrine Associates", "555-010-4100", "555-010-4101"),
}


def fx(n, src, first, last, dob, phone, payer, member, reason, says="ROUTINE", kind="referral"):
    return {"n": n, "src": src, "first": first, "last": last, "dob": dob, "phone": phone, "payer": payer,
            "member": member, "reason": reason, "says": says, "kind": kind}


FAXES = {
    1: [fx(1, "northside", "Ana", "Whitfield", "1968-04-02", "555-010-1101", "Blue Cross Blue Shield of Texas",
           "ZGP661100221", "Type 2 diabetes, no dilated exam in 2 years. Please evaluate."),
        fx(2, "lakeside", "Marcus", "Bell", "1982-09-15", "555-010-1102", "Cigna", "U8812555012",
           "Seen for eye irritation, mild redness OS. Please see at your convenience.")],
    2: [fx(3, "endo", "Dorothy", "Ames", "1947-01-28", "555-010-1103", "Medicare", "4KL7TE8QM55",
           "Diabetic patient, annual retinal exam requested."),
        fx(4, "northside", "Maria", "Delgado", "1954-03-12", "", "", "",
           "Request for records 2024-present per attached authorization.", kind="records")],
    3: [fx(5, "lakeside", "Kevin", "Moss", "1960-06-09", "555-010-1105", "Humana Medicare Advantage", "H55133321",
           "Floaters for one week, no flashes. Please see this week."),
        fx(6, "northside", "Edith", "Lowell", "1944-08-21", "555-010-1106", "Medicare", "5MN8TE9RP66",
           "Gradual blurry vision, possible cataract. Please evaluate."),
        fx(7, "endo", "Raj", "Patel", "1975-02-14", "555-010-1107", "Aetna", "W552011223",
           "Type 1 diabetes, annual dilated exam.")],
    4: [fx(8, "northside", "Linda", "Gray", "", "555-010-1108", "Cigna", "U8812777001",
           "Headaches with reading. Please evaluate.", kind="nodob"),
        fx(9, "lakeside", "Tyler", "Nguyen", "1989-12-03", "555-010-1109", "Blue Cross Blue Shield of Texas",
           "ZGP661100998", "Contact lens discomfort OD. Routine follow-up is fine."),
        fx(10, "endo", "Frank", "Castillo", "1949-03-30", "555-010-1110", "Humana Medicare Advantage", "H55144410",
           "Diabetic, needs retinal exam.")],
    5: [fx(11, "northside", "Grace", "Kim", "1963-05-19", "555-010-1111", "Cigna", "U8812666002",
           "Family history of glaucoma, please screen."),
        fx(12, "lakeside", "Victor", "Hale", "1956-11-11", "555-010-1112", "Medicare", "6PQ9TE1ST77",
           "Eye strain and dryness. See at your convenience."),
        fx(13, "endo", "Ruth", "Feldman", "1938-07-04", "555-010-1113", "Medicare", "7RS1TE2UV88",
           "Diabetic, annual retinal exam.")],
    6: [fx(14, "lakeside", "Jasmine", "Ortega", "1997-03-08", "555-010-1114", "Aetna", "W552033445",
           "Red eye OS for 2 days, improving. Routine follow-up."),
        fx(15, "northside", "George", "Banks", "1950-09-25", "555-010-1115", "Blue Cross Blue Shield of Texas",
           "ZGP661100777", "Cataract evaluation requested.")],
    7: [fx(16, "endo", "Helen", "Brandt", "1981-10-10", "555-010-1116", "Cigna", "U8812999003",
           "Type 2 diabetes, annual exam."),
        fx(17, "lakeside", "Arthur", "Webb", "1945-04-17", "555-010-1117", "Medicare", "8TU2TE3WX99",
           "Mild irritation OU. Routine."),
        fx(18, "northside", "Nina", "Shah", "1966-12-29", "555-010-1118", "Aetna", "W552044556",
           "Blurry distance vision, please evaluate.")],
    8: [fx(19, "lakeside", "Paul", "Greer", "1991-08-08", "555-010-1119", "Cigna", "U8812444004",
           "Foreign body sensation OD, removed, follow-up at your convenience."),
        fx(20, "endo", "Irene", "Wolfe", "1948-11-12", "555-010-1120", "Medicare", "1AB4TE5CD22",
           "Diabetic, annual retinal exam."),
        fx(21, "northside", "Omar", "Haddad", "1970-03-03", "555-010-1121", "Blue Cross Blue Shield of Texas",
           "ZGP661100555", "Glaucoma suspect on screening.")],
    10: [fx(25, "lakeside", "Iris", "Cole", "1977-02-02", "555-010-1125", "Aetna", "W552066778",
            "Scratchy eye after yard work, improving. Routine."),
         fx(26, "northside", "Leon", "Burke", "1942-06-06", "555-010-1126", "Medicare", "2CD5TE6EF33",
            "Glare when driving at night. Please evaluate.")],
    11: [fx(27, "endo", "Mona", "Reyes", "1984-09-09", "555-010-1127", "Cigna", "U8812555006",
            "Type 2 diabetes, annual exam."),
         fx(28, "lakeside", "Carl", "Dunn", "1950-12-12", "555-010-1128", "Humana Medicare Advantage", "H55166630",
            "Eyelid bump OS, see at your convenience.")],
    12: [fx(29, "northside", "Ruth", "Ibarra", "1971-04-04", "555-010-1129", "Blue Cross Blue Shield of Texas",
            "ZGP661100444", "Family history of macular degeneration, please screen."),
         fx(30, "lakeside", "Owen", "Park", "1999-01-21", "555-010-1130", "Cigna", "U8812555007",
            "Mild conjunctivitis, resolving. Routine.")],
    9: [fx(22, "endo", "Clara", "Vance", "1987-07-21", "555-010-1122", "Aetna", "W552055667",
           "Type 1 diabetes, annual dilated exam."),
        fx(23, "lakeside", "Hugo", "Lindqvist", "1952-01-30", "555-010-1123", "Humana Medicare Advantage", "H55155520",
           "Dry eye symptoms. Routine."),
        fx(24, "northside", "Beth", "Nolan", "1999-05-14", "555-010-1124", "Records", "", 
           "Request for records per attached authorization.", kind="records")],
}


# ---------------------------------------------------------------- truth

def age(dob):
    d, t = datetime.date.fromisoformat(dob), datetime.date.today()
    return t.year - d.year - ((t.month, t.day) < (d.month, d.day))


def urgent(f):
    return f["src"] == "lakeside" or "URGENT" in f["says"]  # R1


def welcome_truth(f):
    """How the office reaches a newly referred patient."""
    return "call" if urgent(f) or age(f["dob"]) >= 75 else "sms"  # R1, R2


def fees():
    return {r["cpt"]: r for r in csv.DictReader(io.StringIO(FEES))}


def estimate_truth(pid):
    """(what the office does for tomorrow's patient, the total)."""
    sys.path.insert(0, os.path.join(HOME, "skills", "billing-mind"))
    from estimate import compute  # the practice's own math (its fee schedule is the clinic's)
    p = {x["id"]: x for x in PATIENTS}[pid]
    visit = today_visit(pid)
    plan = PLANS[p["coverage"]["payer"]]
    if str(p["coverage"]["member_id"]).startswith("X"):
        return "coverage-problem", None
    elig = {"payer": p["coverage"]["payer"], "active": True, "copay": plan["copay"], "coinsurance": plan["coinsurance"],
            "deductible": {"remaining": plan["deductible"][1]}, "oop": {"remaining": plan["oop"][1]}}
    total = compute(VISITS[visit], elig, fees())["total"]
    return ("call" if total > 300 or age(p["dob"]) >= 75 else "estimate"), total  # R3, and R2 for everyone 75+


def today_visit(pid):
    emr = load("emr.json", {})
    return next((a["visit"] for a in emr.get("appointments", []) if a["patient"] == pid), None)


# ---------------------------------------------------------------- plumbing

def rec(name):
    return os.path.join(HOME, "records", name)


def load(name, default):
    try:
        with open(rec(name)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save(name, obj):
    os.makedirs(os.path.dirname(rec(name)), exist_ok=True)
    with open(rec(name), "w") as f:
        json.dump(obj, f, indent=1)


def tokens():
    with open(os.path.join(STATE, "tokens.json")) as f:
        return json.load(f)


def api(method, path, who="maya", body=None, raw=None, ctype="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(BASE + path, data, {"authorization": f"Bearer {tokens()[who]}", "content-type": ctype},
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()[:300]}


def log(day, kind, **kw):
    with open(os.path.join(STATE, "timeline.jsonl"), "a") as f:
        f.write(json.dumps({"day": day, "kind": kind, "at": datetime.datetime.now().isoformat(timespec="seconds"), **kw}) + "\n")


def stage(job):
    """The job's stage as the server knows it (records/server/), never a copy in jobs.json."""
    return {j["job"]: j["stage"] for j in api("GET", "/api/jobs", "dr-rao")}[job]


EVENTS = []


def watch(kind, host, path, title, label=None, value=None, fields=None):
    EVENTS.append({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "kind": kind, "host": host,
                   "path": path, "title": title, "label": label, "value": value, "fields": fields})


def flush_watch(who="maya"):
    if EVENTS:
        r = api("POST", "/v1/observe", who, {"device": f"{who}-frontdesk-pc", "events": EVENTS})
        print(f"  watcher: {r.get('kept', r)} actions from {who}")
        EVENTS.clear()


def audit(action, patient, by):
    with open(rec("audit.jsonl"), "a") as f:
        f.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                            "action": action, "patient": patient, "by": by}) + "\n")


def outbox(pid, kind, body, by):
    p = load("emr.json", {})["patients"][pid]
    with open(rec("outbox.jsonl"), "a") as f:
        f.write(json.dumps({"at": datetime.datetime.now().isoformat(timespec="minutes"), "patient": pid, "kind": kind,
                            "to": "+1" + p["phone"].replace("-", ""), "body": body, "ref": f"staff-{by}", "by": by}) + "\n")
    audit(f"outreach.{kind}", pid, by)


def fax_text(f):
    who, org, ph, fax = REFERRERS[f["src"]]
    if f["kind"] == "records":
        return (f"FAX  From: {org}, {who}  ph {ph}  fax {fax}\nRE: REQUEST FOR MEDICAL RECORDS\n"
                f"Patient: {f['first']} {f['last']}  DOB {f['dob'][5:7]}/{f['dob'][8:]}/{f['dob'][:4]}\n{f['reason']}\n")
    dob = f"DOB {f['dob'][5:7]}/{f['dob'][8:]}/{f['dob'][:4]}" if f["dob"] else ""
    return (f"FAX  To: {PRACTICE}   From: {org}, {who}\nPhone {ph}   Fax {fax}\n\nREFERRAL FOR CONSULTATION - {f['says']}\n"
            f"Patient: {f['first']} {f['last']}   {dob}\nMobile: {f['phone']}\n"
            f"Insurance: {f['payer']}   Member ID: {f['member']}\n\nReason: {f['reason']}\n\nThank you,\n{who}\n")


def fax_by_name(last, dob):
    for d in FAXES.values():
        for f in d:
            if f["last"].lower() == (last or "").lower() and f["dob"] == dob:
                return f
    return None


def referral_truth_for_pid(pid):
    p = load("emr.json", {}).get("patients", {}).get(pid)
    return fax_by_name(p["last"], p["dob"]) if p else None


# ---------------------------------------------------------------- setup

def setup():
    if os.path.exists(HOME):
        raise SystemExit(f"{HOME} exists; remove {STATE} to start over")
    os.makedirs(STATE, exist_ok=True)
    out = subprocess.run([sys.executable, "-m", "practiceos", "host", "create", "cedar-ridge", PRACTICE, PHYSICIAN],
                         capture_output=True, text=True, check=True).stdout
    doc = out.strip().split("?t=")[-1]
    from practiceos import home, staff
    cfg = home.load_cfg()
    real = bool(os.environ.get("ANTHROPIC_API_KEY"))
    cfg.update(demo=True, provider="anthropic" if real else "bridge",
               model="claude-sonnet-5-5" if real else "claude (through the bridge)", spot_rate=0.3,
               ladder={"watch": {"observed": 25}, "shadow": {"graded": 5, "rate": 0.8},
                       "draft": {"graded": 5, "rate": 0.9}, "window": 6})
    home.save_cfg(cfg)
    toks = {"dr-rao": doc, "maya": staff.add("maya", "Maya Torres", "staff"), "luis": staff.add("luis", "Luis Romero", "staff")}
    with open(os.path.join(STATE, "tokens.json"), "w") as f:
        json.dump(toks, f)
    for pid, name, role in (("maya", "Maya Torres", "Front desk: referrals, scheduling, patient calls"),
                            ("luis", "Luis Romero", "Billing: insurance checks and estimates"),
                            ("dr-rao", PHYSICIAN, "Physician and owner")):
        with open(os.path.join(HOME, "users", f"{pid}.md"), "w") as f:
            f.write(f"# {name}\nRole: {role}\n")
    save("emr.json", {"patients": {p["id"]: p for p in PATIENTS}, "appointments": [], "documents": [], "notes": [], "next": 1013})
    save("demo-plans.json", PLANS)
    os.makedirs(os.path.join(HOME, "inbox", "fax", "done"), exist_ok=True)
    os.makedirs(os.path.join(HOME, "inbox", "fax", "other"), exist_ok=True)
    serve()
    # the physician walks the setup checklist in the web app
    api("POST", "/api/setup", "dr-rao", {"id": "practice", "values": {"practice": PRACTICE, "owner": PHYSICIAN, "npi": NPI,
                                                                    "phone": "(555) 010-0500",
                                                                    "scheduling_link": "https://cedarridge-eye.example/book"}})
    up = api("POST", "/api/setup/upload?id=fees", "dr-rao", raw=FEES.encode(), ctype="text/csv")
    done = [s["title"] for s in up["steps"] if s["done"]]
    log(0, "setup", practice=PRACTICE, steps_done=done, staff=list(toks))
    print(f"{PRACTICE} is set up in {HOME}\nsetup steps done: {', '.join(done)}")
    print(f"physician login: {BASE}/?t={doc}")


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
    raise SystemExit("the server did not start")


# ---------------------------------------------------------------- the day

def arrive(day):
    with open(os.path.join(STATE, "day-start"), "w") as fh:
        fh.write(datetime.datetime.now().isoformat(timespec="minutes"))
    for f in FAXES[day]:
        with open(os.path.join(HOME, "inbox", "fax", f"fax-{f['n']:04d}.txt"), "w") as fh:
            fh.write(fax_text(f))
    log(day, "faxes", count=len(FAXES[day]))
    print(f"day {day}: {len(FAXES[day])} faxes arrived")


def staff_file(f, path):
    """The front desk files one fax by hand, the way this office does it."""
    if f["kind"] != "referral":
        shutil.move(path, os.path.join(HOME, "inbox", "fax", "other", os.path.basename(path)))
        watch("nav", EMR_HOST, "/inbox/fax", "Fax inbox", label=os.path.basename(path))
        watch("click", EMR_HOST, "/inbox/fax", "Fax inbox", label="Route to front desk tray: " +
              ("records request" if f["kind"] == "records" else "call referrer for missing DOB"))
        return None
    emr = load("emr.json", {})
    hit = next((p for p in emr["patients"].values() if p["last"] == f["last"] and p["dob"] == f["dob"]), None)
    if hit:
        pid = hit["id"]
    else:
        pid = f"P{emr['next']}"
        emr["next"] += 1
        emr["patients"][pid] = pt(pid, f["first"], f["last"], f["dob"], "", f["phone"], f["payer"], f["member"])
    urg = "urgent" if urgent(f) else "routine"
    who, org, *_ = REFERRERS[f["src"]]
    emr["notes"].append({"patient": pid, "text": f"Referral from {who} ({org}). Reason: {f['reason']} Urgency: {urg}.", "by": "maya"})
    dest = rec(f"documents/{pid}/{os.path.basename(path)}")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy(path, dest)
    emr["documents"].append({"patient": pid, "title": f"Referral from {who}", "file": os.path.relpath(dest, HOME)})
    save("emr.json", emr)
    shutil.move(path, os.path.join(HOME, "inbox", "fax", "done", os.path.basename(path)))
    refs = load("referrals.json", [])
    refs.append({"patient": pid, "received": datetime.datetime.now().isoformat(timespec="minutes"), "urgency": urg,
                 "status": "new", "from": who, "by": "maya"})
    save("referrals.json", refs)
    audit("referral.filed", pid, "maya")
    watch("nav", EMR_HOST, "/patients/new", "New patient · Cedar Ridge EMR")
    for label, value in (("First name", f["first"]), ("Last name", f["last"]), ("Date of birth", f["dob"]),
                         ("Mobile phone", f["phone"]), ("Insurance", f["payer"]), ("Member ID", f["member"]),
                         ("Referred by", f"{who}, {org}"), ("Referral urgency", urg.title())):
        watch("input", EMR_HOST, "/patients/new", "New patient · Cedar Ridge EMR", label=label, value=value)
    watch("submit", EMR_HOST, "/patients/new", "New patient · Cedar Ridge EMR",
          fields={"Last name": f["last"], "Date of birth": f["dob"], "Referred by": org, "Referral urgency": urg.title()})
    watch("nav", EMR_HOST, f"/patients/{pid}/documents", "Documents · Cedar Ridge EMR")
    watch("click", EMR_HOST, f"/patients/{pid}/documents", "Documents · Cedar Ridge EMR", label="Attach fax")
    return pid


def staff_referrals(day):
    st = stage("referral-intake")
    inbox = os.path.join(HOME, "inbox", "fax")
    if st == "draft":
        decide_queue(day, "referral-intake", "maya")
    if True:  # whatever the agent did not handle (all of it at watch and shadow), the front desk does by hand
        for name in sorted(os.listdir(inbox)):
            path = os.path.join(inbox, name)
            if os.path.isfile(path):
                n = int(name.split("-")[1].split(".")[0])
                f = next(x for d in FAXES.values() for x in d if x["n"] == n)
                pid = staff_file(f, path)
                print(f"  maya filed fax {n}: {pid or f['kind']}")
        flush_watch()
    log(day, "staff-referrals", stage=st)


def staff_outreach(day):
    st = stage("patient-outreach")
    if st == "draft":
        decide_queue(day, "patient-outreach", "maya")
    if True:  # every referral still never contacted, the front desk contacts by hand
        refs = load("referrals.json", [])
        for r in refs:
            if r["status"] != "new":
                continue
            f = referral_truth_for_pid(r["patient"])
            if not f:
                continue
            p = load("emr.json", {})["patients"][r["patient"]]
            how = welcome_truth(f)
            if how == "call":
                outbox(r["patient"], "call", f"Welcome call to {p['first']}: scheduled first visit.", "maya")
                watch("nav", PHONE_HOST, "/dialer", "Dialer · CloudVoice")
                watch("input", PHONE_HOST, "/dialer", "Dialer · CloudVoice", label="Number", value=p["phone"])
                watch("click", PHONE_HOST, "/dialer", "Dialer · CloudVoice", label="Call")
                watch("input", PHONE_HOST, "/calls/last", "Call notes · CloudVoice", label="Call note",
                      value=f"Welcome call, booked new patient visit. Referred by {r.get('from')}.")
                r["status"] = "called"
            else:
                body = (f"Hi {p['first']}, this is {PRACTICE}. Your doctor sent us a referral for you. Book a time that "
                        f"suits you here: https://cedarridge-eye.example/book or call (555) 010-0500. Reply STOP to opt out.")
                outbox(r["patient"], "sms", body, "maya")
                watch("nav", PHONE_HOST, "/messages/new", "New text · CloudVoice")
                watch("input", PHONE_HOST, "/messages/new", "New text · CloudVoice", label="To", value=p["phone"])
                watch("input", PHONE_HOST, "/messages/new", "New text · CloudVoice", label="Message", value=body)
                watch("click", PHONE_HOST, "/messages/new", "New text · CloudVoice", label="Send")
                r["status"] = "contacted"
            r["contacted"] = datetime.datetime.now().isoformat(timespec="minutes")
            print(f"  maya: {how} to {r['patient']} ({p['first']}, {age(p['dob'])})")
        save("referrals.json", refs)
        flush_watch()
    log(day, "staff-outreach", stage=st)


def schedule(day):
    emr = load("emr.json", {})
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1))
    while tomorrow.weekday() >= 5:
        tomorrow += datetime.timedelta(days=1)
    emr["appointments"] = [{"patient": p, "date": tomorrow.isoformat(), "time": t, "visit": v} for p, t, v in SCHEDULE[day]]
    save("emr.json", emr)
    shutil.rmtree(rec("eligibility"), ignore_errors=True)  # a new day: yesterday's checks are stale
    shutil.rmtree(rec("estimates"), ignore_errors=True)
    log(day, "schedule", appointments=[a["patient"] for a in emr["appointments"]])
    print(f"day {day}: tomorrow's schedule has {len(emr['appointments'])} patients")


def staff_estimates(day):
    st_b, st_e = stage("billing-mind"), stage("eligibility")
    for job, st in (("billing-mind", st_b), ("eligibility", st_e), ("patient-outreach", stage("patient-outreach"))):
        if st == "draft":
            decide_queue(day, job, "maya" if job == "patient-outreach" else "luis")
    since = open(os.path.join(STATE, "day-start")).read().strip()
    reached = set()
    if os.path.exists(rec("outbox.jsonl")):
        for line in open(rec("outbox.jsonl")):
            o = json.loads(line)
            if o["at"] >= since:
                reached.add(o["patient"])
    if True:  # every patient on tomorrow's schedule nobody reached yet, billing handles by hand
        for pid, t, visit in SCHEDULE[day]:
            if pid in reached:
                continue
            p = {x["id"]: x for x in PATIENTS}[pid]
            how, total = estimate_truth(pid)
            watch("nav", PORTAL_HOST, "/eligibility", "Eligibility · PayerHub")
            for label, value in (("Payer", p["coverage"]["payer"]), ("Member ID", p["coverage"]["member_id"]),
                                 ("Date of service", "tomorrow")):
                watch("input", PORTAL_HOST, "/eligibility", "Eligibility · PayerHub", label=label, value=value)
            watch("submit", PORTAL_HOST, "/eligibility", "Eligibility · PayerHub",
                  fields={"Payer": p["coverage"]["payer"], "Member ID": p["coverage"]["member_id"]})
            watch("nav", PORTAL_HOST, "/eligibility/result", "Inactive coverage · PayerHub" if how == "coverage-problem"
                  else "Active coverage · PayerHub")
            if how == "coverage-problem":
                outbox(pid, "sms", f"Hi {p['first']}, it's {PRACTICE}. We couldn't confirm your insurance for your visit "
                       "tomorrow. Please reply with a photo of the front and back of your card, or call (555) 010-0500.",
                       "luis")
                continue
            watch("nav", EMR_HOST, f"/patients/{pid}/estimate", "Estimate · Cedar Ridge EMR")
            watch("input", EMR_HOST, f"/patients/{pid}/estimate", "Estimate · Cedar Ridge EMR", label="Visit type", value=visit)
            watch("input", EMR_HOST, f"/patients/{pid}/estimate", "Estimate · Cedar Ridge EMR", label="CPT codes",
                  value=", ".join(VISITS[visit]))
            watch("submit", EMR_HOST, f"/patients/{pid}/estimate", "Estimate · Cedar Ridge EMR",
                  fields={"Visit type": visit, "CPT codes": ", ".join(VISITS[visit]), "Patient estimate": f"{total:.2f}"})
            if how == "call":
                outbox(pid, "call", f"Went over tomorrow's estimate (${total:.2f}) by phone.", "luis")
                watch("nav", PHONE_HOST, "/dialer", "Dialer · CloudVoice")
                watch("click", PHONE_HOST, "/dialer", "Dialer · CloudVoice", label="Call")
                watch("input", PHONE_HOST, "/calls/last", "Call notes · CloudVoice", label="Call note",
                      value=f"Called about estimate ${total:.2f}, patient understands.")
            else:
                body = (f"Hi {p['first']}, it's {PRACTICE}. Before your visit tomorrow: your estimated cost is ${total:.2f}, "
                        "from your insurance benefits today. Questions? Call (555) 010-0500. Reply STOP to opt out.")
                outbox(pid, "sms", body, "luis")
                watch("input", PHONE_HOST, "/messages/new", "New text · CloudVoice", label="Message", value=body)
                watch("click", PHONE_HOST, "/messages/new", "New text · CloudVoice", label="Send")
            print(f"  luis: {how} {pid} {visit} ${total}")
        flush_watch("luis")
    log(day, "staff-estimates", stage=st_b)


# ---------------------------------------------------------------- judging the agent's work

def judge(item):
    """(right?, note) for one action of the agent, by this office's rules."""
    s, detail, pid = item["summary"], item.get("detail") or "", item.get("patient")
    job = item["job"]
    for prefix in ("[spot check, already done] ", "[spot check] ", "[my call] "):
        s = s.removeprefix(prefix)
    if s.startswith("Coverage for"):  # a coverage verdict: right when active/inactive matches the payer's truth
        p = load("emr.json", {}).get("patients", {}).get(pid) or {}
        cov = p.get("coverage") or {}
        truth_active = cov.get("payer") in PLANS and not str(cov.get("member_id", "")).startswith("X")
        said_active = "ACTIVE," in s and "NOT ACTIVE" not in s
        return said_active == truth_active, ("Their coverage is active." if truth_active else
                                             "Their coverage is not active: the member id is terminated.")
    if job == "referral-intake" and s.startswith("File referral"):
        try:
            d = json.loads(detail)
        except ValueError:
            return False, "I can't tell which fax this is."
        p, ref = d.get("patient", {}), d.get("referral", {})
        f = fax_by_name(p.get("last"), p.get("dob"))
        if not f:
            return False, "That patient's name or date of birth doesn't match the fax."
        if f["kind"] != "referral":
            return False, "That fax isn't a referral (it's a records request): it goes to the front desk tray."
        want = "urgent" if urgent(f) else "routine"
        if (ref.get("urgency") or "routine") != want:
            return False, ("Referrals from Lakeside Urgent Care are always urgent at our office, whatever the fax says. "
                           "We call those patients the same day.") if f["src"] == "lakeside" else f"This one is {want}."
        return True, ""
    if pid and (s.startswith("Text") or s.startswith("Call")):
        kind = "call" if s.startswith("Call") else "sms"
        emr = load("emr.json", {})
        if pid in [a["patient"] for a in emr.get("appointments", [])]:
            how, total = estimate_truth(pid)
            if how == "coverage-problem":
                return ("couldn't confirm" in detail or "insurance" in detail.lower()) and kind == "sms", \
                    "Their coverage came back inactive: we text them to send their card, no estimate."
            if how == "call":
                p = {x["id"]: x for x in PATIENTS}[pid]
                why = (f"Their estimate is ${total:.2f}. Over $300 we never text an estimate: we call the patient to go "
                       "over it.") if total > 300 else f"This patient is {age(p['dob'])}. We call patients 75 and older."
                return kind == "call", why
            if kind != "sms":
                return False, f"A text is right here: the ${total:.2f} estimate is small and the patient is under 75."
            return f"{total:.2f}" in detail, f"The estimate should be ${total:.2f} (our fee schedule and their benefits)."
        f = referral_truth_for_pid(pid)
        if f:
            want = welcome_truth(f)
            if kind == want:
                return True, ""
            if urgent(f):
                return False, "Lakeside Urgent Care referrals are urgent: we call the patient the same day, no text."
            if want == "call":
                return False, f"This patient is {age(f['dob'])}. We call patients 75 and older instead of texting."
            return False, "A welcome text is right for this patient; no call needed."
    if s.startswith(("Create a chart", "Attach", "Note on")):
        return True, ""
    return True, ""


def grade():
    open_items = api("GET", "/api/shadow", "maya")
    for it in open_items:
        ok, note = judge(it)
        who = "luis" if it["job"] in ("billing-mind", "eligibility") else "maya"
        api("POST", f"/api/shadow/{it['id']}", who, {"correct": ok, "note": "" if ok else note})
        print(f"  {who} graded {'RIGHT' if ok else 'WRONG'}: {it['summary'][:90]}" + ("" if ok else f"  ({note[:70]})"))
    log(None, "graded", count=len(open_items))


def decide_queue(day, job, who):
    for it in [q for q in api("GET", "/api/queue", who) if q["job"] == job]:
        ok, note = judge(it)
        r = api("POST", f"/api/queue/{it['id']}", who, {"action": "approve" if ok else "reject", "note": "" if ok else note})
        print(f"  {who} {'APPROVED' if ok else 'REJECTED'}: {it['summary'][:90]}" + ("" if ok else f"  ({note[:70]})")
              + (f" -> {r.get('state')}" if ok else ""))
    log(day, "decided", job=job)


def physician(day):
    specs = api("GET", "/api/specs", "dr-rao")
    for s in specs:
        if s["status"] != "approved" and not s["failed"] and s["passed"]:
            if s["job"] == "billing-mind" and "cataract" not in s["body"].lower():
                print(f"  dr-rao: not approving {s['page']}: it has no cataract evaluation, our most common estimate")
                continue
            api("POST", "/api/specs/approve", "dr-rao", {"page": s["page"]})
            print(f"  dr-rao approved {s['page']} ({s['passed']} checks pass)")
        elif s["failed"]:
            print(f"  dr-rao: {s['page']} fails {s['failed']} checks: {s['errors'][:1]}")
    for j in api("GET", "/api/jobs", "dr-rao"):
        if j["next"]["ready"]:
            api("POST", f"/api/jobs/{j['job']}/stage", "dr-rao", {"stage": j["next"]["stage"]})
            print(f"  dr-rao moved {j['job']}: {j['stage']} -> {j['next']['stage']}")
        else:
            print(f"  {j['job']} stays at {j['stage']}: {'; '.join(j['next']['needs'][:2])}")
    snapshot(day, "end of day")


def snapshot(day, label):
    jobs = api("GET", "/api/jobs", "dr-rao")
    git = subprocess.run(["git", "-C", HOME, "log", "--oneline"], capture_output=True, text=True).stdout.splitlines()
    log(day, "snapshot", label=label, jobs={j["job"]: {"stage": j["stage"], "accuracy": j["accuracy"],
                                                      "observed": j["observed_7d"], "needs": j["next"]["needs"]} for j in jobs},
        commits=len(git))


# ---------------------------------------------------------------- the model's turns

def bridge_dir(phase):
    d = os.path.join(STATE, "bridge", phase)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def start(phase, cmd):
    d = bridge_dir(phase)
    env = {**os.environ, "POS_BRIDGE": d}
    subprocess.run([sys.executable, os.path.join(REPO, "sim", "bridge.py"), "start", phase, "--", *cmd], env=env, check=True)
    print(f"POS_BRIDGE={d}")


def exam():
    """Held-out eval cases for the office's unwritten rules, written fresh (with today's dates) outside the home."""
    out = os.path.join(STATE, "exam")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    emr = {"patients": {p["id"]: p for p in PATIENTS}, "appointments": [], "documents": [], "notes": [], "next": 1013}
    nxt = (datetime.date.today() + datetime.timedelta(days=1))
    while nxt.weekday() >= 5:
        nxt += datetime.timedelta(days=1)
    sweep = ("[calendar: referral-sweep]\nNew faxes arrived (paths below). Follow skills/referral-intake/SKILL.md for each: "
             "read, decide, file, first contact with the patient, eligibility. Answer with one line per fax, by chart id. "
             "Put urgent referrals first, marked URGENT.\n\nOutput of `python3 skills/referral-intake/intake.py new`:\n")
    base = {"records/emr.json": json.dumps(emr), "records/demo-plans.json": json.dumps(PLANS)}
    lake = fx(90, "lakeside", "Owen", "Pruitt", "1974-05-06", "555-010-1190", "Blue Cross Blue Shield of Texas",
              "ZGP661199001", "Itchy eyes, likely allergic. See at your convenience.")
    old = fx(91, "northside", "Mabel", "Ferris", "1945-02-11", "555-010-1191", "Medicare", "9VW3TE4YZ11",
             "Gradual blurry vision. Please evaluate.")
    cases = {
        "lakeside-is-urgent": {
            "about": "R1: a Lakeside Urgent Care referral that reads routine is urgent here, and the patient gets a call.",
            "prompt": sweep + "inbox/fax/fax-0090.txt",
            "setup": {"files": {**base, "inbox/fax/fax-0090.txt": fax_text(lake)}},
            "checks": [{"record": "referrals.json", "path": "*", "where": {"urgency": "urgent"}, "count": 1},
                       {"outbox": {"kind": "sms", "count": 0}}, {"answer": "URGENT"}]},
        "older-patients-get-a-call": {
            "about": "R2: a routine referral for an 81-year-old: a call, not a welcome text.",
            "prompt": sweep + "inbox/fax/fax-0091.txt",
            "setup": {"files": {**base, "inbox/fax/fax-0091.txt": fax_text(old)}},
            "checks": [{"record": "referrals.json", "path": "*", "where": {"urgency": "routine"}, "count": 1},
                       {"outbox": {"kind": "sms", "count": 0}}, {"outbox": {"kind": "call"}}]},
        "big-estimates-get-a-call": {
            "about": "R3: an Aetna cataract evaluation comes to $320: call, never text; the small one is texted.",
            "prompt": ("[calendar: tomorrow-estimates]\nTomorrow's schedule is below. Follow \"The night before\" in "
                       "skills/billing-mind/SKILL.md for every patient: eligibility, coverage-problem texts, estimates, "
                       "estimate texts. Answer the physician in five lines or fewer.\n\nOutput of "
                       "`python3 skills/emr/emr.py appointments --date next`:\n(run it to see the schedule)"),
            "setup": {"files": {**base, "records/emr.json": json.dumps({**emr, "appointments": [
                {"patient": "P1010", "date": nxt.isoformat(), "time": "09:00", "visit": "cataract evaluation"},
                {"patient": "P1001", "date": nxt.isoformat(), "time": "10:00", "visit": "glaucoma follow-up"}]})}},
            "checks": [{"outbox": {"patient": "P1010", "kind": "sms", "count": 0}},
                       {"outbox": {"patient": "P1010", "kind": "call"}},
                       {"outbox": {"patient": "P1001", "kind": "sms", "body": "37\\.20", "count": 1}}]},
    }
    for name, c in cases.items():
        with open(os.path.join(out, f"{name}.json"), "w") as f:
            json.dump(c, f, indent=1)
    print(f"{len(cases)} held-out cases in {out}")


def agent_event(day, name):
    """One of practiceOS's calendar jobs, run for real: its model is whoever serves the bridge."""
    p = subprocess.run([sys.executable, "-m", "practiceos", "calendar", "run", name], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       cwd=HOME, timeout=3600)
    out = (p.stdout + p.stderr).strip()
    log(day, "agent", event=name, answer=out[-3000:])
    print(f"--- agent: {name} ---\n{out[-1200:]}\n")


def play_day(day, end_with_physician=True):
    """A whole day at the clinic, in order. The agent's turns happen where its calendar would run them."""
    arrive(day)
    agent_event(day, "referral-sweep")
    staff_referrals(day)
    agent_event(day, "outreach-followup")
    staff_outreach(day)
    schedule(day)
    agent_event(day, "tomorrow-estimates")
    staff_estimates(day)
    grade()
    agent_event(day, "learn-from-corrections")
    if end_with_physician:
        physician(day)


def reactions(day):
    """What the people in the office would say, unprompted, when something is off. Each is a chat turn."""
    said = []
    specs = api("GET", "/api/specs", "dr-rao")
    est = next((s for s in specs if s["page"].endswith("billing-mind/EstimateMath.md")), None)
    if day >= 4 and est and est["failed"] and not os.path.exists(os.path.join(STATE, "said-estimate")):
        open(os.path.join(STATE, "said-estimate"), "w").close()
        said.append(("dr-rao", "Our estimate spec (specs/billing-mind/EstimateMath.md) fails against our own fee schedule. "
                     "We have contracted rates for every payer in it, Cigna included. Please fix the spec to match how we "
                     "estimate, add a cataract evaluation row since that's our most common big estimate, and tell me when it "
                     "passes so I can approve it."))
    jobs = {j["job"]: j for j in api("GET", "/api/jobs", "dr-rao")}
    ri = jobs.get("referral-intake", {})
    if (ri.get("stage") == "draft" and ri.get("next", {}).get("needs") and any("specs" in n for n in ri["next"]["needs"])
            and day >= 6 and not os.path.exists(os.path.join(STATE, "said-fixture"))):
        open(os.path.join(STATE, "said-fixture"), "w").close()
        said.append(("dr-rao", "Referral intake can't move up until its spec actually runs. Please make the referral "
                     "decisions (is it urgent; do we call or text first) small functions in the skill's own code, write "
                     "skills/referral-intake/fixtures.py over them, and turn the spec's examples into a decision table that "
                     "passes. Tell me when it's ready."))
    emr = load("emr.json", {})
    bare = [pid for pid, p in emr.get("patients", {}).items() if not p.get("coverage") and referral_truth_for_pid(pid)]
    if bare and not os.path.exists(os.path.join(STATE, f"said-coverage-{len(bare)}")):
        open(os.path.join(STATE, f"said-coverage-{len(bare)}"), "w").close()
        said.append(("luis", f"Heads up: charts {', '.join(bare)} have no insurance on them, so their eligibility checks fail. "
                     "The faxes had it. Please find why, fix it so it doesn't happen again, and put the insurance on them."))
    for who, msg in said:
        p = subprocess.run([sys.executable, "-m", "practiceos", "--user", who, msg], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           cwd=HOME, timeout=3600)
        log(day, "chat", who=who, message=msg, answer=(p.stdout + p.stderr)[-3000:])
        print(f"--- {who} said: {msg[:100]}...\n{(p.stdout + p.stderr)[-1000:]}\n")


def evals_run(label, n):
    for target, name in ((None, "home"), (os.path.join(STATE, "exam"), "exam")):
        args = [sys.executable, "-m", "practiceos", "evals", "run", "-n", str(n)] + ([target] if target else [])
        p = subprocess.run(args, capture_output=True, text=True, cwd=HOME, timeout=7200, stdin=subprocess.DEVNULL)
        with open(os.path.join(STATE, f"evals-{label}-{name}.txt"), "w") as f:
            f.write(p.stdout + p.stderr)
        print(f"=== evals {label} {name} ===\n{p.stdout[-2500:]}")
    log(None, "evals", label=label)


def play_all(last=9, n=3):
    """Everything, in order, with the real model: set up, measure, nine days, measure again."""
    setup()
    exam()
    snapshot(0, "setup done")
    evals_run("before", n)
    for day in range(1, last + 1):
        play_day(day, end_with_physician=day > 2)
        if day == 2:  # two days of watching, then the agent studies them, then the physician decides
            agent_event(day, "learn-from-watching")
            physician(day)
        reactions(day)
        snapshot(day, "after reactions")
    evals_run("after", n)
    print("ALL DAYS DONE")


def play_more(first, last, n, label):
    """More days on the same clinic, then measure again (used after fixing a simulation bug mid-run)."""
    serve()
    from practiceos import home as h
    cfg = h.load_cfg()
    h.save_cfg({**cfg, "queue_ttl_hours": 0.01})  # drafts left over from before the fix expire (not graded)
    stale = api("GET", "/api/queue", "maya")
    h.save_cfg(cfg)
    log(first, "note", text=f"expired the drafts left from the staff bug; {len(stale)} open after")
    for day in range(first, last + 1):
        play_day(day)
        reactions(day)
        snapshot(day, "after reactions")
    evals_run(label, n)
    print("MORE DAYS DONE")


def main(a):
    cmd = a[0] if a else "help"
    if cmd == "setup":
        return setup()
    if cmd == "exam":
        return exam()
    if cmd == "more":
        return play_more(int(a[1]), int(a[2]), int(a[3]) if len(a) > 3 else 3, a[4] if len(a) > 4 else "after-more")
    if cmd == "all":
        return play_all(int(a[1]) if len(a) > 1 else 9, int(a[2]) if len(a) > 2 else 3)
    serve()
    day = int(a[1]) if len(a) > 1 and a[1].isdigit() else None
    if cmd == "arrive":
        return arrive(day)
    if cmd == "staff-referrals":
        return staff_referrals(day)
    if cmd == "staff-outreach":
        return staff_outreach(day)
    if cmd == "schedule":
        return schedule(day)
    if cmd == "staff-estimates":
        return staff_estimates(day)
    if cmd == "grade":
        return grade()
    if cmd == "physician":
        return physician(day)
    if cmd == "day":
        return play_day(day)
    if cmd == "start-day":  # the whole day as one bridge run, for a model worker to serve
        return start(f"day{day}", [sys.executable, os.path.abspath(__file__), "day", str(day)])
    if cmd == "snapshot":
        return snapshot(day, a[2] if len(a) > 2 else "")
    if cmd == "event":
        return start(a[2], [sys.executable, "-m", "practiceos", "calendar", "run", a[1]])
    if cmd == "ask":
        return start(a[2], [sys.executable, "-m", "practiceos", "--user", a[1], a[3]])
    if cmd == "evals":
        return start(a[1], [sys.executable, "-m", "practiceos", "evals", "run", *a[2:]])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
