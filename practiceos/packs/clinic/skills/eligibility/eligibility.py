#!/usr/bin/env python3
"""Insurance eligibility, as a 270/271 through a clearinghouse (Stedi's JSON API), normalized to one shape.

  eligibility.py check <patient> [--date tomorrow] [--stc 30]   one patient; saved to records/eligibility/
  eligibility.py day [--date tomorrow]                          everyone on that day's schedule, one line each

Gives {"patient","date","payer","active","plan","copay","coinsurance","deductible": {"total","remaining"},
       "oop": {"total","remaining"},"notes": [...],"source"}. Amounts in dollars; coinsurance as 0.2 for 20%.
Needs STEDI_API_KEY and the practice NPI in config.json; demo mode answers from synthetic plans.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

from practiceos import kit

EMR = os.path.join(kit.HOME, "skills", "emr", "emr.py")
STEDI = "https://healthcare.us.stedi.com/2024-04-01/change/medicalnetwork/eligibility/v3"

# Synthetic plans for demo mode, by payer name.
DEMO = {
    "Medicare": dict(plan="Medicare Part B", copay=0, coinsurance=0.20, deductible=(257, 0), oop=(None, None)),
    "Blue Cross Blue Shield of Texas": dict(plan="BCBSTX Blue Choice PPO", copay=60, coinsurance=0.20,
                                            deductible=(2500, 1840), oop=(6500, 5210)),
    "Aetna": dict(plan="Aetna Open Access HDHP", copay=0, coinsurance=0.30, deductible=(4000, 4000), oop=(7000, 7000)),
}


def emr(*args):
    p = subprocess.run([sys.executable, EMR, *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"emr.py: {p.stderr.strip() or p.stdout.strip()}")
    return json.loads(p.stdout)


def demo(pt, day):
    cov = pt.get("coverage") or {}
    plans = {**DEMO, **{k: dict(v, deductible=tuple(v["deductible"]), oop=tuple(v["oop"]))
                        for k, v in kit.load("demo-plans.json", {}).items()}}
    plan = plans.get(cov.get("payer"))
    if not plan or str(cov.get("member_id", "")).startswith("X"):
        return {"active": False, "plan": None, "notes": ["payer returned: subscriber not found / coverage terminated"]}
    return {"active": True, "plan": plan["plan"], "copay": plan["copay"], "coinsurance": plan["coinsurance"],
            "deductible": {"total": plan["deductible"][0], "remaining": plan["deductible"][1]},
            "oop": {"total": plan["oop"][0], "remaining": plan["oop"][1]}, "notes": []}


def stedi(pt, day, stc):
    (key,) = kit.need("STEDI_API_KEY")
    cfg, cov = kit.cfg(), pt.get("coverage") or {}
    if not cov.get("payer_id") or not cov.get("member_id"):
        return {"active": None, "notes": ["no payer id or member id on the chart: ask the patient for their card"]}
    body = {"controlNumber": datetime.datetime.now().strftime("%H%M%S%f")[:9],
            "tradingPartnerServiceId": cov["payer_id"],
            "provider": {"organizationName": cfg.get("practice"), "npi": cfg.get("npi")},
            "subscriber": {"memberId": cov["member_id"], "firstName": pt["first"], "lastName": pt["last"],
                           "dateOfBirth": pt["dob"].replace("-", "")},
            "encounter": {"serviceTypeCodes": [stc], "dateOfService": day.replace("-", "")}}
    r = kit.http("POST", STEDI, body, {"authorization": key})
    return parse_271(r, stc)


def parse_271(r, stc="30"):
    """The parts of a 271 an estimate needs: in network, individual, for the service type asked."""
    info = r.get("benefitsInformation", [])
    out = {"active": any(b.get("code") == "1" for b in info), "plan": (r.get("planInformation") or {}).get("planName")
           or next((b.get("planCoverage") for b in info if b.get("planCoverage")), None),
           "copay": None, "coinsurance": None, "deductible": {"total": None, "remaining": None},
           "oop": {"total": None, "remaining": None}, "notes": []}

    def fits(b):
        return (b.get("inPlanNetworkIndicatorCode", "Y") in ("Y", "W") and b.get("coverageLevelCode", "IND") == "IND"
                and (not b.get("serviceTypeCodes") or stc in b["serviceTypeCodes"] or "30" in b["serviceTypeCodes"]))

    for b in filter(fits, info):
        amt = float(b["benefitAmount"]) if b.get("benefitAmount") not in (None, "") else None
        tq = b.get("timeQualifierCode")
        if b.get("code") == "B" and amt is not None and out["copay"] is None:
            out["copay"] = amt
        elif b.get("code") == "A" and b.get("benefitPercent") not in (None, "") and out["coinsurance"] is None:
            out["coinsurance"] = float(b["benefitPercent"])
        elif b.get("code") in ("C", "G") and amt is not None:
            slot = out["deductible" if b["code"] == "C" else "oop"]
            slot["remaining" if tq == "29" else "total"] = slot["remaining" if tq == "29" else "total"] or amt
        if b.get("code") in ("6", "7", "8"):
            out["notes"].append(f"{b.get('name', 'inactive')}")
        for m in b.get("additionalInformation", []):
            if m.get("description") and len(out["notes"]) < 6:
                out["notes"].append(m["description"][:160])
    if r.get("errors"):
        out["notes"] += [f"{e.get('code')}: {e.get('description')}" for e in r["errors"]]
    return out


def check(pid, day, stc):
    pt = emr("get", pid)
    res = demo(pt, day) if kit.demo() else stedi(pt, day, stc)
    res = {"patient": pid, "date": day, "payer": (pt.get("coverage") or {}).get("payer"), **res,
           "source": "demo" if kit.demo() else "stedi", "checked": datetime.datetime.now().isoformat(timespec="minutes")}
    kit.save(f"eligibility/{pid}-{day}.json", res)
    kit.audit("eligibility.check", pid, date=day, active=res["active"])
    if os.environ.get("POS_GRADE_VERDICTS", "1") == "1":
        ded = res.get("deductible") or {}
        kit.verdict("eligibility", f"Coverage for {pt.get('first', '')} ({pid}) on {day}: "
                    + ("ACTIVE, " + f"copay {res.get('copay')}, coinsurance {res.get('coinsurance')}, deductible left "
                       f"{ded.get('remaining')}" if res["active"] else "NOT ACTIVE" if res["active"] is False else "UNKNOWN")
                    + (f" ({'; '.join(res['notes'][:2])})" if res.get("notes") else ""), res, pid)
    return res


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("patient"); c.add_argument("--date", default="tomorrow")
    c.add_argument("--stc", default="30", help="X12 service type code: 30 plan, 98 office visit, AL vision")
    d = sub.add_parser("day"); d.add_argument("--date", default="tomorrow"); d.add_argument("--stc", default="30")
    a = ap.parse_args()
    day = kit.day(a.date)
    if a.cmd == "check":
        return kit.out(check(a.patient, day, a.stc))
    for appt in emr("appointments", "--date", day):
        r = check(appt["patient"], day, a.stc)
        ded = r.get("deductible") or {}
        print(json.dumps({"patient": appt["patient"], "time": appt.get("time"), "visit": appt.get("visit"),
                          "payer": r["payer"], "active": r["active"], "copay": r.get("copay"),
                          "coins": r.get("coinsurance"), "ded_left": ded.get("remaining"), "notes": r["notes"][:2]}))


if __name__ == "__main__":
    main()
