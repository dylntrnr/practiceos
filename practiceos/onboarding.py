"""The setup checklist behind the web app's Setup screen: each step says whether it is done, and takes its
values. Secrets go to .env files the model never sees; settings go to config.json or the skill's own files."""
import csv
import datetime
import glob
import hashlib
import io
import json
import os

from . import home, staff

SECRET_FILES = {"model": "connectors/model.env", "emr": "skills/emr/.env", "texting": "skills/patient-outreach/.env",
                "eligibility": "skills/eligibility/.env"}


def _env(rel):
    p = home.path(rel)
    out = {}
    if os.path.exists(p):
        for line in open(p):
            if "=" in line and not line.startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                out[k] = v
    return out


def _set_env(rel, values):
    p = home.path(rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    cur = _env(rel)
    cur.update({k: v.strip() for k, v in values.items() if v and v.strip()})
    with open(p, "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in cur.items()))
    os.chmod(p, 0o600)


def _seed_hash(rel):
    p = home.seed_file(rel)
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if p else None


def _changed(rel):
    p = home.path(rel)
    return os.path.exists(p) and hashlib.sha256(open(p, "rb").read()).hexdigest() != _seed_hash(rel)


def steps():
    cfg = home.load_cfg() or dict(home.DEFAULTS)
    demo = bool(cfg.get("demo"))
    has = lambda rel, *names: all(_env(rel).get(n) for n in names)  # noqa: E731
    settings = home.path("skills", "patient-outreach", "settings.json")
    s = json.load(open(settings)) if os.path.exists(settings) else {}
    people = staff.people()
    observed = glob.glob(home.path("records", "observed", "watch-*.jsonl"))
    cal = home.path("records", "calendar.json")
    recent_cal = os.path.exists(cal) and (datetime.datetime.now().timestamp() - os.path.getmtime(cal)) < 3 * 86400
    fax_seen = bool(os.listdir(home.path("inbox", "fax", "done"))) if os.path.isdir(home.path("inbox", "fax", "done")) else False
    D = " (demo mode: simulated)" if demo else ""
    return [
        {"id": "practice", "title": "Your practice", "done": bool(cfg.get("practice") and cfg.get("owner") and cfg.get("npi")),
         "help": "The name patients know you by, the physician, and the group NPI used for insurance checks.",
         "fields": [{"name": "practice", "label": "Practice name", "secret": False, "value": cfg.get("practice", "")},
                    {"name": "owner", "label": "Physician", "secret": False, "value": cfg.get("owner", "")},
                    {"name": "npi", "label": "NPI", "secret": False, "value": cfg.get("npi", "")},
                    {"name": "phone", "label": "Phone patients call", "secret": False, "value": s.get("phone", "")},
                    {"name": "scheduling_link", "label": "Online booking link", "secret": False,
                     "value": s.get("scheduling_link", "")}]},
        {"id": "team", "title": "Your team", "done": len(people) >= 2,
         "help": "Add each person who will use practiceOS. Each gets a private login link, shown once here. "
                 "Team so far: " + (", ".join(f"{v['name']} ({v['role']})" for v in people.values()) or "nobody"),
         "fields": [{"name": "id", "label": "Short id (e.g. maria)", "secret": False, "value": ""},
                    {"name": "name", "label": "Name", "secret": False, "value": ""},
                    {"name": "role", "label": "Role: staff or physician", "secret": False, "value": "staff"}]},
        {"id": "model", "title": "AI model (under a BAA)", "done": demo or (bool(cfg.get("baa")) and (has(SECRET_FILES["model"], "ANTHROPIC_API_KEY") or bool(os.environ.get("ANTHROPIC_API_KEY")))),
         "help": "An Anthropic API key from an account with a signed Business Associate Agreement. Type 'yes' "
                 "to confirm the BAA is signed. Hosted practiceOS includes this." + D,
         "fields": [{"name": "ANTHROPIC_API_KEY", "label": "API key", "secret": True, "value": ""},
                    {"name": "baa", "label": "BAA signed? (yes)", "secret": False, "value": "yes" if cfg.get("baa") else ""}]},
        {"id": "fees", "title": "Your fee schedule", "done": _changed("skills/billing-mind/fee-schedule.csv"), "upload": True,
         "help": "Upload a CSV with columns cpt, description, charge, self_pay, copay_applies (y/n), noncovered (y/n), "
                 "then one column per payer with your contracted allowed amount. Estimates use it. "
                 "Until you upload yours, estimates use sample numbers.", "fields": []},
        {"id": "emr", "title": "Your EMR", "done": demo or has(SECRET_FILES["emr"], "FHIR_BASE", "FHIR_TOKEN"),
         "help": "Your EMR's FHIR address and a system token. Your EMR vendor or practiceOS consulting can get these." + D,
         "fields": [{"name": "FHIR_BASE", "label": "FHIR base URL", "secret": False, "value": _env(SECRET_FILES["emr"]).get("FHIR_BASE", "")},
                    {"name": "FHIR_TOKEN", "label": "Token", "secret": True, "value": ""}]},
        {"id": "fax", "title": "Incoming faxes", "done": demo or fax_seen,
         "help": f"Have your fax service (under a BAA) deliver incoming faxes as PDFs into {home.path('inbox', 'fax')}. "
                 "Most services can save to a folder, an SFTP site, or email to a rule that saves attachments. "
                 "This turns green after the first fax is filed." + D, "fields": []},
        {"id": "texting", "title": "Texts and calls", "done": demo or has(SECRET_FILES["texting"], "TWILIO_SID", "TWILIO_TOKEN", "TWILIO_FROM"),
         "help": "A Twilio account under Twilio's BAA, with a number registered for business texting (A2P 10DLC)." + D,
         "fields": [{"name": "TWILIO_SID", "label": "Account SID", "secret": False, "value": _env(SECRET_FILES["texting"]).get("TWILIO_SID", "")},
                    {"name": "TWILIO_TOKEN", "label": "Auth token", "secret": True, "value": ""},
                    {"name": "TWILIO_FROM", "label": "Texting number (+1...)", "secret": False, "value": _env(SECRET_FILES["texting"]).get("TWILIO_FROM", "")}]},
        {"id": "eligibility", "title": "Insurance checks", "done": demo or has(SECRET_FILES["eligibility"], "STEDI_API_KEY"),
         "help": "A Stedi API key (clearinghouse, under a BAA) for real-time eligibility." + D,
         "fields": [{"name": "STEDI_API_KEY", "label": "Stedi API key", "secret": True, "value": ""}]},
        {"id": "watcher", "title": "Install the watcher on front-desk computers", "done": bool(observed),
         "help": "In Chrome, install the practiceOS Watcher extension. In its options put this server's address and the "
                 "person's login token, then on each work site (your EMR, payer portals, fax site) click 'Watch this site'. "
                 "It shows a badge whenever it is learning, and staff can pause it.", "fields": []},
        {"id": "schedule", "title": "Background work is running", "done": recent_cal,
         "help": "On your own computer, `pos desktop install` does this for you; hosted practiceOS does too. "
                 "On a server without them: add `* * * * * pos calendar run` to cron.",
         "fields": []},
    ]


def view():
    st = steps()
    return {"done": all(s["done"] for s in st), "steps": st}


def save(step, values, by):
    cfg = home.load_cfg() or dict(home.DEFAULTS)
    msg = None
    if step == "practice":
        for k in ("practice", "owner", "npi"):
            if values.get(k, "").strip():
                cfg[k] = values[k].strip()
        home.save_cfg(cfg)
        p = home.path("skills", "patient-outreach", "settings.json")
        s = json.load(open(p)) if os.path.exists(p) else {}
        s.update({k: values[k].strip() for k in ("phone", "scheduling_link") if values.get(k, "").strip()})
        with open(p, "w") as f:
            json.dump(s, f, indent=2)
    elif step == "team":
        token = staff.add(values["id"].strip(), values.get("name", "").strip() or values["id"], values.get("role", "staff").strip())
        msg = f"Login link for {values.get('name') or values['id']} (shown once): {staff.link(token)}"
    elif step == "model":
        _set_env(SECRET_FILES["model"], {"ANTHROPIC_API_KEY": values.get("ANTHROPIC_API_KEY", "")})
        if values.get("baa", "").strip().lower() in ("yes", "y", "true"):
            cfg["baa"] = True
            home.save_cfg(cfg)
    elif step in SECRET_FILES:
        _set_env(SECRET_FILES[step], values)
    else:
        raise KeyError(f"step {step} takes no values")
    from . import kit
    kit.audit("setup", None, step=step, by=by)
    out = view()
    if msg:
        out["message"] = msg
    return out


def upload(step, text, by):
    if step != "fees":
        raise KeyError(f"step {step} takes no upload")
    rows = list(csv.DictReader(io.StringIO(text)))
    need = {"cpt", "description", "charge", "self_pay", "copay_applies", "noncovered"}
    if not rows or not need <= set(rows[0]):
        raise ValueError(f"the CSV needs the columns {', '.join(sorted(need))}, then one per payer")
    for r in rows:
        float(r["charge"] or 0)
    with open(home.path("skills", "billing-mind", "fee-schedule.csv"), "w") as f:
        f.write(text)
    from . import agent, kit
    kit.audit("setup.fees", None, rows=len(rows), by=by)
    agent.commit(f"fee schedule uploaded by {by}")
    return view()
