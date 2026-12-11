"""What grants trust lives where only the server can write it: records/server/.

    stages.json      each job's stage and when it got there
    approvals.json   spec pages and eval cases a person approved, with the hash of what they approved
    decisions.jsonl  drafts approved or rejected, predictions graded right or wrong
    grades.jsonl     the grade each of those counts as, for accuracy
    staff.json       who can log in (token hashes)

The agent can read these (it needs its stages) but, with `agent_user` set in config.json, it runs its commands
as another OS user that cannot write them, and its read and edit tools refuse this folder. So it cannot move a
job, approve its own work, grade itself, or let itself in.
"""
import datetime
import json
import os

from . import home

DIR = os.path.join(home.RECORDS, "server")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def path(name):
    os.makedirs(DIR, mode=0o750, exist_ok=True)
    return os.path.join(DIR, name)


def protected(p):
    """Is this path inside the server's folder (after following symlinks)?"""
    real = os.path.realpath(p)
    return real == os.path.realpath(DIR) or real.startswith(os.path.realpath(DIR) + os.sep)


def load(name, default):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save(name, obj):
    p = path(name)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.chmod(tmp, 0o600 if name == "staff.json" else 0o640)
    os.replace(tmp, p)


def append(name, rec):
    p = path(name)
    new = not os.path.exists(p)
    with open(p, "a") as f:
        f.write(json.dumps(rec) + "\n")
    if new:
        os.chmod(p, 0o640)


def lines(name):
    p = path(name)
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return [json.loads(x) for x in f if x.strip()]


# ---------- stages ----------

def stages():
    st = load("stages.json", None)
    if st is None:  # first run: take the stages jobs.json had (homes made before this folder existed)
        try:
            with open(os.path.join(home.HOME, "jobs.json")) as f:
                st = {k: {"stage": v.get("stage", "watch"), "since": v.get("since", "")} for k, v in json.load(f).items()}
        except (FileNotFoundError, ValueError):
            st = {}
        save("stages.json", st)
    return st


def set_stage(job, stage):
    st = stages()
    st[job] = {"stage": stage, "since": now()}
    save("stages.json", st)
    return st[job]


# ---------- approvals of specs and evals ----------

def approvals():
    return load("approvals.json", {})


def approve(key, sha, by):
    a = approvals()
    a[key] = {"sha": sha, "by": by, "at": now()}
    save("approvals.json", a)


def approved(key, sha):
    a = approvals().get(key)
    return bool(a and a.get("sha") == sha)


def isolate(agent_user):
    """Run as root once: the agent's commands run as `agent_user`, who shares a group with the server and can
    work in the home, but not in records/server/ (or read staff.json)."""
    import grp
    import pwd
    import shutil
    if os.geteuid() != 0:
        raise SystemExit("run `pos isolate <agent-user>` as root (or use the Docker image, which does this)")
    try:
        agent = pwd.getpwnam(agent_user)
    except KeyError:
        raise SystemExit(f"no OS user {agent_user!r}: create it first (useradd --system --no-create-home {agent_user})")
    owner = pwd.getpwuid(os.stat(home.HOME).st_uid)
    if owner.pw_uid == agent.pw_uid:
        raise SystemExit("the home must belong to the server's user, not the agent's")
    gid = owner.pw_gid
    if agent.pw_gid != gid and grp.getgrgid(gid).gr_name not in [g.gr_name for g in grp.getgrall() if agent_user in g.gr_mem]:
        raise SystemExit(f"add {agent_user} to the group {grp.getgrgid(gid).gr_name} first (usermod -aG ...)")
    server_only = {os.path.join(home.HOME, f) for f in ("config.json", "mcp.json", ".git")}
    for root, dirs, files in os.walk(home.HOME):
        if protected(root) or "/.git" in root + "/":
            continue
        for n in dirs + files:
            p = os.path.join(root, n)
            if protected(p) or os.path.islink(p) or p in server_only:
                continue
            shutil.chown(p, owner.pw_uid, gid)
            os.chmod(p, (os.stat(p).st_mode | 0o060) & ~0o007 | (0o010 if os.path.isdir(p) else 0))
    os.chmod(home.HOME, 0o2770)
    for p in server_only:  # settings the server acts on and git (whose hooks it would run): no group write
        if os.path.exists(p):
            for root, dirs, files in os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), [], [os.path.basename(p)])]:
                for n in ([root] if os.path.isdir(p) else []) + [os.path.join(root, f) for f in files]:
                    os.chmod(n, os.stat(n).st_mode & ~0o022)
    os.makedirs(DIR, exist_ok=True)
    for root, dirs, files in os.walk(DIR):
        for n in [root] + [os.path.join(root, f) for f in files]:
            shutil.chown(n, owner.pw_uid, gid)
            os.chmod(n, 0o750 if os.path.isdir(n) else (0o600 if n.endswith("staff.json") else 0o640))
    cfg = home.load_cfg()
    cfg["agent_user"] = agent_user
    home.save_cfg(cfg)
    return (f"the agent's commands now run as {agent_user}; records/server/ is {owner.pw_name}'s alone. "
            "`pos doctor` checks this.")
