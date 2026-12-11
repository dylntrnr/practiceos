#!/usr/bin/env python3
"""Signed sessions and their billing: the code a session earns, a claim for in-network clients, a superbill for
out-of-network ones. Local store: records/sessions.json (in demo mode, and until a real EHR is connected).

  sessions.py signed                              sessions signed by a clinician and not billed yet
  sessions.py code --kind K --minutes N [--telehealth]   the CPT code (and modifier) a session earns
  sessions.py claim <session> '<json>'            submit a claim: {"cpt","modifier","pos"}
  sessions.py superbill <session> '<json>'        email a superbill: {"cpt","modifier","to"}

Codes (CPT, psychotherapy by time actually spent): intake 90791; individual 16-37 min 90832, 38-52 min 90834,
53 min or more 90837; family without the client 90846, with the client 90847 (26 min or more); under 16 minutes
of individual psychotherapy is not billable as psychotherapy. Telehealth: modifier 95 and place of service 10
(client at home) or 02 (elsewhere), by payer policy. This file never reads session notes: only the length,
the kind, and where it took place.
"""
import json
import sys

from practiceos import kit

KINDS = ("intake", "individual", "family-with-client", "family-without-client")


def code(kind, minutes, telehealth=False):
    """Pure: (cpt or None, modifier, why)."""
    m = int(minutes)
    if kind not in KINDS:
        raise SystemExit(f"kind is one of {', '.join(KINDS)}")
    if kind == "intake":
        cpt = "90791"
    elif kind == "individual":
        cpt = None if m < 16 else "90832" if m <= 37 else "90834" if m <= 52 else "90837"
    else:
        cpt = None if m < 26 else ("90847" if kind == "family-with-client" else "90846")
    return cpt, ("95" if telehealth and cpt else ""), ("too short to bill as psychotherapy" if not cpt else "")


def db():
    return kit.load("sessions.json", {"sessions": {}, "claims": [], "superbills": []})


def main(a):
    if not a:
        sys.exit(__doc__)
    d = db()
    if a[0] == "signed":
        rows = [{"id": k, **{x: v for x, v in s.items() if x != "note"}} for k, s in d["sessions"].items()
                if s.get("signed") and not s.get("billed")]
        return kit.out(rows)
    if a[0] == "code":
        kind = a[a.index("--kind") + 1]
        minutes = a[a.index("--minutes") + 1]
        cpt, mod, why = code(kind, minutes, "--telehealth" in a)
        return kit.out({"cpt": cpt, "modifier": mod, "note": why})
    if a[0] in ("claim", "superbill") and len(a) == 3:
        sid = a[1]
        if sid not in d["sessions"]:
            sys.exit(f"no session {sid}")
        s = d["sessions"][sid]
        body = kit.check(json.loads(a[2]), ("cpt",), {"cpt", "modifier", "pos", "to"}, a[0])
        what = (f"{'Claim' if a[0] == 'claim' else 'Superbill'} for {sid} ({s['client']}, {s['kind']}, {s['minutes']} min): "
                f"{body['cpt']}{'-' + body['modifier'] if body.get('modifier') else ''}")
        if not kit.act_auto(f"sessions.py {a[0]}", "session-billing", what, {"session": sid, **body}, s["client"]):
            return
        d["claims" if a[0] == "claim" else "superbills"].append({"session": sid, "client": s["client"], **body})
        s["billed"] = a[0]
        kit.save("sessions.json", d)
        kit.audit(f"sessions.{a[0]}", s["client"], session=sid, cpt=body["cpt"])
        return kit.out({a[0]: sid, "cpt": body["cpt"]})
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
