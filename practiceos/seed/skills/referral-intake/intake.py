#!/usr/bin/env python3
"""Referral faxes, from the inbox to a chart.

  intake.py new                       the faxes waiting in inbox/fax/, one path per line (nothing if none)
  intake.py text <fax>                the text of a fax, when it has a text layer (else: read the file itself)
  intake.py file <fax> '<json>'       find or make the chart, attach the fax, note the referral, queue outreach
  intake.py open                      referrals not yet scheduled, oldest first
  intake.py mark <patient> <status>   new | contacted | called | scheduled | declined | unreachable

The json for `file`: {"patient": {"first","last","dob","sex","phone","email","address",
                                  "coverage": {"payer","payer_id","member_id","group"}},
                      "referral": {"from","practice","phone","fax","reason","urgency": "routine"|"urgent"}}
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

from practiceos import kit

INBOX = os.path.join(kit.HOME, "inbox", "fax")
DONE = os.path.join(INBOX, "done")
KINDS = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt")
EMR = os.path.join(kit.HOME, "skills", "emr", "emr.py")


def emr(*args):
    p = subprocess.run([sys.executable, EMR, *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"emr.py {args[0]} failed: {p.stderr.strip() or p.stdout.strip()}")
    return json.loads(p.stdout)


def new():
    os.makedirs(DONE, exist_ok=True)
    for f in sorted(os.listdir(INBOX)):
        if f.lower().endswith(KINDS):
            print(os.path.relpath(os.path.join(INBOX, f), kit.HOME))


def text(fax):
    kit.audit("fax.read", None, fax=os.path.basename(fax))
    if fax.endswith(".txt"):
        return print(open(fax).read())
    if fax.lower().endswith(".pdf") and shutil.which("pdftotext"):
        out = subprocess.run(["pdftotext", "-layout", fax, "-"], capture_output=True, text=True).stdout
        if len(out.strip()) > 40:
            return print(out)
    print(f"no text layer: it is a scan. Read {fax} with the read tool to see it."
          + (" (a TIFF: convert it first with `convert in.tif out.pdf`)" if fax.lower().endswith((".tif", ".tiff")) else ""))


def file(fax, data):
    d = json.loads(data)
    if "coverage" in d and "coverage" not in d.get("patient", {}):  # a common slip: coverage beside the patient
        d.setdefault("patient", {})["coverage"] = d.pop("coverage")
    extra = set(d) - {"patient", "referral"}
    if extra:
        raise SystemExit(f"unknown keys {sorted(extra)}: the json is {{\"patient\": {{..., \"coverage\": {{...}}}}, "
                         "\"referral\": {...}}. Nothing was filed.")
    pt, ref = d["patient"], d.get("referral", {})
    for k in ("first", "last", "dob"):
        if not pt.get(k):
            raise SystemExit(f"patient.{k} is missing: a chart needs first, last and dob. If the fax lacks it, "
                             "write a problem and leave the fax in the inbox.")
    hits = emr("find", "--last", pt["last"], "--first", pt["first"], "--dob", pt["dob"])
    if len(hits) > 1:
        raise SystemExit(f"{len(hits)} charts match: {[h['id'] for h in hits]}. A person must pick; leave the fax.")
    who = f"{pt['first']} {pt['last'][:1]}. (DOB {pt['dob']})"
    what = (f"File referral for {who} from {ref.get('from') or 'unknown'}: "
            f"{'existing chart ' + hits[0]['id'] if hits else 'NEW chart'}, urgency {ref.get('urgency', 'routine')}")
    if not kit.act("referral-intake", what, {"fax": os.path.basename(fax), **d}, hits[0]["id"] if hits else None):
        return
    pid, made = (hits[0]["id"], False) if hits else (emr("create", json.dumps(pt))["id"], True)
    title = f"Referral from {ref.get('from') or 'unknown'}" + (f" ({ref['practice']})" if ref.get("practice") else "")
    emr("attach", pid, fax, "--title", title)
    note = "Referral received {}. From: {} {} ph {} fax {}. Reason: {}. Urgency: {}.".format(
        datetime.date.today(), ref.get("from", "?"), ref.get("practice", ""), ref.get("phone", "?"),
        ref.get("fax", "?"), ref.get("reason", "?"), ref.get("urgency", "routine"))
    emr("note", pid, note)
    os.makedirs(DONE, exist_ok=True)
    shutil.move(fax, os.path.join(DONE, os.path.basename(fax)))
    refs = kit.load("referrals.json", [])
    refs.append({"patient": pid, "received": datetime.datetime.now().isoformat(timespec="minutes"),
                 "urgency": ref.get("urgency", "routine"), "status": "new", "from": ref.get("from")})
    kit.save("referrals.json", refs)
    kit.audit("referral.filed", pid, new_chart=made, fax=os.path.basename(fax))
    kit.out({"patient": pid, "new_chart": made, "urgency": ref.get("urgency", "routine"),
             "next": "welcome text: patient-outreach/message.py send " + pid + " welcome"})


def open_refs():
    rows = [r for r in kit.load("referrals.json", []) if r["status"] not in ("scheduled", "declined")]
    kit.out(rows)


def mark(pid, status):
    refs = kit.load("referrals.json", [])
    for r in refs:
        if r["patient"] == pid:
            r["status"], r["updated"] = status, datetime.datetime.now().isoformat(timespec="minutes")
    kit.save("referrals.json", refs)
    kit.audit("referral.mark", pid, status=status)
    print(f"{pid}: {status}")


if __name__ == "__main__":
    a = sys.argv[1:]
    cmds = {"new": lambda: new(), "text": lambda: text(a[1]), "file": lambda: file(a[1], a[2]),
            "open": lambda: open_refs(), "mark": lambda: mark(a[1], a[2])}
    if not a or a[0] not in cmds:
        sys.exit(__doc__)
    cmds[a[0]]()
