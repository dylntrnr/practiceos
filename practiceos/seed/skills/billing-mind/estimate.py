#!/usr/bin/env python3
"""A patient's out-of-pocket estimate, from their eligibility and the practice's own fee schedule.

  estimate.py <patient> [--date tomorrow] [--visit "glaucoma follow-up"] [--cpt 92012,92083]

With no --visit or --cpt, the visit type of the patient's appointment that day. Reads fee-schedule.csv and
visit-types.csv beside this file, and records/eligibility/<patient>-<date>.json (it runs the check if missing).
Saves to records/estimates/ and prints the lines, the totals, and a sentence fit for the patient.

The math, per line: noncovered codes are self-pay. Covered lines use the payer's allowed amount. The first
line with copay_applies costs the copay. The others go to the deductible that remains, then coinsurance. The
total is capped at the out-of-pocket maximum that remains. With no active coverage, every line is self-pay.
"""
import argparse
import csv
import json
import os
import subprocess
import sys

from practiceos import kit

HERE = os.path.dirname(os.path.abspath(__file__))
ELIG = os.path.join(kit.HOME, "skills", "eligibility", "eligibility.py")
EMR = os.path.join(kit.HOME, "skills", "emr", "emr.py")


def run(script, *args):
    p = subprocess.run([sys.executable, script, *args], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"{os.path.basename(script)}: {p.stderr.strip() or p.stdout.strip()}")
    return json.loads(p.stdout)


def table(name):
    with open(os.path.join(HERE, name), newline="") as f:
        return list(csv.DictReader(f))


def money(x):
    return round(float(x) + 1e-9, 2)


def compute(cpts, elig, fees):
    """Pure: the lines and totals. elig is the normalized eligibility; fees maps cpt -> its row."""
    payer, active = elig.get("payer"), elig.get("active")
    ded_left = (elig.get("deductible") or {}).get("remaining") or 0
    oop_left = (elig.get("oop") or {}).get("remaining")
    copay, coins = elig.get("copay") or 0, elig.get("coinsurance")
    coins = 0.2 if coins is None else coins
    lines, copay_used, unknown = [], False, []
    for cpt in cpts:
        row = fees.get(cpt)
        if not row:
            unknown.append(cpt)
            continue
        line = {"cpt": cpt, "description": row["description"], "charge": money(row["charge"])}
        if not active or row["noncovered"] == "y":
            line.update(kind="self-pay", patient=money(row["self_pay"] or row["charge"]))
            lines.append(line)
            continue
        allowed = row.get(payer) or row["charge"]
        if not row.get(payer):
            unknown.append(f"{cpt}: no allowed amount for {payer}, used the full charge")
        allowed = money(allowed)
        line["allowed"] = allowed
        if row["copay_applies"] == "y" and copay and not copay_used:
            copay_used = True
            line.update(kind="copay", patient=money(min(copay, allowed)))
        else:
            to_ded = min(ded_left, allowed)
            ded_left -= to_ded
            line.update(kind="deductible+coinsurance", deductible=money(to_ded),
                        patient=money(to_ded + (allowed - to_ded) * coins))
        lines.append(line)
    covered = sum(x["patient"] for x in lines if x["kind"] != "self-pay")
    if oop_left is not None and covered > oop_left:
        covered = oop_left
        unknown.append("capped at the out-of-pocket maximum that remains")
    selfpay = sum(x["patient"] for x in lines if x["kind"] == "self-pay")
    return {"lines": lines, "insurance_part": money(covered), "self_pay_part": money(selfpay),
            "total": money(covered + selfpay), "caveats": unknown}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("patient")
    ap.add_argument("--date", default="tomorrow")
    ap.add_argument("--visit")
    ap.add_argument("--cpt")
    a = ap.parse_args()
    day = kit.day(a.date)
    visits = {v["visit"].lower(): v for v in table("visit-types.csv")}
    visit = a.visit
    if not visit and not a.cpt:
        appts = [x for x in run(EMR, "appointments", "--date", day) if x["patient"] == a.patient]
        if not appts:
            raise SystemExit(f"{a.patient} has no appointment on {day}: give --visit or --cpt")
        visit = appts[0]["visit"]
    if a.cpt:
        cpts = [c.strip() for c in a.cpt.split(",")]
    else:
        v = visits.get(visit.lower())
        if not v:
            raise SystemExit(f"visit type {visit!r} is not in visit-types.csv: add it, or give --cpt. "
                             f"Known: {', '.join(visits)}")
        cpts = v["cpts"].split(";")
    path = kit.records("eligibility", f"{a.patient}-{day}.json")
    elig = json.load(open(path)) if os.path.exists(path) else run(ELIG, "check", a.patient, "--date", day)
    est = compute(cpts, elig, {r["cpt"]: r for r in table("fee-schedule.csv")})
    est.update(patient=a.patient, date=day, visit=visit, payer=elig.get("payer"), active=elig.get("active"))
    if not elig.get("active"):
        est["caveats"].append("coverage not active: priced at self-pay. Confirm insurance with the patient.")
    parts = [f"about ${est['total']:.2f}"]
    if est["self_pay_part"] and est["insurance_part"]:
        parts.append(f"(${est['insurance_part']:.2f} after insurance, plus ${est['self_pay_part']:.2f} for services "
                     "your plan does not cover)")
    est["patient_text"] = ("Your estimated cost for your visit is " + " ".join(parts) +
                           ". This is an estimate from your plan's benefits today; your final bill may differ.")
    kit.save(f"estimates/{a.patient}-{day}.json", est)
    kit.audit("estimate", a.patient, date=day, total=est["total"])
    kit.out(est)


if __name__ == "__main__":
    main()
