"""Work at a time. calendar/<name>.md, with frontmatter:

    ---
    when: 0 15 * * 1-5          (five cron fields, local time) | every 15m | 2026-12-14 07:30
    gate: billing-mind          (optional: not at the watch stage; at `do`, only while its approved specs pass)
    run: python3 skills/referral-intake/intake.py new
    ---
    The prompt; the output of `run` is put after it.

There is no always-on scheduler: the system's cron calls `pos calendar run` each minute. If `run` prints nothing,
no model runs, so an empty fax inbox costs nothing.
"""
import datetime
import glob
import json
import os
import re
import subprocess

from . import home, tools

STATE = os.path.join(home.RECORDS, "calendar.json")


def parse(path):
    with open(path) as f:
        text = f.read()
    meta, body = {}, text
    m = re.match(r"---\n(.*?)\n---\n?(.*)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    return meta, body.strip()


def field(spec, value, lo, hi):
    for part in spec.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = map(int, part.split("-"))
        else:
            a = b = int(part)
        if a <= value <= b and (value - a) % step == 0:
            return True
    return False


def cron(spec, t):
    mi, h, dom, mon, dow = spec.split()
    return (field(mi, t.minute, 0, 59) and field(h, t.hour, 0, 23) and field(dom, t.day, 1, 31)
            and field(mon, t.month, 1, 12) and field(dow.replace("7", "0"), t.isoweekday() % 7, 0, 6))


def due(when, last, now):
    """Is an event with this `when` due now, given when it last ran (a datetime or None)?"""
    now = now.replace(second=0, microsecond=0)
    if last and last.replace(second=0, microsecond=0) == now:
        return False
    m = re.fullmatch(r"every (\d+)([mhd])", when)
    if m:
        span = datetime.timedelta(**{{"m": "minutes", "h": "hours", "d": "days"}[m.group(2)]: int(m.group(1))})
        return last is None or now - last >= span
    if re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", when):
        return last is None and now >= datetime.datetime.strptime(when, "%Y-%m-%d %H:%M")
    return len(when.split()) == 5 and cron(when, now)


def state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def events():
    out = []
    for f in sorted(glob.glob(home.path("calendar", "*.md"))):
        meta, body = parse(f)
        if meta.get("when"):
            out.append((os.path.basename(f)[:-3], meta, body))
    return out


def show():
    st = state()
    lines = [f"{name:28} {meta['when']:18} last: {st.get(name, 'never')}" for name, meta, _ in events()]
    return "\n".join(lines) or "no events in calendar/"


def run_due(make_agent, now=None, only=None):
    """Run the events that are due, or with `only`, that one event now, whether due or not."""
    now = now or datetime.datetime.now()
    st, out = state(), []
    for name, meta, body in events():
        last = datetime.datetime.fromisoformat(st[name]) if name in st else None
        if only and name != only:
            continue
        if not only and not due(meta["when"], last, now):
            continue
        if meta.get("gate"):
            from . import ladder
            ok, why = ladder.may_run(meta["gate"])
            if not ok:
                out.append(f"{name}: gated, not run ({why}). `pos jobs` shows the ladder.")
                continue
        st[name] = now.isoformat(timespec="minutes")
        os.makedirs(home.RECORDS, exist_ok=True)
        with open(STATE, "w") as f:  # before running, so a slow event is not started twice
            json.dump(st, f, indent=1)
        output = ""
        if meta.get("run"):
            env, secrets = tools.shell_env()
            p = subprocess.run(tools.as_agent(["bash", "-c", meta["run"]]), cwd=home.HOME, env=env, capture_output=True,
                               text=True, timeout=900)
            output = tools.mask((p.stdout + p.stderr).strip(), secrets)
            if not output:
                out.append(f"{name}: nothing to do")
                continue
        if not body:
            out.append(f"{name}: {output[:500]}")
            continue
        prompt = f"[calendar: {name}]\n{body}" + (f"\n\nOutput of `{meta['run']}`:\n{tools.cut(output)}" if output else "")
        answer = make_agent().turn(prompt)
        with open(os.path.join(home.RECORDS, "calendar.log"), "a") as f:
            f.write(f"## {now:%Y-%m-%d %H:%M} {name}\n{answer}\n\n")
        out.append(f"{name}: {answer}")
    return "\n".join(out)
