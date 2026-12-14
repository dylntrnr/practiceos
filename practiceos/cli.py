"""pos: the command line.

    pos init                  make the home (~/.practiceos, or $POS_HOME)
    pos demo                  a synthetic practice: patients, tomorrow's schedule, a referral fax
    pos demo --pack therapy   a synthetic therapy practice with today's video visits (After the visit)
    pos visits [check|pool|key|demo]   after-visit billing: the practice's evals, what it could share, doxy.me key
    pos                       chat
    pos "do this"             one prompt, then exit (piped stdin is appended)
    pos -c                    continue the last session
    pos --json                JSON lines on stdin and stdout, for an app
    pos serve [port]          the OpenAI chat completions API
    pos calendar [run]        the events, or run the due ones (call from cron each minute)
    pos recall <words>        search memory, skills and problems
    pos git                   put the home under git: every turn that changes it is one commit
    pos mcp [server [tool [json]]]
    pos secret <folder> <NAME>   store a secret in <folder>/.env without the model seeing it
    pos audit [n]             the last n entries of the PHI audit log
    pos observe [import <file.har> [label]]   what the old system was seen doing
    pos specs [run [job|page]] | approve <page> | gate <job>   acceptance tests
    pos jobs [<job> <stage>]  the ladder: watch, shadow, draft, do; moving a job needs a terminal
    pos staff [add <id> "<Name>" [--role physician|staff] | remove <id>]   web app logins
    pos corrections [--new]   what staff corrected
    pos host ...              many practices on one server (hosted practiceOS): `pos host` for help
    pos evals [run [job|case] [-n 3] [--regressions]] | baseline | report   the model's judgement, measured
    pos home                  the path of the home
    pos desktop install|status|open|uninstall   run practiceOS on this computer, starting at login
    pos watch [--allow APP] [--pause N]         the desktop watcher (apps outside the browser)
    pos inbox                 incoming work waiting under inbox/ (the inbox sweep reads this)
    pos discover [--new] | show <id> | propose <id> <job> "<Title>" "<about>"   work staff repeat, as candidate jobs
    pos doctor [--url URL]    what is set up, what is not, and how to fix it
    pos backup [dir] [--plain]   an encrypted backup of the whole home ($POS_BACKUP_PASSPHRASE)
    pos restore <archive> <empty-dir>
    pos scheduler             run the calendar every minute (for containers; cron does it otherwise)

Flags: --session <id>, --user <id>, -m <model>, --tools bash,read
"""
import getpass
import glob
import json
import os
import subprocess
import sys

from . import calendar, home, mcp, provider, recall


def need_home():
    cfg = home.load_cfg()
    if not cfg:
        raise SystemExit(f"no home at {home.HOME}: run `pos init` (or `pos demo` to try it with synthetic patients)")
    return cfg


def take(args, flag, has_value=True):
    if flag not in args:
        return None
    i = args.index(flag)
    val = args[i + 1] if has_value else True
    del args[i:i + 2 if has_value else i + 1]
    return val


def make_agent(cfg, session=None, user=None, on_event=None, tool_names=None):
    from .agent import Agent
    if user:
        os.environ["POS_USER"] = user
    return Agent(cfg, session=session, user=user, on_event=on_event, tool_names=tool_names)


def printer(e):
    if e["type"] == "tool":
        print(f"\033[2m· {e['name']}: {e['summary']}\033[0m", file=sys.stderr)


def last_session():
    files = sorted(glob.glob(os.path.join(home.SESSIONS, "*.jsonl")), key=os.path.getmtime)
    return os.path.basename(files[-1])[:-6] if files else None


def chat(agent):
    print(f"practiceOS · {agent.cfg.get('practice') or 'practice'} · session {agent.sid} · /new /cost /exit")
    while True:
        try:
            line = input("\n› ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if line in ("/exit", "/quit"):
            return
        if line == "/new":
            agent = make_agent(agent.cfg, user=agent.user, on_event=printer)
            print(f"new session {agent.sid}")
            continue
        if line == "/cost":
            print(json.dumps(agent.usage))
            continue
        if line:
            print("\n" + agent.turn(line))


def json_mode(cfg, session, user, tool_names):
    agents = {}
    emit = lambda e: print(json.dumps(e), flush=True)  # noqa: E731
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except ValueError:
            emit({"type": "error", "text": "not JSON"})
            continue
        who = req.get("user", user)
        if who not in agents:
            agents[who] = make_agent(cfg, session=req.get("session", session), user=who, on_event=emit,
                                     tool_names=tool_names)
        try:
            agents[who].turn(req["prompt"])
        except Exception as e:
            emit({"type": "error", "text": f"{type(e).__name__}: {e}"})


def secret(folder, name):
    folder = folder.rstrip("/")
    f = (home.path("connectors", f"{os.path.basename(folder)}.env") if folder.startswith("connectors/")
         else home.path(folder, ".env"))
    os.makedirs(os.path.dirname(f), exist_ok=True)
    value = getpass.getpass(f"{name} (not shown): ")
    lines = [ln for ln in (open(f).read().splitlines() if os.path.exists(f) else []) if not ln.startswith(name + "=")]
    with open(f, "w") as fh:
        fh.write("\n".join(lines + [f"{name}={value}"]) + "\n")
    os.chmod(f, 0o600)
    print(f"stored {name} in {os.path.relpath(f, home.HOME)}")


def list_secrets():
    for f in sorted(glob.glob(home.path("skills", "*", ".env")) + glob.glob(home.path("connectors", "*.env"))):
        names = [ln.split("=", 1)[0] for ln in open(f) if "=" in ln and not ln.startswith("#")]
        print(f"{os.path.relpath(f, home.HOME)}: {', '.join(names)}")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help", "help"):
        return print(__doc__)
    session, user = take(args, "--session"), take(args, "--user")
    model, tools_flag = take(args, "-m"), take(args, "--tools")
    cont, as_json = take(args, "-c", False), take(args, "--json", False)
    tool_names = tools_flag.split(",") if tools_flag else None
    cmd = args[0] if args else None

    if cmd == "init":
        pack = take(args, "--pack")
        if pack is None:
            ps = home.packs()
            print("Starter packs (or none: practiceOS learns your jobs by watching):")
            for k, v in ps.items():
                print(f"  {k:10} {v.get('about', '')}")
            pack = input(f"Pack [{'/'.join(ps)}/none]: ").strip() or "none"
        pack = None if pack == "none" else pack
        practice = input("Practice or firm name: ").strip()
        owner = input("Owner (the physician or clinician): ").strip()
        npi = input("NPI (optional): ").strip()
        home.init(practice, owner, npi, pack)
        return print(f"home made at {home.HOME}.\nNext: `pos desktop install` to run it on this computer, install the "
                     "watcher, and keep working: it will offer to learn the jobs you repeat (`pos discover`).")
    if cmd == "demo":
        from . import demo
        if take(args, "--pack") == "therapy":
            return print(demo.seed_therapy())
        return print(demo.seed())
    if cmd == "visits":
        from . import visits
        sub = args[1] if len(args) > 1 else "check"
        if sub == "check":
            r = visits.check()
            print(f"{r['passed']}/{r['cases']} recorded decisions still come out the same with today's rules")
            for f in r["failed"]:
                print(f"  {f['inputs']}: wanted {f['want']}, now {f['got']}")
            raise SystemExit(0 if r["passed"] == r["cases"] else 1)
        if sub == "pool":
            return print(json.dumps(visits.pool(), indent=1))
        if sub == "key":
            return print(visits.settings()["key"])
        if sub == "demo":
            visits.seed_demo()
            return print("today's demo schedule is ready")
        raise SystemExit("pos visits check | pool | key | demo")
    if cmd == "home":
        return print(home.HOME)
    if cmd == "desktop":
        from . import desktop
        raise SystemExit(desktop.main(args[1:]))
    if cmd == "watch":
        from . import watch_desktop
        raise SystemExit(watch_desktop.main(args[1:]))
    if cmd == "inbox":  # work waiting: every file under inbox/ but the watchers' and what staff filed away
        skip = ("observed", "done", "other", "fax")
        for root, dirs, files in os.walk(home.path("inbox")):
            dirs[:] = sorted(d for d in dirs if d not in skip)
            for f in sorted(files):
                print(os.path.relpath(os.path.join(root, f), home.HOME))
        return
    if cmd == "discover":
        from . import discover
        return discover.main(args[1:])
    if cmd in ("doctor", "backup", "restore", "scheduler"):
        from . import ops
        raise SystemExit(ops.main(args))
    if cmd == "host":
        from . import host
        return host.main(args[1:])
    if cmd == "recall":
        return print(recall.search(args[1:]))

    cfg = need_home()
    if model:
        cfg["model"] = model
    if cmd == "serve":
        from .serve import serve
        host = take(args, "--host") or "127.0.0.1"
        return serve(int(args[1]) if len(args) > 1 else 8740, host)
    if cmd == "calendar":
        if args[1:2] == ["run"]:
            only = args[2] if len(args) > 2 else None
            out = calendar.run_due(lambda: make_agent(cfg, user="calendar"), only=only)
            return print(out) if out else None
        return print(calendar.show())
    if cmd == "git":
        if not os.path.isdir(home.path(".git")):
            subprocess.run(["git", "-C", home.HOME, "init", "-q"], check=True)
        from .agent import commit
        commit("init")
        return print(f"{home.HOME} is a git repo; records/ and inbox/ are ignored. `git -C {home.HOME} log --stat`")
    if cmd == "mcp":
        try:
            if len(args) == 1:
                return print("\n".join(home.servers()) or "no servers in mcp.json")
            if len(args) == 2:
                return print(mcp.tools(args[1]))
            if len(args) == 3:
                return print(mcp.schema(args[1], args[2]))
            return print(mcp.call(args[1], args[2], json.loads(args[3])))
        finally:
            mcp.close_all()
    if cmd == "secret":
        return secret(args[1], args[2]) if len(args) == 3 else list_secrets()
    if cmd == "observe":
        from . import observe
        if args[1:2] == ["import"]:
            return print(observe.import_har(args[2], args[3] if len(args) > 3 else None))
        if args[1:2] == ["--new"]:
            out = observe.new_since_last()
            return print(out) if out else None
        return print(observe.summary())
    if cmd == "specs":
        from . import specs
        sub = args[1] if len(args) > 1 else "run"
        if sub == "approve":
            return specs.approve(args[2])
        if sub == "gate":
            ok, why = specs.gate(args[2])
            print(("open: " if ok else "closed: ") + why)
            raise SystemExit(0 if ok else 1)
        target = args[2] if sub == "run" and len(args) > 2 else (sub if sub != "run" else None)
        results = specs.run(target)
        print(specs.report(results))
        raise SystemExit(1 if any(r["failed"] for r in results) else 0)
    if cmd == "isolate":
        from . import trust
        return print(trust.isolate(args[1] if len(args) > 1 else "pos-agent"))
    if cmd == "jobs":
        from . import ladder
        if len(args) == 3 and args[1] in ("accept", "dismiss"):
            if not sys.stdin.isatty():
                raise SystemExit("a person accepts a new job: at a terminal, or the Jobs screen of the web app")
            from . import discover
            who = os.environ.get("POS_USER") or getpass.getuser()
            if args[1] == "dismiss":
                discover.dismiss(args[2], who)
                return print(f"dismissed {args[2]}")
            return print(json.dumps(discover.accept(args[2], who), indent=1))
        if len(args) == 3:
            if not sys.stdin.isatty():
                raise SystemExit("moving a job needs the physician: at a terminal, or the Jobs screen of the web app")
            ladder.set_stage(args[1], args[2], os.environ.get("POS_USER") or getpass.getuser())
        return print(ladder.summary())
    if cmd == "staff":
        from . import staff
        if args[1:2] == ["add"]:
            role = take(args, "--role") or "staff"
            token = staff.add(args[2], args[3] if len(args) > 3 else args[2], role)
            return print(f"login link for {args[2]} ({role}), shown once:\n{staff.link(token)}")
        if args[1:2] == ["remove"]:
            staff.remove(args[2])
            return print(f"removed {args[2]}")
        return print("\n".join(f"{k:16} {v['role']:10} {v['name']}" for k, v in staff.people().items()) or "nobody yet")
    if cmd == "corrections":
        from . import ladder
        recs = ladder.items("corrections")
        if "--new" in args:
            mark = os.path.join(home.RECORDS, ".corrections-seen")
            seen = set(open(mark).read().split()) if os.path.exists(mark) else set()
            recs = [r for r in recs if r["id"] not in seen]
            with open(mark, "a") as f:
                f.write("".join(r["id"] + "\n" for r in recs))
        for r in recs:
            print(json.dumps({k: r.get(k) for k in ("job", "stage", "at", "by", "summary", "note", "detail")}))
        return
    if cmd == "evals":
        from . import evals
        sub = args[1] if len(args) > 1 else "report"
        if sub == "approve":
            if not sys.stdin.isatty():
                raise SystemExit("approving an eval case needs a person: at a terminal, or the Tests screen")
            evals.approve_case(args[2], os.environ.get("POS_USER") or getpass.getuser())
            return print(f"approved {args[2]}")
        if sub == "baseline":
            b = evals.baseline(set_from_latest=True)
            return print(f"baseline: the run of {b['at']} ({len(b['cases'])} cases, model {b['model']})")
        if sub == "report":
            last = evals.latest()
            return print(evals.report(last) if last else "no eval runs yet: `pos evals run`")
        only = bool(take(args, "--regressions", False))
        trials = int(take(args, "-n") or 3)
        target = args[2] if len(args) > 2 else None
        res = evals.run(target, trials, model)
        if res is None:
            return print("no eval cases in evals/")
        text = evals.report(res, only_regressions=only)
        if text:
            print(text)
        raise SystemExit(1 if any(c["pass_rate"] < 1 for c in res["cases"].values()) and not only else 0)
    if cmd == "audit":
        n = int(args[1]) if len(args) > 1 else 20
        f = os.path.join(home.RECORDS, "audit.jsonl")
        return print("".join(open(f).readlines()[-n:]).rstrip() if os.path.exists(f) else "no audit entries yet")

    if cont:
        session = last_session()
    try:
        if as_json:
            return json_mode(cfg, session, user, tool_names)
        agent = make_agent(cfg, session=session, user=user, on_event=printer, tool_names=tool_names)
        if args:
            prompt = " ".join(args)
            if not sys.stdin.isatty():
                prompt += "\n\n" + sys.stdin.read()
            print(agent.turn(prompt))
        else:
            chat(agent)
    except provider.ModelError as e:
        raise SystemExit(f"model error: {e}")
    finally:
        mcp.close_all()


if __name__ == "__main__":
    main()
