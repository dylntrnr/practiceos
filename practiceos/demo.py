"""`pos demo`: a synthetic practice, to try everything with no BAA, no EMR, no Twilio and no clearinghouse.
Every name, date of birth and member id here is made up."""
import json
import os

from . import home, kit

PATIENTS = {
    "P1001": {"id": "P1001", "first": "Maria", "last": "Delgado", "dob": "1954-03-12", "sex": "female",
              "phone": "555-010-1001", "coverage": {"payer": "Medicare", "payer_id": "DEMO-MCR", "member_id": "1EG4TE5MK73"}},
    "P1002": {"id": "P1002", "first": "James", "last": "Okafor", "dob": "1979-08-30", "sex": "male",
              "phone": "555-010-1002", "coverage": {"payer": "Blue Cross Blue Shield of Texas", "payer_id": "DEMO-BCBSTX",
                                                     "member_id": "ZGP900112233", "group": "184022"}},
    "P1003": {"id": "P1003", "first": "Lena", "last": "Park", "dob": "1990-11-05", "sex": "female",
              "phone": "555-010-1003", "coverage": {"payer": "Aetna", "payer_id": "DEMO-AETNA", "member_id": "XW5520001"}},
}

FAX = """FAX - 3 pages
To: Eye Associates            From: Northside Family Medicine, Dr. Priya Raman
Fax: 555-010-2000             Phone: 555-010-2100   Fax: 555-010-2101
Date: today

REFERRAL FOR CONSULTATION - ROUTINE
Patient: Robert Chen        DOB: 06/14/1962      Sex: M
Phone (mobile): 555-010-1004
Address: 41 Elm St, Denton TX 76201
Insurance: Blue Cross Blue Shield of Texas  Member ID: ZGP771234500  Group: 184022

Reason for referral: Type 2 diabetes x 12 years, last dilated eye exam > 2 years ago.
Please evaluate for diabetic retinopathy. A1c 8.1.

Thank you, Priya Raman MD
"""


def seed():
    cfg = home.load_cfg() or home.init("Demo Eye Associates", "Dr. Demo (synthetic)", "1234567893", pack="clinic")
    cfg["demo"] = True
    home.save_cfg(cfg)
    from . import ladder, specs
    for page in specs.pages():  # synthetic practice: its sample specs count as approved, so `do` jobs stay at `do`
        meta, body, _ = specs.read(page)
        if meta.get("status") != "approved":
            specs.approve_page(page, "demo (synthetic)")
    for job, st in (("referral-intake", "draft"), ("eligibility", "draft"), ("billing-mind", "shadow"),
                    ("patient-outreach", "do")):
        if job in ladder.jobs():
            ladder.set_stage(job, st, "demo")
    day = kit.day("next")
    kit.save("emr.json", {"patients": PATIENTS, "next": 1004, "documents": [], "notes": [], "appointments": [
        {"patient": "P1001", "date": day, "time": "08:30", "visit": "glaucoma follow-up"},
        {"patient": "P1002", "date": day, "time": "09:15", "visit": "diabetic eye exam"},
        {"patient": "P1003", "date": day, "time": "10:00", "visit": "new patient medical eye exam"}]})
    os.makedirs(home.path("inbox", "fax", "done"), exist_ok=True)
    with open(home.path("inbox", "fax", "referral-0001.txt"), "w") as f:
        f.write(FAX)
    return (f"Demo practice ready in {home.HOME}: 3 synthetic patients on {day}'s schedule and 1 referral fax in "
            "inbox/fax/. config.json has \"demo\": true, so nothing leaves the machine.\nTry:\n"
            "  pos \"process the new referral faxes\"\n  pos \"run tomorrow's eligibility and estimates\"\n"
            "  pos specs                      (the acceptance tests; jobs stay gated until you approve them)\n"
            "  pos specs approve specs/billing-mind/EstimateMath.md")


def seed_therapy():
    """A synthetic therapy practice for the doxy.me app: six clients, today's video visits around now, a week of
    past visits already billed."""
    cfg = home.load_cfg() or home.init("Willow Street Counseling", "Dr. Demo (synthetic)", "1234567893", pack="therapy")
    cfg["demo"] = True
    home.save_cfg(cfg)
    from . import visits
    visits.seed_demo()
    return (f"Demo therapy practice ready in {home.HOME}: 6 synthetic clients, today's video visits, a week of past "
            f"visits billed. doxy.me key: {visits.settings()['key']}\nTry: pos visits check")
