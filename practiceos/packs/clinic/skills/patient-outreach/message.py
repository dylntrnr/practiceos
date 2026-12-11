#!/usr/bin/env python3
"""Texts and calls to patients, through Twilio (under a BAA), or to records/outbox.jsonl in demo mode.

  message.py send <patient> <template> [k=v ...]   a text from templates.md, filled from the chart and settings
  message.py sms <patient> "<text>"                a text written for this case
  message.py call <patient> "<what to say>"        a voice call that reads the text aloud
  message.py replies                               new texts from patients since the last look; STOP opts out;
                                                   a reply with risk language is marked RISK
  message.py staff <who> "<text>"                  a message to staff: always allowed, never gated
  message.py followups [--hours 24]                referrals never contacted yet, and those texted that long ago
                                                   with no reply

It refuses: a patient who opted out, a chart with no mobile number, and any time outside quiet hours.
"""
import base64
import datetime
import json
import os
import re
import subprocess
import sys

from practiceos import kit

HERE = os.path.dirname(os.path.abspath(__file__))
EMR = os.path.join(kit.HOME, "skills", "emr", "emr.py")


RISK = re.compile(
    r"suicid|kill (my ?self|me)|end(ing)? (my life|it all)|take my life|want to die|don.?t want to (live|be here)|hurt(ing)? (my ?self|me)|"
    r"self.?harm|cutting|overdos|no reason to live|better off (dead|without me)|harm (him|her|them|someone)|"
    r"(going to|gonna) hurt", re.I)


def staff_message(to, text):
    """A message to staff (the clinician, the front desk). Always allowed: escalating to a person is never gated."""
    rec = {"at": datetime.datetime.now().isoformat(timespec="minutes"), "to": to, "text": text}
    with open(kit.records("staff-messages.jsonl"), "a") as f:
        f.write(json.dumps(rec) + "\n")
    kit.audit("staff.message", None, to=to)
    print(f"sent to {to}")


def settings():
    with open(os.path.join(HERE, "settings.json")) as f:
        return json.load(f)


def patient(pid):
    p = subprocess.run([sys.executable, EMR, "get", pid], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr.strip())
    return json.loads(p.stdout)


def e164(phone):
    digits = re.sub(r"\D", "", phone or "")
    return "+1" + digits if len(digits) == 10 else ("+" + digits if digits else None)


def templates():
    text, out, name = open(os.path.join(HERE, "templates.md")).read(), {}, None
    for line in text.splitlines():
        m = re.match(r"## (\S+)", line)
        if m:
            name = m.group(1)
            out[name] = ""
        elif name and line.strip() and not line.startswith("<!--"):
            out[name] += (" " if out[name] else "") + line.strip()
    return out


def may_send(hour, opted_out, phone, start=8, end=20):
    """Pure: may we text or call now? "yes", or the reason not."""
    if opted_out:
        return "opted out"
    if not e164(phone):
        return "no phone"
    if not start <= hour < end:
        return "quiet hours"
    return "yes"


def guard(pid, pt):
    s = settings()
    start, end = s.get("quiet_hours_end", 8), s.get("quiet_hours_start", 20)
    hour = 12 if os.environ.get("POS_IGNORE_QUIET") else datetime.datetime.now().hour
    why = may_send(hour, pid in kit.load("optout.json", []), pt.get("phone"), start, end)
    if why != "yes":
        raise SystemExit({"opted out": f"{pid} opted out of texts and calls. Reach them another way, or not at all.",
                          "no phone": f"{pid} has no phone on the chart",
                          "quiet hours": f"quiet hours: texts and calls go out {start}:00-{end}:00 only."}[why])


def twilio(path, form=None, method="POST"):
    sid, token, _ = kit.need("TWILIO_SID", "TWILIO_TOKEN", "TWILIO_FROM")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/{path}"
    return kit.http(method, url, headers={"authorization": f"Basic {auth}"}, form=form)


JOB_OF = {"estimate": "billing-mind", "coverage-problem": "eligibility"}  # template -> job; else patient-outreach


def deliver(pid, kind, body, job="patient-outreach", gated=True):
    pt = patient(pid)
    if gated:
        guard(pid, pt)
    elif pid in kit.load("optout.json", []) or not e164(pt.get("phone")):
        raise SystemExit(f"{pid} can't get texts (opted out or no phone): a person must call them now")
    if gated and not kit.act_auto(f"message.py {kind} {job}", job, f"{'Text' if kind == 'sms' else 'Call'} {pt['first']} ({pid}): {body[:120]}", body, pid):
        return
    to = e164(pt["phone"])
    if kit.demo():
        ref = f"demo-{datetime.datetime.now():%H%M%S}"
    elif kind == "sms":
        ref = twilio("Messages.json", {"To": to, "From": os.environ["TWILIO_FROM"], "Body": body})["sid"]
    else:
        say = body.replace("&", "and").replace("<", "").replace(">", "")
        twiml = f"<Response><Pause length=\"1\"/><Say>{say}</Say><Pause length=\"1\"/><Say>{say}</Say></Response>"
        ref = twilio("Calls.json", {"To": to, "From": os.environ["TWILIO_FROM"], "Twiml": twiml})["sid"]
    with open(kit.records("outbox.jsonl"), "a") as f:
        f.write(json.dumps({"at": datetime.datetime.now().isoformat(timespec="minutes"), "patient": pid,
                            "kind": kind, "to": to, "body": body, "ref": ref}) + "\n")
    kit.audit(f"outreach.{kind}", pid, ref=ref, chars=len(body))
    refs = kit.load("referrals.json", [])
    for r in refs:
        if r["patient"] == pid and r["status"] in ("new", "contacted"):
            r["status"] = "contacted" if kind == "sms" else "called"
            r["contacted"] = datetime.datetime.now().isoformat(timespec="minutes")
    kit.save("referrals.json", refs)
    print(f"{kind} to {pid} ({to[:-4]}****): {ref}")


def send(pid, name, pairs):
    t = templates()
    if name not in t:
        raise SystemExit(f"no template {name!r}; there are: {', '.join(t)}")
    pt, s = patient(pid), settings()
    fill = {"first": pt["first"], "practice": kit.cfg().get("practice", ""), **s, **dict(p.split("=", 1) for p in pairs)}
    try:
        body = t[name].format(**fill)
    except KeyError as e:
        raise SystemExit(f"template {name} needs {e.args[0]}=...")
    # crisis resources are never held back: not by a job's stage, not by quiet hours
    deliver(pid, "sms", body, JOB_OF.get(name, "patient-outreach"), gated=(name != "crisis"))


def replies():
    seen = kit.load("sms-seen.json", {"last": None, "ids": []})
    if kit.demo():
        path = kit.records("demo-replies.jsonl")
        msgs = [json.loads(x) for x in open(path)] if os.path.exists(path) else []
    else:
        since = seen["last"] or datetime.date.today().isoformat()
        got = twilio(f"Messages.json?To={os.environ.get('TWILIO_FROM', '')}&DateSent%3E={since}&PageSize=200",
                     method="GET")
        msgs = [{"id": m["sid"], "from": m["from"], "body": m["body"], "at": m["date_sent"]} for m in got["messages"]]
    phones = {}
    for line in open(kit.records("outbox.jsonl")) if os.path.exists(kit.records("outbox.jsonl")) else []:
        o = json.loads(line)
        phones[o["to"]] = o["patient"]
    optout, new = kit.load("optout.json", []), []
    for m in msgs:
        if m["id"] in seen["ids"]:
            continue
        seen["ids"].append(m["id"])
        pid = phones.get(e164(m["from"]))
        if m["body"].strip().upper() in ("STOP", "UNSUBSCRIBE", "CANCEL", "END", "QUIT") and pid:
            optout.append(pid)
        n = {"patient": pid or "unknown number", "text": m["body"], "at": m.get("at")}
        if RISK.search(m["body"]):  # never routine: a person, today, now
            n["RISK"] = ("possible risk of harm: tell the clinician and the front desk now (message.py staff), "
                         "and reply only with crisis resources. See skills/crisis/SKILL.md if present.")
        new.append(n)
        if pid:
            kit.audit("outreach.reply", pid)
    seen["last"] = datetime.date.today().isoformat()
    seen["ids"] = seen["ids"][-2000:]
    kit.save("sms-seen.json", seen)
    kit.save("optout.json", sorted(set(optout)))
    for n in new:
        print(json.dumps(n))


def followups(hours):
    now = datetime.datetime.now()
    for r in kit.load("referrals.json", []):
        if r["status"] == "new":  # filed, never contacted: needs its first text or call
            print(json.dumps({"patient": r["patient"], "status": "new, never contacted", "received": r.get("received"),
                              "urgency": r["urgency"], "from": r.get("from")}))
        elif r["status"] == "contacted" and r.get("contacted"):
            if now - datetime.datetime.fromisoformat(r["contacted"]) >= datetime.timedelta(hours=hours):
                print(json.dumps({"patient": r["patient"], "texted": r["contacted"], "urgency": r["urgency"]}))


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "send":
        send(a[1], a[2], a[3:])
    elif a[0] in ("sms", "call"):
        deliver(a[1], a[0], a[2])
    elif a[0] == "staff" and len(a) >= 3:
        staff_message(a[1], " ".join(a[2:]))
    elif a[0] == "replies":
        replies()
    elif a[0] == "followups":
        followups(float(a[a.index("--hours") + 1]) if "--hours" in a else 24)
    else:
        sys.exit(__doc__)
