"""practiceOS as a desktop app: it runs quietly in the background on the professional's own computer.

    install(home=None, practice=None, owner=None) -> dict
        Makes the home if needed (asks the practice and owner names at a terminal when they are not given),
        makes a local owner login (role physician) and saves its token in records/server/desktop-owner.token
        (mode 600), sets the server (`pos serve 8740`, on 127.0.0.1) and the scheduler (ops.scheduler_loop)
        to start at login and starts them now, and makes an app launcher that opens the web app logged in.
            macOS    two LaunchAgents in ~/Library/LaunchAgents, and ~/Applications/practiceOS.app
            Windows  two Task Scheduler tasks at logon (no console window: pythonw.exe), or, where Task
                     Scheduler refuses, the HKCU Run key; and practiceOS.url in the Start Menu
            Linux    two systemd --user units, or XDG autostart entries where there is no user systemd;
                     and practiceos.desktop in ~/.local/share/applications
        Never needs admin rights. Running it again repairs what is there and keeps the same login.
    uninstall(home=None) -> str      removes all of the above and stops both; the home's data stays
    status(home=None) -> dict        is the server answering (GET /healthz), did the scheduler run lately
                                     (records/.scheduler-ok), which start-at-login entries exist
    open_app(home=None) -> str       opens http://127.0.0.1:8740/?t=<owner token> in the browser,
                                     starting the server first if it is not answering
    main(args)                       `pos desktop install|uninstall|status|open`, also
                                     `python3 -m practiceos.desktop ...`

Both background programs start through `python3 -m practiceos.desktop run server|scheduler`, which records its
pid in records/desktop-<role>.pid (so uninstall can stop it however it was started) and then runs exactly
`pos serve 8740` or `ops.scheduler_loop()`. Everything stays on this computer; only model calls go out.
Standard library only.
"""
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser

PORT = 8740
HOST = "127.0.0.1"
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the folder that holds practiceos/
ROLES = ("server", "scheduler")
TOKEN = ("records", "server", "desktop-owner.token")
OWNER_ID = "owner"
APP_NAME = "practiceOS"
MAC_LABEL = {"server": "com.practiceos.server", "scheduler": "com.practiceos.scheduler"}
LINUX_UNIT = {"server": "practiceos-server.service", "scheduler": "practiceos-scheduler.service"}
WIN_TASK = {"server": "practiceOS Server", "scheduler": "practiceOS Scheduler"}
ABOUT = {"server": "practiceOS web app on http://127.0.0.1:8740 (this computer only)",
         "scheduler": "practiceOS background work: faxes, insurance checks, follow-ups"}
TR_MAX = 261  # Task Scheduler's limit on a task's command line


# ---------- small helpers ----------

def _home(home=None):
    return os.path.abspath(os.path.expanduser(home or os.environ.get("POS_HOME") or "~/.practiceos"))


def _os():
    return "mac" if sys.platform == "darwin" else "windows" if sys.platform.startswith("win") else "linux"


def _user_home():
    return os.path.expanduser("~")


def _run(cmd, **kw):
    """Run a command, never raising: the CompletedProcess (returncode 127 when the program is missing)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 127, "", f"{type(e).__name__}: {e}")


def _write(path, text, mode=0o644, newline=None, encoding="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    if isinstance(text, bytes):
        with open(tmp, "wb") as f:
            f.write(text)
    else:
        with open(tmp, "w", newline=newline, encoding=encoding) as f:
            f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return path


def _remove(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            import shutil
            shutil.rmtree(path)
        else:
            os.remove(path)
        return True
    except FileNotFoundError:
        return False


def _python(windowed=False):
    exe = sys.executable
    if windowed:
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        return w if os.path.exists(w) else exe
    return exe


def _env(home, python):
    """What the background programs need: launchd and systemd start them with almost no PATH, and the agent's
    shell must find this same Python (not an older system one) as `python3`."""
    path = ":".join(dict.fromkeys([os.path.dirname(python), "/usr/local/bin", "/opt/homebrew/bin",
                                   "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))
    return {"POS_HOME": home, "PYTHONPATH": SRC, "PATH": path, "PYTHONUNBUFFERED": "1"}


def _argv(role, python):
    return [python, "-m", "practiceos.desktop", "run", role]


def token_file(home=None):
    return os.path.join(_home(home), *TOKEN)


def read_token(home=None):
    try:
        with open(token_file(home)) as f:
            return f.read().strip() or None
    except OSError:
        return None


def url(home=None, token=None):
    token = token or read_token(home)
    return f"http://{HOST}:{PORT}/" + (f"?t={token}" if token else "")


def healthy(timeout=2):
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/healthz", timeout=timeout) as r:
            return r.status == 200 and json.loads(r.read() or b"{}").get("ok") is True
    except Exception:  # noqa: BLE001 - any failure means "not answering"
        return False


def _wait(seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if healthy():
            return True
        time.sleep(0.5)
    return healthy()


# ---------- the home and the owner's login ----------

SETUP = r"""
import json, os, sys
from practiceos import home, staff
practice, owner, tokfile, owner_id = sys.argv[1:5]
cfg = home.load_cfg() or home.init(practice, owner, pack=os.environ.get("PRACTICEOS_PACK") or "clinic")
tok = None
try:
    tok = open(tokfile).read().strip()
except OSError:
    pass
if not (tok and staff.check(tok)):
    tok = staff.add(owner_id, cfg.get("owner") or owner or "Owner", "physician")
    os.makedirs(os.path.dirname(tokfile), exist_ok=True)
    fd = os.open(tokfile + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok + "\n")
    os.chmod(tokfile + ".tmp", 0o600)
    os.replace(tokfile + ".tmp", tokfile)
os.chmod(tokfile, 0o600)
print(json.dumps({"practice": cfg.get("practice"), "owner": cfg.get("owner")}))
"""


def _ask(prompt):
    if not sys.stdin or not sys.stdin.isatty():
        return ""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def setup_home(home, practice=None, owner=None):
    """Make the home (if new) and the owner's login, in a child Python so that POS_HOME is this home even when
    practiceOS's modules were already loaded for another one."""
    if not os.path.isfile(os.path.join(home, "config.json")):
        practice = practice or os.environ.get("PRACTICEOS_PRACTICE") or _ask("Practice name: ")
        owner = owner or os.environ.get("PRACTICEOS_OWNER") or _ask("Your name (the owner): ")
        kind = os.environ.get("PRACTICEOS_PACK") or _ask("Medical practice or therapy practice? [medical/therapy]: ")
        os.environ["PRACTICEOS_PACK"] = "therapy" if kind.strip().lower().startswith("t") else "clinic"
        if not practice or not owner:
            raise SystemExit("practiceOS needs the practice name and the owner's name: "
                             "install --practice \"Smith Eye Care\" --owner \"Dr. Jane Smith\"")
    env = {**os.environ, "POS_HOME": home,
           "PYTHONPATH": os.pathsep.join(filter(None, [SRC, os.environ.get("PYTHONPATH")]))}
    p = subprocess.run([sys.executable, "-c", SETUP, practice or "", owner or "", token_file(home), OWNER_ID],
                       env=env, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"could not set up the home at {home}:\n{(p.stderr or p.stdout).strip()}")
    return json.loads(p.stdout.strip().splitlines()[-1])


# ---------- what start-at-login runs ----------

def _pidfile(home, role):
    return os.path.join(home, "records", f"desktop-{role}.pid")


def run(role, home=None):
    """What start-at-login runs: note the pid, then `pos serve 8740` or the scheduler loop, in the foreground."""
    if role not in ROLES:
        raise SystemExit(f"run what? {' or '.join(ROLES)}")
    home = _home(home)
    os.environ["POS_HOME"] = home  # before practiceos.home is imported: it reads POS_HOME once
    os.makedirs(os.path.join(home, "records"), exist_ok=True)
    if sys.stdout is None or sys.stderr is None:  # pythonw.exe on Windows has no console: log to a file
        log = open(os.path.join(home, "records", f"desktop-{role}.log"), "a", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    pf = _pidfile(home, role)
    with open(pf, "w") as f:
        f.write(str(os.getpid()))
    try:
        if role == "server":
            from . import cli
            cli.main(["serve", str(PORT)])  # `pos serve 8740`: listens on 127.0.0.1 only
        else:
            from . import ops
            ops.scheduler_loop(home)
    finally:
        try:
            with open(pf) as f:
                if f.read().strip() == str(os.getpid()):
                    os.remove(pf)
        except OSError:
            pass


def _ours(pid):
    """Is this pid still one of our background programs (not a reused pid)?"""
    if _os() == "linux":
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return b"practiceos.desktop\0run\0" in f.read()
        except OSError:
            return False
    if _os() == "mac":
        return "practiceos.desktop run" in _run(["ps", "-p", str(pid), "-o", "command="]).stdout
    return "python" in _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]).stdout.lower()


def _stop_pids(home, roles=ROLES):
    stopped = []
    for role in roles:
        pf = _pidfile(home, role)
        try:
            pid = int(open(pf).read().strip())
        except (OSError, ValueError):
            continue
        if pid != os.getpid() and _ours(pid):
            try:
                os.kill(pid, signal.SIGTERM)
                stopped.append(role)
            except OSError:
                pass
        _remove(pf)
    return stopped


def _spawn(home, role, python):
    """Start a background program now, detached from this process (for the fallbacks without a service manager)."""
    env = {**os.environ, "POS_HOME": home, "PYTHONPATH": SRC, "PYTHONUNBUFFERED": "1",
           "PATH": os.path.dirname(python) + os.pathsep + os.environ.get("PATH", "")}
    os.makedirs(os.path.join(home, "records"), exist_ok=True)
    log = open(os.path.join(home, "records", f"desktop-{role}.log"), "ab")
    kw = {"cwd": home, "env": env, "stdin": subprocess.DEVNULL, "stdout": log, "stderr": log}
    if _os() == "windows":
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    else:
        kw["start_new_session"] = True
    with log:
        subprocess.Popen(_argv(role, python), **kw)


# ---------- macOS ----------

def mac_paths():
    h = _user_home()
    return {"server": os.path.join(h, "Library", "LaunchAgents", MAC_LABEL["server"] + ".plist"),
            "scheduler": os.path.join(h, "Library", "LaunchAgents", MAC_LABEL["scheduler"] + ".plist"),
            "app": os.path.join(h, "Applications", APP_NAME + ".app")}


def mac_plist(role, home, python):
    log = os.path.join(home, "records", f"desktop-{role}.log")
    return {"Label": MAC_LABEL[role], "ProgramArguments": _argv(role, python),
            "EnvironmentVariables": _env(home, python), "WorkingDirectory": home,
            "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 10,
            "StandardOutPath": log, "StandardErrorPath": log}


def mac_app_script(home):
    q = shlex.quote
    return f"""#!/bin/sh
# practiceOS: opens the local web app, logged in as the owner. Made by `pos desktop install`.
TOKEN_FILE={q(token_file(home))}
URL='http://{HOST}:{PORT}/'
if ! /usr/bin/curl -fsS -m 2 "${{URL}}healthz" >/dev/null 2>&1; then
  /bin/launchctl kickstart "gui/$(/usr/bin/id -u)/{MAC_LABEL['server']}" >/dev/null 2>&1
  i=0
  while [ "$i" -lt 40 ] && ! /usr/bin/curl -fsS -m 2 "${{URL}}healthz" >/dev/null 2>&1; do
    sleep 0.5
    i=$((i + 1))
  done
fi
TOKEN=$(/bin/cat "$TOKEN_FILE" 2>/dev/null)
exec /usr/bin/open "${{URL}}?t=${{TOKEN}}"
"""


def mac_info_plist():
    return {"CFBundleName": APP_NAME, "CFBundleDisplayName": APP_NAME, "CFBundleExecutable": APP_NAME,
            "CFBundleIdentifier": "com.practiceos.app", "CFBundlePackageType": "APPL",
            "CFBundleInfoDictionaryVersion": "6.0", "CFBundleShortVersionString": "0.1.0", "CFBundleVersion": "1",
            "LSMinimumSystemVersion": "10.13", "NSHighResolutionCapable": True}


def _launchctl_domain():
    return f"gui/{os.getuid()}"


def mac_install(home, python, start=True):
    import plistlib
    p = mac_paths()
    done = []
    for role in ROLES:
        data = plistlib.dumps(mac_plist(role, home, python))
        os.makedirs(os.path.dirname(p[role]), exist_ok=True)
        with open(p[role], "wb") as f:
            f.write(data)
        os.chmod(p[role], 0o644)
        if start:
            _run(["launchctl", "bootout", f"{_launchctl_domain()}/{MAC_LABEL[role]}"])  # a reinstall replaces it
            r = _run(["launchctl", "bootstrap", _launchctl_domain(), p[role]])
            if r.returncode != 0:
                raise SystemExit(f"launchctl could not start {MAC_LABEL[role]}: {(r.stderr or r.stdout).strip()}")
        done.append(p[role])
    app = p["app"]
    _remove(app)
    _write(os.path.join(app, "Contents", "Info.plist"), plistlib.dumps(mac_info_plist()))
    _write(os.path.join(app, "Contents", "MacOS", APP_NAME), mac_app_script(home), 0o755)
    _write(os.path.join(app, "Contents", "PkgInfo"), "APPL????", 0o644)
    return {"start_at_login": done, "launcher": app}


def mac_uninstall(stop=True):
    p = mac_paths()
    gone = []
    for role in ROLES:
        if stop:
            _run(["launchctl", "bootout", f"{_launchctl_domain()}/{MAC_LABEL[role]}"])
        if _remove(p[role]):
            gone.append(p[role])
    if _remove(p["app"]):
        gone.append(p["app"])
    return gone


def mac_entries():
    p = mac_paths()
    return [(f"LaunchAgent {MAC_LABEL[r]}", p[r], os.path.exists(p[r])) for r in ROLES] + \
        [("app", p["app"], os.path.isdir(p["app"]))]


def mac_start():
    _run(["launchctl", "kickstart", f"{_launchctl_domain()}/{MAC_LABEL['server']}"])


# ---------- Windows ----------

def win_dirs():
    h = _user_home()
    local = os.environ.get("LOCALAPPDATA") or os.path.join(h, "AppData", "Local")
    roaming = os.environ.get("APPDATA") or os.path.join(h, "AppData", "Roaming")
    return {"app": os.path.join(local, APP_NAME),
            "url": os.path.join(roaming, "Microsoft", "Windows", "Start Menu", "Programs", APP_NAME + ".url")}


def win_launcher(role, home, python):
    """A .pyw file Task Scheduler runs with pythonw.exe: Task Scheduler cannot set environment variables."""
    return (f"# practiceOS {role}: started at logon. Made by `pos desktop install`.\n"
            "import os, sys\n"
            f"os.environ['POS_HOME'] = {home!r}\n"
            f"os.environ['PYTHONPATH'] = {SRC!r}\n"
            f"os.environ['PATH'] = {_win_dirname(python)!r} + ';' + os.environ.get('PATH', '')\n"
            f"sys.path.insert(0, {SRC!r})\n"
            "from practiceos import desktop\n"
            f"desktop.run({role!r}, {home!r})\n")


def _win_dirname(p):
    return p.replace("/", "\\").rsplit("\\", 1)[0]


def win_command(role, python):
    pyw = os.path.join(win_dirs()["app"], f"{role}.pyw")
    return python, f'"{pyw}"', f'"{python}" "{pyw}"'


def win_user():
    user = os.environ.get("USERNAME") or os.path.basename(_user_home())
    dom = os.environ.get("USERDOMAIN")
    return f"{dom}\\{user}" if dom else user


def win_task_xml(role, home, python):
    """Task Scheduler XML: at this user's logon, as this user, no time limit, on battery too, restart on failure.
    Plain `schtasks /SC ONLOGON` would stop the server after 72 hours and not start it on battery."""
    import xml.etree.ElementTree as ET
    ns = "http://schemas.microsoft.com/windows/2004/02/mit/task"
    ET.register_namespace("", ns)

    def el(parent, tag, text=None, **attrs):
        e = ET.SubElement(parent, f"{{{ns}}}{tag}", attrs)
        if text is not None:
            e.text = text
        return e
    user = win_user()
    task = ET.Element(f"{{{ns}}}Task", {"version": "1.2"})
    el(el(task, "RegistrationInfo"), "Description", ABOUT[role])
    trig = el(el(task, "Triggers"), "LogonTrigger")
    el(trig, "Enabled", "true")
    el(trig, "UserId", user)
    pr = el(el(task, "Principals"), "Principal", id="Author")
    el(pr, "UserId", user)
    el(pr, "LogonType", "InteractiveToken")
    el(pr, "RunLevel", "LeastPrivilege")
    s = el(task, "Settings")
    for tag, val in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                     ("StopIfGoingOnBatteries", "false"), ("AllowHardTerminate", "true"),
                     ("StartWhenAvailable", "false"), ("RunOnlyIfNetworkAvailable", "false")):
        el(s, tag, val)
    idle = el(s, "IdleSettings")
    el(idle, "StopOnIdleEnd", "false")
    el(idle, "RestartOnIdle", "false")
    for tag, val in (("AllowStartOnDemand", "true"), ("Enabled", "true"), ("Hidden", "false"),
                     ("RunOnlyIfIdle", "false"), ("WakeToRun", "false"), ("ExecutionTimeLimit", "PT0S"),
                     ("Priority", "7")):
        el(s, tag, val)
    rf = el(s, "RestartOnFailure")
    el(rf, "Interval", "PT1M")
    el(rf, "Count", "999")
    cmd, args, _ = win_command(role, python)
    ex = el(el(task, "Actions", Context="Author"), "Exec")
    el(ex, "Command", cmd)
    el(ex, "Arguments", args)
    el(ex, "WorkingDirectory", home)
    return '<?xml version="1.0" encoding="UTF-16"?>\n' + ET.tostring(task, encoding="unicode") + "\n"


def win_schtasks_create(role, xml_path):
    return ["schtasks", "/Create", "/TN", WIN_TASK[role], "/XML", xml_path, "/F"]


def win_schtasks_simple(role, python):
    """The plain form, kept for reference and for `status`: `schtasks /Create /SC ONLOGON /TR ...`."""
    return ["schtasks", "/Create", "/TN", WIN_TASK[role], "/TR", win_command(role, python)[2],
            "/SC", "ONLOGON", "/RL", "LIMITED", "/F"]


def win_url_file(home, token):
    return f"[InternetShortcut]\r\nURL={url(home, token)}\r\n"


def _winreg_run(action, name, value=None):
    """HKCU\\...\\Run: start-at-login without admin, used when Task Scheduler refuses."""
    try:
        import winreg
    except ImportError:
        return False
    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_ALL_ACCESS) as k:
            if action == "set":
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
            elif action == "delete":
                winreg.DeleteValue(k, name)
            else:
                winreg.QueryValueEx(k, name)
        return True
    except OSError:
        return False


def win_install(home, python, token, start=True):
    d = win_dirs()
    done = []
    for role in ROLES:
        _write(os.path.join(d["app"], f"{role}.pyw"), win_launcher(role, home, python))
        tr = win_command(role, python)[2]
        if len(tr) > TR_MAX:
            raise SystemExit(f"the command for {WIN_TASK[role]} is too long for Windows ({len(tr)} characters): "
                             f"move Python or practiceOS to a shorter folder")
        xml = _write(os.path.join(d["app"], f"{role}-task.xml"), win_task_xml(role, home, python),
                     encoding="utf-16")
        if not start:
            done.append(f"task {WIN_TASK[role]}")
            continue
        r = _run(win_schtasks_create(role, xml))
        if r.returncode == 0:
            _winreg_run("delete", WIN_TASK[role])
            _run(["schtasks", "/End", "/TN", WIN_TASK[role]])
            _run(["schtasks", "/Run", "/TN", WIN_TASK[role]])
            done.append(f"task {WIN_TASK[role]}")
        elif _winreg_run("set", WIN_TASK[role], tr):
            _stop_pids(home, [role])
            _spawn(home, role, python)
            done.append(f"HKCU Run {WIN_TASK[role]} (Task Scheduler said: {(r.stderr or r.stdout).strip()[:200]})")
        else:
            raise SystemExit(f"could not set {WIN_TASK[role]} to start at logon: {(r.stderr or r.stdout).strip()}")
    _write(d["url"], win_url_file(home, token), 0o600, newline="")
    return {"start_at_login": done, "launcher": d["url"]}


def win_uninstall(stop=True):
    d = win_dirs()
    gone = []
    for role in ROLES:
        if stop:
            _run(["schtasks", "/End", "/TN", WIN_TASK[role]])
        if _run(["schtasks", "/Delete", "/TN", WIN_TASK[role], "/F"]).returncode == 0:
            gone.append(f"task {WIN_TASK[role]}")
        if _winreg_run("delete", WIN_TASK[role]):
            gone.append(f"HKCU Run {WIN_TASK[role]}")
    for p in (d["url"], d["app"]):
        if _remove(p):
            gone.append(p)
    return gone


def win_entries():
    d = win_dirs()
    out = []
    for role in ROLES:
        out.append((f"Task Scheduler: {WIN_TASK[role]}", WIN_TASK[role],
                    _run(["schtasks", "/Query", "/TN", WIN_TASK[role]]).returncode == 0))
        if _winreg_run("query", WIN_TASK[role]):
            out.append((f"HKCU Run: {WIN_TASK[role]}", WIN_TASK[role], True))
    return out + [("Start Menu", d["url"], os.path.exists(d["url"]))]


def win_start(home, python):
    if _run(["schtasks", "/Run", "/TN", WIN_TASK["server"]]).returncode != 0:
        _spawn(home, "server", python)


# ---------- Linux ----------

def linux_paths():
    h = _user_home()
    cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(h, ".config")
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(h, ".local", "share")
    return {"units": os.path.join(cfg, "systemd", "user"), "autostart": os.path.join(cfg, "autostart"),
            "launcher": os.path.join(data, "applications", "practiceos.desktop")}


def _sd(s):
    """One quoted word for a systemd unit file (ExecStart=, Environment=)."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def linux_unit(role, home, python):
    env = _env(home, python)
    log = os.path.join(home, "records", f"desktop-{role}.log")
    return ("[Unit]\n"
            f"Description={ABOUT[role].replace('%', '%%')}\n\n"
            "[Service]\n"
            "Type=simple\n"
            + "".join(f"Environment={_sd(f'{k}={v}')}\n" for k, v in env.items())
            + f"WorkingDirectory={home.replace('%', '%%')}\n"
            f"ExecStart={' '.join(_sd(a).replace('$', '$$') for a in _argv(role, python))}\n"
            "Restart=always\n"
            "RestartSec=10\n"
            f"StandardOutput=append:{log.replace('%', '%%')}\n"
            f"StandardError=append:{log.replace('%', '%%')}\n\n"
            "[Install]\n"
            "WantedBy=default.target\n")


_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def _xdg_arg(s):
    """One argument of a .desktop Exec= line, quoted by the Desktop Entry spec's rules."""
    if any(c in _RESERVED for c in s):
        s = '"' + "".join("\\" + c if c in '"`$\\' else c for c in s) + '"'
    return s.replace("\\", "\\\\").replace("%", "%%")


def _xdg_exec(home, python, *args):
    env = _env(home, python)
    return " ".join(_xdg_arg(a) for a in ["env", *(f"{k}={v}" for k, v in env.items()), python, *args])


def linux_autostart(role, home, python):
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            f"Name=practiceOS {role}\n"
            f"Comment={ABOUT[role]}\n"
            f"Exec={_xdg_exec(home, python, '-m', 'practiceos.desktop', 'run', role)}\n"
            "Terminal=false\n"
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n")


def linux_launcher(home, python):
    icon = os.path.join(SRC, "extension", "icons", "icon128.png")
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            "Comment=Open practiceOS, the practice's assistant, on this computer\n"
            f"Exec={_xdg_exec(home, python, '-m', 'practiceos.desktop', 'open')}\n"
            + (f"Icon={icon}\n" if os.path.exists(icon) else "")
            + "Terminal=false\n"
            "Categories=Office;\n")


def has_user_systemd():
    return _run(["systemctl", "--user", "show-environment"]).returncode == 0


def linux_install(home, python, start=True, systemd=None):
    p = linux_paths()
    systemd = has_user_systemd() if systemd is None else systemd
    done = []
    if systemd:
        for role in ROLES:
            done.append(_write(os.path.join(p["units"], LINUX_UNIT[role]), linux_unit(role, home, python)))
        if start:
            _run(["systemctl", "--user", "daemon-reload"])
            r = _run(["systemctl", "--user", "enable", *LINUX_UNIT.values()])
            if r.returncode == 0:
                for role in ROLES:
                    _run(["systemctl", "--user", "restart", LINUX_UNIT[role]])
            else:  # user systemd is there but will not take the units: use autostart instead
                for role in ROLES:
                    _remove(os.path.join(p["units"], LINUX_UNIT[role]))
                systemd, done = False, []
    if not systemd:
        for role in ROLES:
            done.append(_write(os.path.join(p["autostart"], f"practiceos-{role}.desktop"),
                               linux_autostart(role, home, python)))
            if start:
                _stop_pids(home, [role])
                _spawn(home, role, python)
    _write(p["launcher"], linux_launcher(home, python), 0o755)
    return {"start_at_login": done, "launcher": p["launcher"]}


def linux_uninstall(stop=True):
    p = linux_paths()
    gone = []
    units = [os.path.join(p["units"], LINUX_UNIT[r]) for r in ROLES]
    if any(os.path.exists(u) for u in units) and stop:
        _run(["systemctl", "--user", "disable", "--now", *LINUX_UNIT.values()])
    for f in units + [os.path.join(p["autostart"], f"practiceos-{r}.desktop") for r in ROLES] + [p["launcher"]]:
        if _remove(f):
            gone.append(f)
    if any(u in gone for u in units) and stop:
        _run(["systemctl", "--user", "daemon-reload"])
    return gone


def linux_entries():
    p = linux_paths()
    out = []
    for r in ROLES:
        u = os.path.join(p["units"], LINUX_UNIT[r])
        a = os.path.join(p["autostart"], f"practiceos-{r}.desktop")
        if os.path.exists(u) or not os.path.exists(a):
            out.append((f"systemd --user {LINUX_UNIT[r]}", u, os.path.exists(u)))
        if os.path.exists(a):
            out.append((f"autostart practiceos-{r}", a, True))
    return out + [("app launcher", p["launcher"], os.path.exists(p["launcher"]))]


def linux_start(home, python):
    if not (os.path.exists(os.path.join(linux_paths()["units"], LINUX_UNIT["server"]))
            and _run(["systemctl", "--user", "start", LINUX_UNIT["server"]]).returncode == 0):
        _spawn(home, "server", python)


# ---------- the four commands ----------

def install(home=None, practice=None, owner=None, start=True):
    home = _home(home)
    names = setup_home(home, practice, owner)
    token = read_token(home)
    system = _os()
    if start and healthy() and not _pidfile_alive(home):
        raise SystemExit(f"something else is already answering on http://{HOST}:{PORT}/. Stop it, then install again.")
    if system == "mac":
        res = mac_install(home, _python(), start)
    elif system == "windows":
        res = win_install(home, _python(windowed=True), token, start)
    else:
        res = linux_install(home, _python(), start)
    res.update(home=home, token_file=token_file(home), url=url(home, token), **names)
    res["running"] = _wait() if start else None
    return res


def _pidfile_alive(home):
    try:
        return _ours(int(open(_pidfile(home, "server")).read().strip()))
    except (OSError, ValueError):
        return False


def uninstall(home=None):
    home = _home(home)
    system = _os()
    gone = mac_uninstall() if system == "mac" else win_uninstall() if system == "windows" else linux_uninstall()
    stopped = _stop_pids(home)
    lines = [f"removed {g}" for g in gone] + [f"stopped the {r}" for r in stopped]
    lines.append(f"Your practice's data is still in {home}. Nothing in it was deleted. To remove it too, delete "
                 "that folder (it holds patient records: keep a backup if you may need them).")
    return "\n".join(lines)


def entries():
    system = _os()
    return mac_entries() if system == "mac" else win_entries() if system == "windows" else linux_entries()


def status(home=None):
    home = _home(home)
    beat = os.path.join(home, "records", ".scheduler-ok")
    age = time.time() - os.path.getmtime(beat) if os.path.exists(beat) else None
    return {"home": home, "server": healthy(), "url": f"http://{HOST}:{PORT}/",
            "scheduler": age is not None and age < 10 * 60, "scheduler_last_ok_seconds": age,
            "logged_in_link_saved": read_token(home) is not None,
            "entries": [{"what": w, "where": p, "exists": bool(e)} for w, p, e in entries()]}


def start_now(home=None):
    home = _home(home)
    system = _os()
    if system == "mac":
        mac_start()
    elif system == "windows":
        win_start(home, _python(windowed=True))
    else:
        linux_start(home, _python())


def open_app(home=None):
    home = _home(home)
    token = read_token(home)
    if not token:
        raise SystemExit(f"practiceOS is not installed for {home} yet: run `pos desktop install`")
    if not healthy():
        start_now(home)
        _wait()
    link = url(home, token)
    webbrowser.open(link)
    return link


def report(st):
    ago = st["scheduler_last_ok_seconds"]
    lines = [f"{'ok ' if st['server'] else 'NO '} server answering at {st['url']}",
             f"{'ok ' if st['scheduler'] else 'NO '} scheduler ran in the last 10 minutes"
             + (f" (last {int(ago)} seconds ago)" if ago is not None else " (never)"),
             f"{'ok ' if st['logged_in_link_saved'] else 'NO '} owner login saved for the app launcher"]
    lines += [f"{'ok ' if e['exists'] else 'NO '} {e['what']}: {e['where']}" for e in st["entries"]]
    lines.append(f"    data: {st['home']}")
    return "\n".join(lines)


USAGE = """pos desktop install [--home DIR] [--practice NAME] [--owner NAME] | uninstall | status | open"""


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if args[:1] == ["desktop"]:
        args = args[1:]
    cmd = args.pop(0) if args else "status"

    def opt(flag):
        if flag in args:
            i = args.index(flag)
            val = args[i + 1] if i + 1 < len(args) else None
            del args[i:i + 2]
            return val
        return None
    home = opt("--home")
    if cmd == "install":
        res = install(home, opt("--practice"), opt("--owner"))
        print(f"practiceOS is installed for {res.get('practice') or 'your practice'}.")
        print("Starts by itself when you log in: " + ", ".join(res["start_at_login"]))
        print(f"Open it from: {res['launcher']}")
        print(f"Your data stays on this computer, in {res['home']}")
        if not res["running"]:
            print(f"The server did not answer yet. Check with `pos desktop status`; its log is in "
                  f"{os.path.join(res['home'], 'records')}")
        return 0
    if cmd == "uninstall":
        print(uninstall(home))
        return 0
    if cmd == "status":
        st = status(home)
        print(json.dumps(st, indent=1) if "--json" in args else report(st))
        return 0 if st["server"] and st["scheduler"] else 1
    if cmd == "open":
        open_app(home)
        print(f"opened http://{HOST}:{PORT}/ in your browser")
        return 0
    if cmd == "run" and args and args[0] in ROLES:
        run(args[0], home)
        return 0
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main())
