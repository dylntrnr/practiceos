#!/usr/bin/env python3
"""The EMR, as one command. FHIR R4 when FHIR_BASE is set (with FHIR_TOKEN), else the local demo store.

  emr.py find --last Rivera [--first Ana] [--dob 1961-04-02]   patients that match
  emr.py get <id>                                               one patient, with coverage
  emr.py create '<json>'                                        a new chart; prints its id
  emr.py attach <id> <file> --title "Referral from Dr. X"       a document on the chart
  emr.py note <id> "<text>"                                     a note on the chart
  emr.py appointments [--date tomorrow|YYYY-MM-DD]              the schedule of a day
  emr.py book '<json>'                                          an appointment: {"patient","date","time","visit",
                                                                "clinician","location"}

A patient is {"id","first","last","dob","sex","phone","email","address",
              "coverage": {"payer","payer_id","member_id","group"}, "referring"}.
"""
import argparse
import base64
import json
import mimetypes
import os
import sys

from practiceos import kit

APPT_KEYS = {"patient", "date", "time", "visit", "clinician", "location"}
PATIENT_KEYS = {"first", "last", "dob", "sex", "phone", "email", "address", "coverage", "referring"}
COVERAGE_KEYS = {"payer", "payer_id", "member_id", "group", "network"}


# ---------- the demo store: records/emr.json ----------

def db():
    return kit.load("emr.json", {"patients": {}, "appointments": [], "documents": [], "notes": [], "next": 1001})


def local(cmd, a):
    d = db()
    if cmd == "find":
        hits = [p for p in d["patients"].values()
                if p["last"].lower() == a.last.lower()
                and (not a.first or p["first"].lower().startswith(a.first.lower()))
                and (not a.dob or p["dob"] == a.dob)]
        return hits
    if cmd == "get":
        return d["patients"].get(a.id) or sys.exit(f"no patient {a.id}")
    if cmd == "create":
        p = json.loads(a.json)
        p["id"] = f"P{d['next']}"
        d["next"] += 1
        d["patients"][p["id"]] = p
        kit.save("emr.json", d)
        return {"id": p["id"]}
    if cmd == "attach":
        dest = kit.records("documents", a.id, os.path.basename(a.file))
        with open(a.file, "rb") as src, open(dest, "wb") as out:
            out.write(src.read())
        d["documents"].append({"patient": a.id, "title": a.title, "file": os.path.relpath(dest, kit.HOME)})
        kit.save("emr.json", d)
        return {"attached": os.path.relpath(dest, kit.HOME)}
    if cmd == "note":
        d["notes"].append({"patient": a.id, "text": a.text})
        kit.save("emr.json", d)
        return {"noted": a.id}
    if cmd == "coverage":
        if a.id not in d["patients"]:
            sys.exit(f"no patient {a.id}")
        d["patients"][a.id]["coverage"] = a.coverage
        kit.save("emr.json", d)
        return {"coverage": a.id}
    if cmd == "book":
        if a.appt["patient"] not in d["patients"] and not str(a.appt["patient"]).startswith("P-pending-"):
            sys.exit(f"no patient {a.appt['patient']}")
        d["appointments"].append(dict(a.appt))
        kit.save("emr.json", d)
        return {"booked": a.appt["patient"], "date": a.appt["date"], "time": a.appt["time"]}
    if cmd == "appointments":
        day = kit.day(a.date)
        rows = [dict(x, patient_name=f"{d['patients'][x['patient']]['first']} {d['patients'][x['patient']]['last']}")
                for x in d["appointments"] if x["date"] == day]
        return sorted(rows, key=lambda x: x["time"])


# ---------- FHIR R4 ----------

def fhir(method, path, body=None):
    (base,) = kit.need("FHIR_BASE")
    token = os.environ.get("FHIR_TOKEN")  # a vendor's server needs one; an open test server doesn't
    headers = {"accept": "application/fhir+json", "content-type": "application/fhir+json"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    return kit.http(method, base.rstrip("/") + "/" + path, body, headers)


def from_fhir(r, coverage=None):
    name = (r.get("name") or [{}])[0]
    tel = {t.get("system"): t.get("value") for t in r.get("telecom", [])}
    p = {"id": r["id"], "first": " ".join(name.get("given", [])), "last": name.get("family", ""),
         "dob": r.get("birthDate"), "sex": r.get("gender"), "phone": tel.get("phone"), "email": tel.get("email")}
    if coverage:
        c = coverage.get("resource", coverage)
        payor = (c.get("payor") or [{}])[0]
        p["coverage"] = {"payer": payor.get("display"), "payer_id": (payor.get("identifier") or {}).get("value"),
                         "member_id": c.get("subscriberId"),
                         "group": next((x.get("value") for x in c.get("class", []) if x.get("type", {}).get(
                             "coding", [{}])[0].get("code") == "group"), None)}
    return p


def to_fhir(p):
    return {"resourceType": "Patient", "name": [{"family": p["last"], "given": p["first"].split()}],
            "birthDate": p.get("dob"), "gender": p.get("sex"),
            "telecom": [t for t in ({"system": "phone", "value": p.get("phone")},
                                    {"system": "email", "value": p.get("email")}) if t["value"]]}


def remote(cmd, a):
    if cmd == "find":
        q = f"Patient?family={a.last}" + (f"&given={a.first}" if a.first else "") + (f"&birthdate={a.dob}" if a.dob else "")
        return [from_fhir(e["resource"]) for e in fhir("GET", q).get("entry", [])]
    if cmd == "get":
        cov = fhir("GET", f"Coverage?beneficiary=Patient/{a.id}&status=active").get("entry", [])
        return from_fhir(fhir("GET", f"Patient/{a.id}"), cov[0] if cov else None)
    if cmd == "create":
        p = json.loads(a.json)
        pid = fhir("POST", "Patient", to_fhir(p))["id"]
        if p.get("coverage"):
            a.id, a.coverage = pid, p["coverage"]
            remote("coverage", a)
        return {"id": pid}
    if cmd == "attach":
        with open(a.file, "rb") as f:
            data = base64.b64encode(f.read()).decode()
        doc = {"resourceType": "DocumentReference", "status": "current", "subject": {"reference": f"Patient/{a.id}"},
               "description": a.title, "content": [{"attachment": {
                   "contentType": mimetypes.guess_type(a.file)[0] or "application/pdf", "data": data, "title": a.title}}]}
        return {"attached": fhir("POST", "DocumentReference", doc)["id"]}
    if cmd == "note":
        doc = {"resourceType": "DocumentReference", "status": "current", "subject": {"reference": f"Patient/{a.id}"},
               "description": "practiceOS note", "content": [{"attachment": {
                   "contentType": "text/plain", "data": base64.b64encode(a.text.encode()).decode()}}]}
        return {"noted": fhir("POST", "DocumentReference", doc)["id"]}
    if cmd == "coverage":
        c = a.coverage
        res = {"resourceType": "Coverage", "status": "active", "beneficiary": {"reference": f"Patient/{a.id}"},
               "subscriberId": c.get("member_id"),
               "payor": [{"display": c.get("payer"), **({"identifier": {"value": c["payer_id"]}} if c.get("payer_id") else {})}],
               **({"class": [{"type": {"coding": [{"code": "group"}]}, "value": c["group"]}]} if c.get("group") else {})}
        return {"coverage": fhir("POST", "Coverage", res)["id"]}
    if cmd == "appointments":
        day = kit.day(a.date)
        b = fhir("GET", f"Appointment?date={day}&_include=Appointment:patient&_count=200")
        pts = {e["resource"]["id"]: from_fhir(e["resource"]) for e in b.get("entry", [])
               if e["resource"]["resourceType"] == "Patient"}
        rows = []
        for e in b.get("entry", []):
            r = e["resource"]
            if r["resourceType"] != "Appointment":
                continue
            ref = next((x["actor"]["reference"].split("/")[-1] for x in r.get("participant", [])
                        if x.get("actor", {}).get("reference", "").startswith("Patient/")), None)
            pt = pts.get(ref, {})
            rows.append({"patient": ref, "patient_name": f"{pt.get('first', '')} {pt.get('last', '')}".strip(),
                         "date": day, "time": (r.get("start") or "")[11:16],
                         "visit": (r.get("appointmentType") or {}).get("text") or r.get("description", "")})
        return rows


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find"); f.add_argument("--last", required=True); f.add_argument("--first"); f.add_argument("--dob")
    sub.add_parser("get").add_argument("id")
    sub.add_parser("create").add_argument("json")
    t = sub.add_parser("attach"); t.add_argument("id"); t.add_argument("file"); t.add_argument("--title", default="Document")
    n = sub.add_parser("note"); n.add_argument("id"); n.add_argument("text")
    cv = sub.add_parser("coverage"); cv.add_argument("id"); cv.add_argument("json")
    sub.add_parser("book").add_argument("json")
    sub.add_parser("appointments").add_argument("--date", default="tomorrow")
    a = ap.parse_args()
    if a.cmd == "create":
        p = kit.check(json.loads(a.json), ("first", "last", "dob"), PATIENT_KEYS, "patient")
        if "coverage" in p:
            kit.check(p["coverage"], (), COVERAGE_KEYS, "coverage")
    if a.cmd == "coverage":
        a.coverage = kit.check(json.loads(a.json), ("payer", "member_id"), COVERAGE_KEYS, "coverage")
    if a.cmd == "book":
        a.appt = kit.check(json.loads(a.json), ("patient", "date", "time", "visit"), APPT_KEYS, "appointment")
        if not kit.act_auto("emr.py book", "scheduling", f"Book {a.appt['visit']} for {a.appt['patient']} on "
                            f"{a.appt['date']} {a.appt['time']}" + (f" with {a.appt['clinician']}" if a.appt.get("clinician") else ""),
                            a.appt, a.appt["patient"]):
            return
    if a.cmd in ("create", "attach", "note", "coverage"):
        what = {"create": "Create a chart", "attach": f"Attach {getattr(a, 'file', '')} to {getattr(a, 'id', '')}",
                "coverage": f"Set insurance on {getattr(a, 'id', '')}: {getattr(a, 'json', '')[:80]}",
                "note": f"Note on {getattr(a, 'id', '')}: {getattr(a, 'text', '')[:80]}"}[a.cmd]
        if not kit.act_auto(f"emr.py {a.cmd}", "referral-intake", what, vars(a), getattr(a, "id", None)):
            if a.cmd == "create":  # not created yet: an id the job's next steps (booking, forms) can be predicted with
                import uuid
                kit.out({"id": f"P-pending-{uuid.uuid4().hex[:6]}", "note": "not created yet: use this id for this job's next steps"})
            return
    use_fhir = os.environ.get("FHIR_BASE") and not kit.demo()
    result = (remote if use_fhir else local)(a.cmd, a)
    who = getattr(a, "id", None) or (result.get("id") if isinstance(result, dict) else None)
    kit.audit(f"emr.{a.cmd}", who, count=len(result) if isinstance(result, list) else None)
    kit.out(result)


if __name__ == "__main__":
    main()
