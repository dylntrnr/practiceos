"""After the visit: every telehealth visit that ends becomes a card with what to bill, and no-shows become a card
with the follow-up. The first doxy.me job.

Where the facts come from:
- doxy.me's `backend` capability POSTs the call's lifecycle (provider-joined, provider-left, session-ended) from
  the provider's browser to /v1/doxy/<key>. The visit's length is the time the provider was in the call.
- The schedule (who was booked when, what kind of session, their payer and network) is practiceOS's own, from the
  EHR when one is connected, records/visits.json until then.

The ladder, kept small: a card is a suggestion; the clinician sends it, edits it, or skips it. Each edit becomes a
rule ("Aetna: claim, not superbill") and every decision is kept as a structured, de-identified test case
(records/decisions/after-visit.jsonl: kind, minutes, telehealth, network, payer type; never a name or a note).
`check()` replays them all against today's rules: those are this practice's evals. After `offer_at` cards sent
without an edit in a row, autopilot is offered; on autopilot cards are sent at once, one in `spot_every` still
waits for a look, and any edit turns autopilot off again.
"""
import datetime
import importlib.util
import json
import os
import secrets as _secrets

from . import home, kit

STORE = "visits.json"
DECISIONS = os.path.join("decisions", "after-visit.jsonl")
FIELDS = ("cpt", "modifier", "pos", "doc")
GRACE_MIN = 10  # minutes after the start time with nobody in the call: a no-show
PAYER_TYPES = {"medicare": "medicare", "medicaid": "medicaid"}


def now():
    return datetime.datetime.now().astimezone()


def iso(t):
    return t.isoformat(timespec="seconds")


def _sessions():
    p = home.path("skills", "sessions", "sessions.py")
    if not os.path.exists(p):
        p = os.path.join(home.SRC, "packs", "therapy", "skills", "sessions", "sessions.py")
    spec = importlib.util.spec_from_file_location("pos_sessions", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def db():
    d = kit.load(STORE, None) or {}
    d.setdefault("clients", {})
    d.setdefault("appointments", [])
    d.setdefault("calls", {})
    d.setdefault("cards", [])
    d.setdefault("rules", [])
    d.setdefault("autopilot", {"on": False, "streak": 0, "offer_at": 10, "spot_every": 10, "since": None, "count": 0})
    return d


def save(d):
    kit.save(STORE, d)


def settings():
    cfg = home.load_cfg() or {}
    v = cfg.setdefault("visits", {})
    changed = False
    if not v.get("key"):
        v["key"] = _secrets.token_urlsafe(18)
        changed = True
    if changed:
        home.save_cfg(cfg)
    scale = float(os.environ.get("POS_TIME_SCALE") or v.get("time_scale") or 1)
    return {**v, "time_scale": scale}


def payer_type(payer):
    p = (payer or "").lower()
    return next((v for k, v in PAYER_TYPES.items() if k in p), "self-pay" if not p or "self" in p else "commercial")


# ---------------- suggestions ----------------
def suggest(d, client, kind, minutes, telehealth=True):
    """(suggestion, why[]): the code from the minutes, then the practice's own rules on top."""
    cpt, mod, note = _sessions().code(kind, minutes, telehealth)
    network = client.get("network", "in")
    s = {"cpt": cpt, "modifier": mod, "pos": "10" if telehealth else "11",
         "doc": "superbill" if network == "out" else "claim"}
    why = [f"{kind.replace('-', ' ')}, {minutes} min{' by video' if telehealth else ''} → "
           f"{cpt + ('-' + mod if mod else '') if cpt else 'not billable'}" + (f" ({note})" if note else ""),
           f"{'out-of-network' if network == 'out' else 'in-network'} ({client.get('payer') or 'self-pay'}) → {s['doc']}"]
    default_cpt = cpt
    for r in d["rules"]:
        w = r["when"]
        if w.get("payer") and w["payer"] != client.get("payer"):
            continue
        if w.get("kind") and w["kind"] != kind:
            continue
        if w.get("default_cpt") and w["default_cpt"] != default_cpt:
            continue
        s.update(r["set"])
        why.append(f"your rule: {rule_text(r)}")
    if not s.get("cpt"):
        s["doc"] = "none"  # nothing to bill, whatever a rule says about how to send it
    return s, why


def rule_text(r):
    w, s = r["when"], r["set"]
    scope = " · ".join(x for x in (w.get("payer"), (w.get("kind") or "").replace("-", " "),
                                   f"would be {w['default_cpt']}" if w.get("default_cpt") else "") if x)
    names = {"cpt": "code", "modifier": "modifier", "pos": "place of service", "doc": "send as"}
    return f"{scope or 'every visit'} → " + ", ".join(f"{names[k]} {v or 'none'}" for k, v in s.items())


# ---------------- events from doxy.me ----------------
def on_event(kind, payload, at=None):
    """A doxy.me app event: app-events:provider-joined | provider-left | session-ended. Returns the card made, if any."""
    t = at or now()
    sid = str((payload or {}).get("sessionId") or "")[:120]
    if not sid:
        raise ValueError("no sessionId")
    d = db()
    c = d["calls"].setdefault(sid, {"first": iso(t), "segments": [], "open": None, "ended": None})
    kind = kind.split(":")[-1]
    if kind == "provider-joined" and not c["open"] and not c["ended"]:
        c["open"] = iso(t)
    elif kind in ("provider-left", "session-ended") and c["open"]:
        c["segments"].append([c["open"], iso(t)])
        c["open"] = None
    card = None
    if kind == "session-ended" and not c["ended"]:
        c["ended"] = iso(t)
        card = _card_for_call(d, sid, c)
    save(d)
    return card


def _minutes(c):
    secs = sum((datetime.datetime.fromisoformat(b) - datetime.datetime.fromisoformat(a)).total_seconds()
               for a, b in c["segments"])
    return max(0, round(secs / 60 * settings()["time_scale"]))


def _match(d, start):
    """Today's appointment nearest the call's start, within 45 minutes, not matched yet."""
    best = None
    for a in d["appointments"]:
        if a.get("call") or a.get("no_show"):
            continue
        at = datetime.datetime.fromisoformat(f"{a['date']}T{a['time']}").astimezone()
        gap = abs((at - start).total_seconds())
        if gap <= 45 * 60 and (best is None or gap < best[0]):
            best = (gap, a)
    return best[1] if best else None


def _card_for_call(d, sid, c):
    start = datetime.datetime.fromisoformat(c["first"])
    appt = _match(d, start)
    minutes = _minutes(c)
    client = d["clients"].get(appt["client"], {}) if appt else {}
    kind = (appt or {}).get("kind") or client.get("kind") or "individual"
    s, why = suggest(d, client, kind, minutes)
    card = {"id": "V" + _secrets.token_hex(4), "type": "bill", "session": sid, "at": c["ended"],
            "appt": appt["id"] if appt else None, "client": appt["client"] if appt else None,
            "kind": kind, "minutes": minutes, "telehealth": True, "suggest": s, "why": why, "state": "open"}
    if appt:
        appt["call"] = sid
    else:
        card["why"].insert(0, "no appointment near this time: pick the client")
    d["cards"].append(card)
    _maybe_auto(d, card)
    return card


def sweep(d=None, t=None):
    """No-show cards: an appointment more than GRACE_MIN past its start with no call."""
    own = d is None
    d = d or db()
    t = t or now()
    made = []
    for a in d["appointments"]:
        if a.get("call") or a.get("no_show") or a["date"] != t.date().isoformat():
            continue
        at = datetime.datetime.fromisoformat(f"{a['date']}T{a['time']}").astimezone()
        if t - at > datetime.timedelta(minutes=GRACE_MIN):
            a["no_show"] = True
            card = {"id": "V" + _secrets.token_hex(4), "type": "no-show", "at": iso(t), "appt": a["id"],
                    "client": a["client"], "kind": a.get("kind", "individual"), "state": "open",
                    "suggest": {"message": "no-show", "fee": d["clients"].get(a["client"], {}).get("no_show_fee", 0)},
                    "why": [f"booked {a['time']}, nobody joined the room by {GRACE_MIN} minutes past"]}
            d["cards"].append(card)
            made.append(card)
    if own and made:
        save(d)
    return made


# ---------------- decisions ----------------
def _inputs(d, card):
    client = d["clients"].get(card.get("client") or "", {})
    return {"kind": card["kind"], "minutes": card.get("minutes"), "telehealth": card.get("telehealth", True),
            "network": client.get("network", "in"), "payer_type": payer_type(client.get("payer")),
            "payer": client.get("payer") or ""}


def _record(d, card, final, edited, by):
    inp = _inputs(d, card)
    rec = {"at": iso(now()), "job": "after-visit-billing", "inputs": {k: v for k, v in inp.items() if k != "payer"},
           "payer_scope": inp["payer"], "suggested": {k: card["suggest"].get(k) for k in FIELDS},
           "final": {k: final.get(k) for k in FIELDS}, "edited": edited, "by_role": by.get("role", "staff")}
    with open(kit.records(DECISIONS), "a") as f:
        f.write(json.dumps(rec) + "\n")


def _send(d, card, final, how):
    """Do it: in demo mode the superbill and the claim go to records/outbox/; the client gets the notice text."""
    client = d["clients"].get(card.get("client") or "", {})
    doc = final.get("doc")
    if doc in ("claim", "superbill"):
        item = {"card": card["id"], "client": card.get("client"), "cpt": final.get("cpt"),
                "modifier": final.get("modifier"), "pos": final.get("pos"), "minutes": card.get("minutes"),
                "at": iso(now()), "how": how}
        with open(kit.records("outbox", f"{doc}s.jsonl"), "a") as f:
            f.write(json.dumps(item) + "\n")
        if doc == "superbill" and client.get("email"):
            _text(client, "superbill-sent")
    kit.audit(f"visits.{doc or 'none'}", card.get("client"), card=card["id"], cpt=final.get("cpt"), how=how)


def _text(client, template, **kw):
    msg = {"to": client.get("phone") or client.get("email"), "template": template, "first": client.get("first", ""),
           "at": iso(now()), **kw}
    with open(kit.records("outbox", "texts.jsonl"), "a") as f:
        f.write(json.dumps(msg) + "\n")


def _maybe_auto(d, card):
    ap = d["autopilot"]
    if card["type"] != "bill" or not ap["on"] or not card.get("client") or not card["suggest"].get("cpt"):
        return
    ap["count"] += 1
    if ap["count"] % max(1, ap["spot_every"]) == 0:
        card["spot_check"] = True
        return
    final = dict(card["suggest"])
    _send(d, card, final, "autopilot")
    card.update(state="auto", final=final, decided_at=iso(now()), by="autopilot")
    _record(d, card, final, False, {"role": "autopilot"})


def decide(card_id, action, by, changes=None, client=None):
    """action: send | skip | undo | assign (only re-point the card to `client`). `changes` edits the suggestion before sending; `client` re-points the card."""
    d = db()
    card = next((c for c in d["cards"] if c["id"] == card_id), None)
    if not card:
        raise KeyError(card_id)
    ap = d["autopilot"]
    if action == "undo":
        if card["state"] not in ("auto", "done"):
            raise SystemExit("only a sent card can be undone")
        card.update(state="open", undone_at=iso(now()))
        card.pop("final", None)
        kit.audit("visits.undo", card.get("client"), card=card_id)
        if ap["on"]:
            ap.update(on=False, streak=0)
        save(d)
        return card
    if card["state"] != "open":
        raise SystemExit(f"card {card_id} is {card['state']}")
    if client:
        if client not in d["clients"]:
            raise KeyError(client)
        card["client"] = client
        card["suggest"], card["why"] = suggest(d, d["clients"][client], card["kind"], card.get("minutes") or 0)
    if action == "assign":
        save(d)
        return card
    if action == "skip":
        card.update(state="skipped", decided_at=iso(now()), by=by.get("id"))
        save(d)
        return card
    if action != "send":
        raise ValueError("action is send, skip or undo")
    if card["type"] == "no-show":
        c = d["clients"].get(card["client"], {})
        _text(c, "no-show", fee=card["suggest"].get("fee"))
        card.update(state="done", decided_at=iso(now()), by=by.get("id"))
        kit.audit("visits.no-show", card["client"], card=card_id)
        save(d)
        return card
    if not card.get("client"):
        raise SystemExit("pick the client first")
    final = {**card["suggest"], **{k: v for k, v in (changes or {}).items() if k in FIELDS}}
    edited = any(final.get(k) != card["suggest"].get(k) for k in FIELDS)
    if edited:
        _learn(d, card, final, by)
        ap.update(streak=0, on=False) if ap["on"] else ap.update(streak=0)
    else:
        ap["streak"] += 1
    _send(d, card, final, "sent")
    _record(d, card, final, edited, by)
    card.update(state="done", final=final, decided_at=iso(now()), by=by.get("id"), edited=edited)
    save(d)
    return card


def _learn(d, card, final, by):
    client = d["clients"].get(card["client"], {})
    diff = {k: final.get(k) for k in FIELDS if final.get(k) != card["suggest"].get(k)}
    when = {"payer": client.get("payer") or None, "kind": card["kind"]}
    if "cpt" in diff:
        when["default_cpt"] = _sessions().code(card["kind"], card.get("minutes") or 0, True)[0]
    when = {k: v for k, v in when.items() if v}
    for r in d["rules"]:
        if r["when"] == when:
            r["set"].update(diff)
            r["at"] = iso(now())
            return r
    r = {"id": "R" + _secrets.token_hex(3), "when": when, "set": diff, "from_card": card["id"],
         "by": by.get("id"), "at": iso(now())}
    d["rules"].append(r)
    kit.audit("visits.rule", None, rule=r["id"], text=rule_text(r))
    return r


def autopilot(on, by):
    d = db()
    ap = d["autopilot"]
    if on and ap["streak"] < ap["offer_at"]:
        raise SystemExit(f"autopilot opens after {ap['offer_at']} cards sent without an edit in a row "
                         f"({ap['streak']} so far)")
    ap.update(on=bool(on), since=iso(now()) if on else None, count=0)
    kit.audit("visits.autopilot", None, on=bool(on), by=by.get("id"))
    save(d)
    return ap


# ---------------- evals ----------------
def decisions():
    try:
        with open(kit.records(DECISIONS)) as f:
            return [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        return []


def check():
    """Replay every recorded decision against today's code and rules: the practice's own evals."""
    d = db()
    rows = decisions()
    passed, failed = 0, []
    for r in rows:
        inp = r["inputs"]
        client = {"payer": r.get("payer_scope"), "network": inp["network"]}
        s, _ = suggest(d, client, inp["kind"], inp["minutes"] or 0, inp.get("telehealth", True))
        got = {k: s.get(k) for k in FIELDS}
        if got == r["final"]:
            passed += 1
        else:
            failed.append({"inputs": inp, "want": r["final"], "got": got})
    return {"cases": len(rows), "passed": passed, "failed": failed[:20]}


def pool():
    """What this practice could contribute to a shared, de-identified collection (counted, never sent)."""
    rows = decisions()
    by = {}
    for r in rows:
        k = f"{r['inputs']['kind']} · {r['inputs']['network']}-network · {r['inputs']['payer_type']}"
        by[k] = by.get(k, 0) + 1
    return {"decisions": len(rows), "edited": sum(1 for r in rows if r["edited"]), "by_kind": by,
            "sharing": bool((home.load_cfg() or {}).get("visits", {}).get("share_rules"))}


# ---------------- views ----------------
def view():
    d = db()
    if sweep(d):
        save(d)
    st = settings()

    def show(c):
        cl = d["clients"].get(c.get("client") or "", {})
        appt = next((a for a in d["appointments"] if a["id"] == c.get("appt")), {})
        return {**c, "client_name": f"{cl.get('first', '')} {cl.get('last', '')[:1]}.".strip() if cl else None,
                "payer": cl.get("payer"), "network": cl.get("network"), "booked": appt.get("time")}
    cards = sorted(d["cards"], key=lambda c: c["at"], reverse=True)
    ap = d["autopilot"]
    return {
        "open": [show(c) for c in cards if c["state"] == "open"],
        "recent": [show(c) for c in cards if c["state"] != "open"][:15],
        "rules": [{"id": r["id"], "text": rule_text(r), "at": r["at"]} for r in d["rules"]],
        "autopilot": {**ap, "available": ap["on"] or ap["streak"] >= ap["offer_at"]},
        "checks": check(),
        "clients": [{"id": k, "name": f"{v.get('first', '')} {v.get('last', '')}".strip()} for k, v in d["clients"].items()],
        "today": [{**a, "name": d["clients"].get(a["client"], {}).get("first")} for a in d["appointments"]
                  if a["date"] == now().date().isoformat()],
        "time_scale": st["time_scale"],
    }


# ---------------- a demo day ----------------
CLIENTS = {
    "C101": {"first": "Jordan", "last": "Avery", "payer": "Aetna", "network": "in", "phone": "555-010-3101", "email": "jordan@example.com"},
    "C102": {"first": "Sam", "last": "Rivera", "payer": "Self-pay (out-of-network)", "network": "out", "phone": "555-010-3102", "email": "sam@example.com", "no_show_fee": 75},
    "C103": {"first": "Priya", "last": "Shah", "payer": "Cigna", "network": "out", "phone": "555-010-3103", "email": "priya@example.com"},
    "C104": {"first": "Marcus", "last": "Lee", "payer": "Medicaid", "network": "in", "phone": "555-010-3104", "email": "marcus@example.com", "no_show_fee": 0},
    "C105": {"first": "Elena", "last": "Novak", "payer": "Blue Cross", "network": "in", "phone": "555-010-3105", "email": "elena@example.com"},
    "C106": {"first": "Theo", "last": "Brooks", "payer": "Aetna", "network": "in", "phone": "555-010-3106", "email": "theo@example.com"},
}


def seed_demo(t=None, history=True):
    """Synthetic clients and today's schedule around now: one visit coming up, one no-show, and (with history)
    past visits already decided so the practice's evals and the autopilot streak have something to show."""
    t = (t or now()).replace(second=0, microsecond=0)
    d = db()
    d["clients"] = {k: dict(v) for k, v in CLIENTS.items()}
    hm = lambda dt: dt.strftime("%H:%M")
    today = t.date().isoformat()
    d["appointments"] = [
        {"id": "A1", "client": "C102", "date": today, "time": hm(t - datetime.timedelta(minutes=25)), "kind": "individual"},
        {"id": "A2", "client": "C101", "date": today, "time": hm(t + datetime.timedelta(minutes=1)), "kind": "individual"},
        {"id": "A3", "client": "C103", "date": today, "time": hm(t + datetime.timedelta(minutes=8)), "kind": "individual"},
        {"id": "A4", "client": "C105", "date": today, "time": hm(t + datetime.timedelta(minutes=120)), "kind": "intake"},
    ]
    d["calls"], d["cards"], d["rules"] = {}, [], []
    d["autopilot"] = {"on": False, "streak": 0, "offer_at": 7, "spot_every": 10, "since": None, "count": 0}
    save(d)
    try:
        os.remove(kit.records(DECISIONS))
    except FileNotFoundError:
        pass
    if history:  # a week of past visits, decided the way this practice does them; the first one was corrected
        past = [("C103", "individual", 53, {"doc": "claim"}), ("C104", "individual", 55, None),
                ("C106", "individual", 45, None), ("C105", "family-with-client", 50, None),
                ("C101", "individual", 50, None), ("C106", "intake", 60, None), ("C104", "individual", 30, None)]
        who = {"id": "demo", "role": "physician"}
        for i, (cid, kind, mins, changes) in enumerate(past):
            d = db()
            s, why = suggest(d, d["clients"][cid], kind, mins)
            at = iso(t - datetime.timedelta(days=7 - i, hours=2))
            d["cards"].append({"id": f"VH{i}", "type": "bill", "session": f"hist-{i}", "at": at, "appt": None,
                               "client": cid, "kind": kind, "minutes": mins, "telehealth": True, "suggest": s,
                               "why": why, "state": "open"})
            save(d)
            decide(f"VH{i}", "send", who, changes)
        d = db()
    return d
