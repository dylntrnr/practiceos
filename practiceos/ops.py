"""Operations: health checks, encrypted backups, restores, and a scheduler for machines without cron.

Standard library only. Every function takes the home's path; `home=None` means $POS_HOME or ~/.practiceos.

    doctor(home=None, url=None, backup_dir=None) -> list[tuple[str, bool, str]]
        Every check as (check, ok, fix). `fix` is a plain-English next step when ok is False ("" when ok).
        `url` is the server's public address (e.g. https://pos.example.com); when given, GET <url>/healthz
        must answer. `backup_dir` defaults to backup_dir_for(home). Nothing secret is ever put in the result.
        Checks: Python >= 3.10; the home; config.json readable; baa or demo; the model key (env or any
        connectors/*.env, skills/*/.env; presence only); records/ and inbox/ mode 700 (770 allowed once
        `agent_user` is set, as `pos isolate` leaves them); .gitignore covers records/ inbox/ .env; git; the
        server; the scheduler (records/calendar.json, records/.scheduler-ok or records/cron.log changed in the
        last 10 minutes); > 1 GB free; a backup under 26 hours old; and, with `agent_user`, that the user exists
        and cannot write records/server/.

    report(results) -> str
        The results as lines for a terminal: "ok   check" / "FIX  check: fix". The CLI can print this and
        exit 1 when any check failed.

    backup(home=None, dest_dir=None, passphrase=None, keep=14, allow_plain=False) -> str
        Writes the whole home, records/ and inbox/ included, to
        <dest_dir>/practiceos-<YYYYmmdd-HHMMSS>.tar.gz.enc (openssl enc -aes-256-cbc -pbkdf2), mode 600, and
        returns its path. passphrase=None falls back to $POS_BACKUP_PASSPHRASE. With no passphrase, or no
        openssl, it refuses (SystemExit, with the fix) unless allow_plain=True, which writes a plain .tar.gz.
        Keeps the newest `keep` backups in dest_dir and deletes older ones. dest_dir defaults to
        backup_dir_for(home); a dest_dir inside the home is left out of the archive.

    restore(archive, target, passphrase=None) -> str
        Unpacks a backup into `target`, which must be empty or not exist yet. Encrypted archives are recognised
        by their header and need the passphrase (or $POS_BACKUP_PASSPHRASE). On any failure (a wrong
        passphrase, a damaged file) the target is emptied again and SystemExit says why. Returns target.

    scheduler_loop(home=None, interval=60, backup_dir=None, max_running=3, once=False)
        Forever: once a minute runs `python3 -m practiceos calendar run` with POS_HOME=home, logging to
        records/scheduler.log (rotated at 5 MB) and touching records/.scheduler-ok after each clean run (what
        doctor's scheduler check reads, with records/calendar.json). At most `max_running` runs overlap. For containers, where there is no cron. When backup_dir (or
        $POS_BACKUPS) is set, it also makes a backup whenever the newest is more than 24 hours old, using
        $POS_BACKUP_PASSPHRASE ($POS_BACKUP_ALLOW_PLAIN=1 permits a plain one). once=True runs one tick, for tests.

    backup_dir_for(home=None) -> str
        $POS_BACKUPS, else config.json's "backup_dir", else <parent of home>/practiceos-backups.

    main(argv) -> int
        What `pos doctor` / `pos backup` can call. `--url` defaults to $POS_PUBLIC_URL.
        `python3 -m practiceos.ops doctor [--url URL] | backup [dest] [--plain] | restore <archive> <target>
        | scheduler`. The passphrase comes from $POS_BACKUP_PASSPHRASE, or is asked for at a terminal.
"""
import datetime
import getpass
import glob
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request

MAGIC = b"Salted__"  # what `openssl enc` puts at the start of every salted file
MIN_FREE = 1 << 30
SCHEDULER_STALE = 10 * 60
BACKUP_STALE = 26 * 3600
LOG_MAX = 5 << 20
PREFIX = "practiceos-"
HEARTBEAT = ".scheduler-ok"  # in records/, written by scheduler_loop after each calendar run that exits 0


def home_dir(home=None):
    return os.path.abspath(os.path.expanduser(home or os.environ.get("POS_HOME", "~/.practiceos")))


def _cfg(home):
    try:
        with open(os.path.join(home, "config.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _env_file(p):
    out = {}
    try:
        with open(p) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def backup_dir_for(home=None):
    home = home_dir(home)
    return os.path.abspath(os.path.expanduser(
        os.environ.get("POS_BACKUPS") or (_cfg(home) or {}).get("backup_dir")
        or os.path.join(os.path.dirname(home), "practiceos-backups")))


def _backups(dest_dir):
    files = [p for p in glob.glob(os.path.join(dest_dir, PREFIX + "*.tar.gz*")) if not p.endswith(".part")]
    return sorted(files, key=os.path.getmtime)


def _ago(seconds):
    if seconds < 120:
        return f"{int(seconds)} seconds"
    if seconds < 7200:
        return f"{int(seconds // 60)} minutes"
    if seconds < 172800:
        return f"{int(seconds // 3600)} hours"
    return f"{int(seconds // 86400)} days"


# ---------- doctor ----------

def _ignored(lines, name, is_dir):
    """Whether .gitignore lines cover a top-level `name` (a simple reading of gitignore, enough for this check)."""
    import fnmatch
    hit = False
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        neg = line.startswith("!")
        pat = line[1:] if neg else line
        if pat.endswith("/") and not is_dir:
            continue
        pat = pat.rstrip("/").lstrip("/")
        pat = pat[3:] if pat.startswith("**/") else pat
        if fnmatch.fnmatch(name, pat):
            hit = not neg
    return hit


def doctor(home=None, url=None, backup_dir=None):
    home = home_dir(home)
    out = []

    def check(name, ok, fix):
        out.append((name, bool(ok), "" if ok else fix))

    v = sys.version_info
    check(f"Python {v.major}.{v.minor} (3.10 or newer)", v >= (3, 10),
          "Install Python 3.10 or newer (python.org, or your system's package manager), then reinstall practiceOS.")

    exists = os.path.isfile(os.path.join(home, "config.json"))
    check(f"home at {home}", exists,
          f"There is no practiceOS home at {home}. Run `pos init` (or `pos demo` to try it), or set POS_HOME "
          "to where your home is.")
    if not exists:
        return out
    cfg = _cfg(home)
    check("config.json is readable", cfg is not None,
          "config.json is not valid JSON. Restore it from git (`git -C <home> checkout config.json`) or a backup.")
    cfg = cfg or {}

    check("BAA signed, or demo mode", cfg.get("baa") is True or cfg.get("demo") is True,
          "The agent will not touch real patients until a BAA with your AI provider is signed. Sign it, then mark "
          "it on the Setup screen (AI model), or set \"baa\": true in config.json. For a trial, run `pos demo`.")

    provider = cfg.get("provider", "anthropic")
    names = {"anthropic": ["ANTHROPIC_API_KEY"], "openai": ["OPENAI_API_KEY"], "bridge": ["POS_BRIDGE"]}.get(
        provider, ["ANTHROPIC_API_KEY"])
    stored = _env_file(os.path.join(home, "connectors", "model.env"))
    for f in glob.glob(os.path.join(home, "connectors", "*.env")) + glob.glob(os.path.join(home, "skills", "*", ".env")):
        stored = {**_env_file(f), **stored}
    have = any(os.environ.get(n) or stored.get(n) for n in names)  # presence only: the value is never shown
    check(f"AI model key ({names[0]})", have,
          f"No {names[0]} found. Paste the key on the Setup screen (AI model), or run "
          f"`pos secret connectors/model {names[0]}`. Use a key from the account your BAA covers.")

    agent = cfg.get("agent_user")
    for d in ("records", "inbox"):
        p = os.path.join(home, d)
        if not os.path.isdir(p):
            check(f"{d}/ exists, mode 700", False, f"{d}/ is missing. Run `pos init` again; it never overwrites.")
            continue
        mode = os.stat(p).st_mode & 0o777
        # `pos isolate` gives the agent's user the server's group, so 770 is right there; never any "other" bits.
        want = (0o700, 0o770) if agent else (0o700,)
        check(f"{d}/ is private (mode {' or '.join(f'{w:o}' for w in want)}, now {mode:o})", mode in want,
              f"{d}/ holds patient data and must be readable only by practiceOS's own user. Run: chmod 700 {p}"
              + (" (or `pos isolate` again as root)" if agent else ""))

    try:
        with open(os.path.join(home, ".gitignore")) as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    missing = [n for n, d in (("records/", True), ("inbox/", True), (".env", False))
               if not _ignored(lines, n.rstrip("/"), d)]
    check(".gitignore keeps records/, inbox/ and .env out of git", not missing,
          f".gitignore does not cover {', '.join(missing)}. Add a line for each to {os.path.join(home, '.gitignore')} "
          "so patient data and keys never reach git.")

    check("git is installed", shutil.which("git"),
          "Install git (`apt install git`, or Xcode command line tools on a Mac). practiceOS records every change "
          "to skills and memory as a git commit you can undo.")

    if url:
        target = url.rstrip("/") + "/healthz"
        try:
            with urllib.request.urlopen(target, timeout=10) as r:
                ok, why = r.status == 200, f"HTTP {r.status}"
        except Exception as e:  # noqa: BLE001 - any failure is the answer
            ok, why = False, f"{type(e).__name__}: {e}"[:200]
        check(f"server answers at {url}", ok,
              f"{target} did not answer ({why}). Is the server running (`docker compose ps`, or `pos serve`)? "
              "Does the domain's DNS point at this server, and are ports 80 and 443 open?")

    rec = os.path.join(home, "records")
    # calendar.json changes only when an event was due, so the scheduler also leaves a heartbeat after each clean run.
    beats = [p for p in (os.path.join(rec, "calendar.json"), os.path.join(rec, HEARTBEAT),
                         os.path.join(rec, "cron.log")) if os.path.exists(p)]
    last = max((os.path.getmtime(p) for p in beats), default=0)
    age = time.time() - last
    check("scheduler ran in the last 10 minutes" + (f" (last {_ago(age)} ago)" if last else " (never)"),
          last and age < SCHEDULER_STALE,
          "Background work (faxes, tomorrow's insurance checks, follow-ups) is not running. With Docker: "
          "`docker compose up -d scheduler`, then `docker compose logs scheduler`. Without Docker: add "
          "`* * * * * pos calendar run >> ~/.practiceos/records/cron.log 2>&1` to `crontab -e`.")

    free = shutil.disk_usage(home).free
    check(f"disk space ({free / (1 << 30):.1f} GB free, need 1 GB)", free > MIN_FREE,
          "Less than 1 GB free. Delete old backups or logs, or give the server a bigger disk. A full disk stops "
          "faxes being saved.")

    bdir = os.path.abspath(os.path.expanduser(backup_dir)) if backup_dir else backup_dir_for(home)
    found = _backups(bdir) if os.path.isdir(bdir) else []
    if not found:
        check(f"backups in {bdir}", False,
              f"No backups in {bdir}. Make one now with `pos backup` (or `docker compose exec scheduler "
              "python3 -m practiceos.ops backup`), then copy backups off this server every day.")
    else:
        age = time.time() - os.path.getmtime(found[-1])
        check(f"newest backup is {_ago(age)} old (need under 26 hours)", age < BACKUP_STALE,
              f"The newest backup, {os.path.basename(found[-1])}, is too old. Check the scheduler's log "
              "(records/scheduler.log) for backup errors, and that POS_BACKUP_PASSPHRASE is set.")

    if agent:
        try:
            import pwd  # POSIX only; imported here so ops (and the scheduler) also load on Windows
            pw = pwd.getpwnam(agent)
        except (ImportError, KeyError):
            pw = None
        check(f"agent user '{agent}' exists", pw,
              f"config.json says the agent's commands run as '{agent}', but there is no such user. Create it "
              f"(`sudo useradd --system --no-create-home {agent}`) or remove \"agent_user\" from config.json.")
        srv = os.path.join(home, "records", "server")
        if pw and os.path.isdir(srv):
            bad = []
            for root, dirs, files in os.walk(srv):
                for n in [root] + [os.path.join(root, f) for f in files]:
                    st = os.stat(n)
                    if st.st_uid == pw.pw_uid or st.st_mode & 0o022:
                        bad.append(os.path.relpath(n, home))
                    elif n.endswith("staff.json") and st.st_mode & 0o077:
                        bad.append(os.path.relpath(n, home))
            check(f"records/server/ is the server's alone (the agent '{agent}' cannot change it)", not bad,
                  f"{', '.join(bad[:3])} can be changed by the agent's user, so it could approve its own work. "
                  "Run `pos isolate " + agent + "` as root (in Docker: `docker compose run --rm --user root "
                  "--cap-add CHOWN --cap-add FOWNER --cap-add FSETID --cap-add DAC_OVERRIDE practiceos pos isolate " + agent + "`).")
    return out


def report(results):
    return "\n".join(f"ok   {c}" if ok else f"FIX  {c}\n     {fix}" for c, ok, fix in results)


# ---------- backup and restore ----------

def _openssl():
    return shutil.which("openssl")


def _pass_fd(passphrase):
    """A pipe holding the passphrase, for openssl's `-pass fd:N`, so it never appears in argv or the environment."""
    r, w = os.pipe()
    data = passphrase.encode()
    if len(data) > 60000:
        raise SystemExit("that passphrase is too long")
    os.write(w, data + b"\n")
    os.close(w)
    return r


def backup(home=None, dest_dir=None, passphrase=None, keep=14, allow_plain=False):
    home = home_dir(home)
    if not os.path.isfile(os.path.join(home, "config.json")):
        raise SystemExit(f"no practiceOS home at {home}")
    dest_dir = os.path.abspath(os.path.expanduser(dest_dir)) if dest_dir else backup_dir_for(home)
    passphrase = passphrase if passphrase is not None else os.environ.get("POS_BACKUP_PASSPHRASE") or None
    encrypt = bool(passphrase and _openssl())
    if not encrypt and not allow_plain:
        why = ("openssl is not installed" if passphrase else "no passphrase was given (set POS_BACKUP_PASSPHRASE)")
        raise SystemExit(f"refusing to write an unencrypted backup of patient records: {why}. "
                         "Install openssl and give a passphrase, or pass allow_plain=True (--plain) only if the "
                         "backup goes straight to an encrypted disk.")
    os.makedirs(dest_dir, mode=0o700, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    final = os.path.join(dest_dir, f"{PREFIX}{stamp}.tar.gz" + (".enc" if encrypt else ""))
    n = 1
    while os.path.exists(final):
        n += 1
        final = os.path.join(dest_dir, f"{PREFIX}{stamp}-{n}.tar.gz" + (".enc" if encrypt else ""))
    part = final + ".part"
    skip = dest_dir + os.sep

    def keep_out(ti):
        # A backup folder inside the home is not backed up into itself.
        full = os.path.normpath(os.path.join(home, ti.name))
        return None if (full + os.sep).startswith(skip) else ti

    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            if encrypt:
                rfd = _pass_fd(passphrase)
                proc = subprocess.Popen([_openssl(), "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt",
                                         "-pass", f"fd:{rfd}"], stdin=subprocess.PIPE, stdout=out,
                                        stderr=subprocess.PIPE, pass_fds=(rfd,))
                os.close(rfd)
                try:
                    with tarfile.open(fileobj=proc.stdin, mode="w|gz") as tar:
                        tar.add(home, arcname=".", filter=keep_out)
                finally:
                    proc.stdin.close()
                    err = proc.stderr.read().decode(errors="replace").strip()
                    if proc.wait() != 0:
                        raise SystemExit(f"openssl failed: {err}")
            else:
                with tarfile.open(fileobj=out, mode="w:gz") as tar:
                    tar.add(home, arcname=".", filter=keep_out)
        os.replace(part, final)
    except BaseException:
        if os.path.exists(part):
            os.remove(part)
        raise
    for old in _backups(dest_dir)[:-keep] if keep and keep > 0 else []:
        os.remove(old)
    return final


def _empty(path):
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        else:
            os.remove(p)


def restore(archive, target, passphrase=None):
    archive, target = os.path.abspath(archive), os.path.abspath(os.path.expanduser(target))
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise SystemExit(f"{target} is not empty. Restore only into an empty folder, then move it into place.")
    with open(archive, "rb") as f:
        encrypted = f.read(len(MAGIC)) == MAGIC
    passphrase = passphrase if passphrase is not None else os.environ.get("POS_BACKUP_PASSPHRASE") or None
    if encrypted and not passphrase:
        raise SystemExit("this backup is encrypted: give its passphrase (POS_BACKUP_PASSPHRASE)")
    if encrypted and not _openssl():
        raise SystemExit("this backup is encrypted and openssl is not installed")
    os.makedirs(target, mode=0o700, exist_ok=True)
    kw = {"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}  # keeps modes; refuses paths outside target
    try:
        if encrypted:
            rfd = _pass_fd(passphrase)
            proc = subprocess.Popen([_openssl(), "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000",
                                     "-pass", f"fd:{rfd}", "-in", archive], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, pass_fds=(rfd,))
            os.close(rfd)
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|gz") as tar:
                    tar.extractall(target, **kw)
            finally:
                proc.stdout.close()
                err = proc.stderr.read().decode(errors="replace").strip()
                code = proc.wait()
            if code != 0:
                raise SystemExit(f"could not decrypt: {err or 'openssl failed'}")
        else:
            with tarfile.open(archive, "r:gz") as tar:
                tar.extractall(target, **kw)
    except SystemExit:
        _empty(target)
        raise
    except (tarfile.TarError, OSError, EOFError) as e:
        _empty(target)
        raise SystemExit(f"could not restore {archive}: wrong passphrase or a damaged file ({type(e).__name__}: {e})")
    for d in ("records", "inbox"):
        p = os.path.join(target, d)
        if os.path.isdir(p):
            os.chmod(p, 0o700)
    return target


# ---------- scheduler ----------

def _log(home, text, lock=threading.Lock()):
    rec = os.path.join(home, "records")
    os.makedirs(rec, mode=0o700, exist_ok=True)
    p = os.path.join(rec, "scheduler.log")
    with lock:
        try:
            if os.path.getsize(p) > LOG_MAX:
                os.replace(p, p + ".1")
        except OSError:
            pass
        with open(p, "a") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {text.rstrip()}\n")


def _calendar(home):
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # works installed or from a checkout
    env = {**os.environ, "POS_HOME": home,
           "PYTHONPATH": os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")]))}
    try:
        p = subprocess.run([sys.executable, "-m", "practiceos", "calendar", "run"], env=env, cwd=home,
                           capture_output=True, text=True, timeout=3 * 3600)
        out = (p.stdout + p.stderr).strip()
        _log(home, f"calendar run: exit {p.returncode}" + (f"\n{out}" if out else ""))
        if p.returncode == 0:  # what doctor reads: the last time a calendar run finished cleanly
            with open(os.path.join(home, "records", HEARTBEAT), "w") as f:
                f.write(datetime.datetime.now().isoformat(timespec="seconds") + "\n")
    except subprocess.TimeoutExpired:
        _log(home, "calendar run: stopped after 3 hours")
    except Exception as e:  # noqa: BLE001 - the loop must never die
        _log(home, f"calendar run: {type(e).__name__}: {e}")


def _maybe_backup(home, backup_dir):
    try:
        found = _backups(backup_dir) if os.path.isdir(backup_dir) else []
        if found and time.time() - os.path.getmtime(found[-1]) < 24 * 3600:
            return
        path = backup(home, backup_dir, allow_plain=os.environ.get("POS_BACKUP_ALLOW_PLAIN") == "1")
        _log(home, f"backup: wrote {path}")
    except BaseException as e:  # noqa: BLE001 - SystemExit included: log it, keep scheduling
        _log(home, f"backup FAILED: {e}")


def scheduler_loop(home=None, interval=60, backup_dir=None, max_running=3, once=False):
    home = home_dir(home)
    backup_dir = backup_dir or os.environ.get("POS_BACKUPS")
    running = []
    _log(home, f"scheduler started for {home}" + (f", daily backups to {backup_dir}" if backup_dir else ""))
    while True:
        running = [t for t in running if t.is_alive()]
        if not os.path.isfile(os.path.join(home, "config.json")):
            _log(home, "no config.json yet: waiting for `pos init`")
        elif len(running) >= max_running:
            _log(home, f"{len(running)} calendar runs still going: skipped this minute")
        else:
            t = threading.Thread(target=_calendar, args=(home,), daemon=True)
            t.start()
            running.append(t)
        if backup_dir and not any(t.name == "backup" and t.is_alive() for t in threading.enumerate()):
            threading.Thread(target=_maybe_backup, args=(home, backup_dir), name="backup", daemon=True).start()
        if once:
            for t in threading.enumerate():
                if t is not threading.current_thread() and t.daemon:
                    t.join()
            return
        time.sleep(interval - time.time() % interval)


# ---------- command line ----------

def _passphrase(confirm):
    p = os.environ.get("POS_BACKUP_PASSPHRASE")
    if p or not sys.stdin.isatty():
        return p
    p = getpass.getpass("Backup passphrase: ")
    if confirm and p != getpass.getpass("Again: "):
        raise SystemExit("the passphrases differ")
    return p


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args.pop(0) if args else "doctor"
    if cmd == "doctor":
        url = args[args.index("--url") + 1] if "--url" in args else os.environ.get("POS_PUBLIC_URL")
        res = doctor(url=url)
        print(report(res))
        return 0 if all(ok for _, ok, _ in res) else 1
    if cmd == "backup":
        plain = "--plain" in args
        rest = [a for a in args if a != "--plain"]
        print(backup(dest_dir=rest[0] if rest else None, passphrase=None if plain else _passphrase(True),
                     allow_plain=plain))
        return 0
    if cmd == "restore" and len(args) == 2:
        with open(args[0], "rb") as f:
            enc = f.read(len(MAGIC)) == MAGIC
        print("restored into " + restore(args[0], args[1], _passphrase(False) if enc else None))
        return 0
    if cmd == "scheduler":
        scheduler_loop()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
