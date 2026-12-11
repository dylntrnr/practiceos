"""The desktop watcher: learn from desktop apps (old EMRs, Word, Outlook, practice-management software) the way the
browser extension learns from web apps.

    python3 -m practiceos.watch_desktop --server http://127.0.0.1:8740 --token T --device frontdesk
    python3 -m practiceos.watch_desktop --dry-run           print events instead of sending them
    python3 -m practiceos.watch_desktop --allow "ModMed EMA" add an app to the list (nothing is watched until then)
    python3 -m practiceos.watch_desktop --disallow "ModMed EMA"
    python3 -m practiceos.watch_desktop --apps              show the list and the settings
    python3 -m practiceos.watch_desktop --pause 60          pause for 60 minutes (--pause 0: until --resume)
    python3 -m practiceos.watch_desktop --resume
    python3 -m practiceos.watch_desktop --check             which OS backend would run, and what it still needs
    other options: --backend auto|mac|windows|atspi|xprop, --interval SECONDS, --records DIR

It reads the operating system's accessibility tree (the same one screen readers use) and turns what staff do into
the extension's structured events, then POSTs them to {server}/v1/observe in batches of up to 200 about every 10
seconds, keeping them and retrying with back-off when the server can't be reached:

    {"at": "2026-12-10T15:04:05.123Z", "kind": "input", "host": "app:ModMed EMA", "path": "/Patient Chart/Insurance",
     "title": "Patient Chart", "label": "Member ID", "value": "XJ55120", "fields": null}

nav: an app or window comes to the front. click: a button or menu item is pressed (labelled with its name).
input: a field's new value, sent when focus leaves the field. submit: a dialog or form confirmed (an OK/Save/Submit
style button pressed in a dialog, or in a window where fields were filled), with the fields filled in it.

Privacy, as in the extension: nothing is recorded until an app is added to records/watch_desktop.json; nothing while
records/watch_desktop.pause exists; secure and password fields are never recorded at all; values of fields whose
label or name looks sensitive are sent as "[not recorded]"; values are capped at 200 characters; no keystrokes and no
mouse coordinates ever leave the backend. Optional screenshots (off by default) are taken on click and submit only,
kept under records/observed/shots/, and only their path is sent (fields.screenshot).

The core is standard library only. Each OS backend is an optional import:
    macOS    pip3 install pyobjc-framework-ApplicationServices pyobjc-framework-Cocoa pyobjc-framework-Quartz
    Windows  pip install comtypes   (or: pip install uiautomation, which brings comtypes)
    Linux    pyatspi (apt install python3-pyatspi); without it, only window changes, via xdotool or xprop
See docs/desktop-watcher.md.
"""
import collections
import datetime
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

# Same as extension/content.js.
SENSITIVE_RE = re.compile(r"pass|pwd|ssn|social|card|cvv|cvc|otp|token|secret", re.I)
NOT_RECORDED = "[not recorded]"
CONFIRM_RE = re.compile(r"^(ok|okay|save|save (and|&) close|submit|send|sign|sign (and|&) close|apply|done|finish|"
                        r"confirm|post|accept|yes|create|add|update|finali[sz]e|complete)\b", re.I)
FIELD_ROLES = {"text", "combobox", "checkbox", "radio", "slider", "spin", "date"}
CHOICE_ROLES = {"checkbox", "radio", "combobox"}  # their value can change without focus (a click)
CLICK_ROLES = {"button", "menuitem", "link", "tab"}
MAX_VALUE, MAX_LABEL, MAX_TITLE, MAX_FIELDS = 200, 80, 200, 100
BATCH, MAX_QUEUE, MAX_BACKOFF = 200, 5000, 300

DEFAULT_CONFIG = {
    "apps": [],                         # app names (or ids such as WINWORD.EXE, com.microsoft.Word); empty = none
    "screenshots": False,               # a screenshot at each click and submit, kept on this computer
    "screenshot_window_only": False,    # only the active window, not the whole screen
}


def log(msg):
    print(f"watch_desktop: {msg}", file=sys.stderr, flush=True)


def records_dir():
    from . import home  # standard library only; honours POS_HOME
    return home.RECORDS


def now_iso():
    """Like JavaScript's toISOString(): UTC, milliseconds, Z."""
    t = datetime.datetime.now(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def norm(s):
    return re.sub(r"\s+", " ", "" if s is None else str(s)).strip()


def clip(s, n):
    return norm(s)[:n]


def app_key(s):
    s = norm(s).lower()
    s = s[4:] if s.startswith("app:") else s
    return s[:-4] if s.endswith(".exe") else s


# ---------------------------------------------------------------- settings: allowlist, pause, screenshots

class Settings:
    """records/watch_desktop.json and records/watch_desktop.pause, re-read whenever they change."""

    def __init__(self, records=None):
        self.records = records or records_dir()
        self.config_path = os.path.join(self.records, "watch_desktop.json")
        self.pause_path = os.path.join(self.records, "watch_desktop.pause")
        self.shots_dir = os.path.join(self.records, "observed", "shots")
        self._mtime = None
        self._cfg = dict(DEFAULT_CONFIG)

    def config(self):
        try:
            m = os.stat(self.config_path).st_mtime_ns
        except OSError:
            self._mtime, self._cfg = None, dict(DEFAULT_CONFIG)
            return self._cfg
        if m != self._mtime:
            try:
                with open(self.config_path) as f:
                    got = json.load(f)
                self._cfg = {**DEFAULT_CONFIG, **(got if isinstance(got, dict) else {})}
            except (OSError, ValueError) as e:
                log(f"can't read {self.config_path} ({e}); watching nothing until it is fixed")
                self._cfg = dict(DEFAULT_CONFIG)
            self._mtime = m
        return self._cfg

    def save(self, cfg):
        os.makedirs(self.records, mode=0o700, exist_ok=True)
        with open(self.config_path, "w") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
        self._mtime = None

    def allowed(self, app, ids=()):
        wanted = {app_key(a) for a in self.config().get("apps") or [] if norm(a)}
        return any(app_key(x) in wanted for x in (app, *ids) if norm(x))

    def paused_until(self):
        """None when not paused; 0 when paused until resumed; else the epoch second the pause ends."""
        try:
            with open(self.pause_path) as f:
                text = f.read().strip()
        except FileNotFoundError:
            return None
        except OSError:
            return 0
        if not text:
            return 0
        try:
            until = float(text)
        except ValueError:
            try:
                until = datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return 0  # unreadable: stay paused, the safe side
        return until if until > time.time() else None

    def paused(self):
        return self.paused_until() is not None

    def pause(self, minutes):
        os.makedirs(self.records, mode=0o700, exist_ok=True)
        with open(self.pause_path, "w") as f:
            f.write(str(int(time.time() + minutes * 60)) if minutes else "")

    def resume(self):
        try:
            os.remove(self.pause_path)
        except FileNotFoundError:
            pass


# ---------------------------------------------------------------- the core: UI signals -> events

class Recorder:
    """Turns backend signals into events. A signal is a dict:

        type     "window" (app or window came to the front), "focus" (an element got focus), "value" (an element's
                 value changed), "invoke" (a button or menu item was pressed), "submit" (the backend saw a dialog
                 or form confirmed)
        app      the app's display name; app_ids: other names it goes by (exe, bundle id, WM_CLASS)
        window   the window title; dialog: True when the window is a dialog or sheet
        element  a stable id for the element; role: button, menuitem, link, tab, text, combobox, checkbox, radio,
                 slider, password, other
        name, label, ident, placeholder   the element's name, its label, its programmatic id, its placeholder
        value    its current value (backends never read it for secure fields); secure: a password field
        path     names of the element's containers, outermost first (window not included)

    Signals carry no keystrokes and no coordinates, and this class copies only the keys above.
    """

    def __init__(self, settings, sink, shooter=None, clock=now_iso):
        self.settings, self.sink, self.clock = settings, sink, clock
        self.shooter = shooter
        self.lock = threading.RLock()
        self.focused = None      # the field that has focus: {"sig", "initial", "value"}
        self.last_nav = None     # (app, window) of the last nav sent
        self.filled = {}         # label -> value filled in the current window, for submit
        self.filled_in = None    # the (app, window) that `filled` belongs to

    # -- public

    def allowed(self, app, ids=()):
        return self.settings.allowed(app, ids)

    def handle(self, sig):
        try:
            with self.lock:
                self._handle(dict(sig))
        except Exception as e:  # a bad signal must never stop the watcher
            log(f"skipped a signal ({type(e).__name__})")

    # -- internals

    def _handle(self, s):
        if self.settings.paused():
            self.focused, self.last_nav, self.filled, self.filled_in = None, None, {}, None
            return
        app = norm(s.get("app"))
        if not app or not self.allowed(app, s.get("app_ids") or ()):
            self._commit()           # focus left a watched app: its field is done
            self.focused, self.last_nav = None, None
            return
        t = s.get("type")
        ctx = (app, norm(s.get("window")))
        if t == "window":
            self._commit()
            self.focused = None
            self._nav(s, ctx)
            return
        if ctx != self.last_nav and ctx[1]:
            self._commit()
            self.focused = None
            self._nav(s, ctx)
        if t == "focus":
            if self.focused and s.get("element") == self.focused["sig"].get("element"):
                return
            self._commit()
            self.focused = None
            if (s.get("role") in FIELD_ROLES or s.get("role") == "password" or s.get("secure")):
                v = None if self._secure(s) else s.get("value")
                self.focused = {"sig": s, "initial": norm(v), "value": v}
        elif t == "value":
            if self._secure(s):
                return
            if self.focused and s.get("element") == self.focused["sig"].get("element"):
                if not self._secure(self.focused["sig"]):
                    self.focused["value"] = s.get("value")
                    for k in ("label", "name", "path"):
                        if s.get(k):
                            self.focused["sig"][k] = s[k]
            elif s.get("role") in CHOICE_ROLES:
                self._input(s, s.get("value"))
        elif t == "invoke":
            self._commit()
            if s.get("role") == "password" or s.get("secure"):
                return
            label = clip(s.get("name") or s.get("label") or "", MAX_LABEL)
            if s.get("role") in CHOICE_ROLES:  # a checkbox click is an input; its value usually follows
                return
            ev = self._event("click", s)
            ev["label"] = label or None
            self._emit(ev, shot=True)
            if label and CONFIRM_RE.search(label) and (s.get("dialog") or self.filled):
                self._submit(s, label)
        elif t == "submit":
            self._commit()
            self._submit(s, clip(s.get("label") or s.get("name") or s.get("window") or "", MAX_LABEL))

    @staticmethod
    def _secure(s):
        return bool(s.get("secure")) or s.get("role") == "password"

    @staticmethod
    def _label(s):
        return clip(s.get("label") or s.get("name") or s.get("placeholder") or s.get("ident") or "", MAX_LABEL)

    @staticmethod
    def _sensitive(s, label):
        return any(x and SENSITIVE_RE.search(str(x))
                   for x in (label, s.get("name"), s.get("ident"), s.get("label"), s.get("placeholder")))

    def _commit(self):
        f, self.focused = self.focused, None
        if not f or self._secure(f["sig"]):
            return
        if norm(f["value"]) == f["initial"]:
            return
        self._input(f["sig"], f["value"])

    def _input(self, s, value):
        if self._secure(s):
            return
        label = self._label(s)
        ev = self._event("input", s)
        ev["label"] = label or None
        ev["value"] = NOT_RECORDED if self._sensitive(s, label) else clip(value, MAX_VALUE)
        ctx = (norm(s.get("app")), norm(s.get("window")))
        if ctx != self.filled_in:
            self.filled, self.filled_in = {}, ctx
        key = label or "field"
        if key in self.filled or len(self.filled) < MAX_FIELDS:
            self.filled[key] = ev["value"]
        self._emit(ev)

    def _submit(self, s, label):
        ctx = (norm(s.get("app")), norm(s.get("window")))
        fields = dict(self.filled) if ctx == self.filled_in else {}
        ev = self._event("submit", s)
        ev["label"] = label or None
        ev["fields"] = fields
        self.filled, self.filled_in = {}, None
        self._emit(ev, shot=True)

    def _nav(self, s, ctx):
        self.last_nav = ctx
        if ctx != self.filled_in:
            self.filled, self.filled_in = {}, None
        ev = self._event("nav", s)
        ev["path"] = make_path(s.get("window"), [])
        self._emit(ev)

    def _event(self, kind, s):
        return {"at": self.clock(), "kind": kind, "host": "app:" + clip(s.get("app"), 100),
                "path": make_path(s.get("window"), s.get("path") or []),
                "title": clip(s.get("window"), MAX_TITLE), "label": None, "value": None, "fields": None}

    def _emit(self, ev, shot=False):
        if shot and self.shooter and self.settings.config().get("screenshots"):
            p = self.shooter(ev["kind"], bool(self.settings.config().get("screenshot_window_only")))
            if p:
                ev["fields"] = {**(ev["fields"] or {}), "screenshot": p}
        self.sink(ev)


def make_path(window, parts):
    segs = [clip(str(p).replace("/", "-"), 80) for p in [window, *parts] if norm(p)]
    out = "/" + "/".join(segs)
    return out[:300]


# ---------------------------------------------------------------- sending

class Sender:
    """A queue of events, POSTed to {server}/v1/observe in batches, kept and retried when that fails."""

    def __init__(self, server, token, device, interval=10.0, spool=None, timeout=15):
        self.url = server.rstrip("/") + "/v1/observe"
        self.token, self.device, self.interval, self.timeout = token, device, interval, timeout
        self.spool = spool
        self.q = collections.deque(maxlen=MAX_QUEUE)
        self.lock = threading.Lock()
        self.failures = 0
        self.last_error = None
        self.dropped_warned = False
        if spool and os.path.exists(spool):
            try:
                with open(spool) as f:
                    for line in f:
                        if line.strip():
                            self.q.append(json.loads(line))
                os.remove(spool)
            except (OSError, ValueError) as e:
                log(f"couldn't reload unsent events ({type(e).__name__})")

    def put(self, ev):
        with self.lock:
            if len(self.q) == self.q.maxlen and not self.dropped_warned:
                log(f"{MAX_QUEUE} events waiting; dropping the oldest until the server is reachable")
                self.dropped_warned = True
            self.q.append(ev)

    def pending(self):
        with self.lock:
            return len(self.q)

    def post(self, events):
        body = json.dumps({"device": self.device, "events": events}).encode()
        req = urllib.request.Request(self.url, data=body, method="POST", headers={
            "content-type": "application/json", "authorization": f"Bearer {self.token}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            r.read()
            return r.status

    def flush(self):
        """Send everything waiting, 200 at a time. True when the queue is empty afterwards."""
        while True:
            with self.lock:
                batch = [self.q.popleft() for _ in range(min(BATCH, len(self.q)))]
            if not batch:
                self.failures, self.last_error = 0, None
                return True
            try:
                self.post(batch)
                self.dropped_warned = False
            except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
                with self.lock:  # put them back in front, oldest first, within the cap
                    room = self.q.maxlen - len(self.q)
                    self.q.extendleft(reversed(batch[-room:] if room < len(batch) else batch))
                self.failures += 1
                msg = f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__
                if msg != self.last_error or self.failures in (1, 10, 100):
                    log(f"couldn't send to {self.url} ({msg}); {self.pending()} events kept, retrying")
                self.last_error = msg
                return False

    def delay(self):
        return self.interval if not self.failures else min(self.interval * 2 ** min(self.failures, 10), MAX_BACKOFF)

    def run(self, stop):
        while not stop.wait(self.delay()):
            self.flush()

    def close(self):
        if self.flush() or not self.spool:
            return
        with self.lock:
            items = list(self.q)
        try:
            os.makedirs(os.path.dirname(self.spool), mode=0o700, exist_ok=True)
            fd = os.open(self.spool, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                for ev in items:
                    f.write(json.dumps(ev) + "\n")
            log(f"{len(items)} unsent events kept for next time")
        except OSError as e:
            log(f"couldn't keep unsent events ({type(e).__name__})")


# ---------------------------------------------------------------- screenshots

class Shooter:
    """Takes a screenshot with the OS's own tool and returns its path, or None."""

    def __init__(self, shots_dir, platform=None, which=shutil.which):
        self.dir, self.platform, self.which = shots_dir, platform or sys.platform, which
        self.warned = False
        self.n = 0

    def __call__(self, kind, window_only):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        self.n += 1
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
        path = os.path.join(self.dir, f"{stamp}-{self.n % 1000:03d}-{kind}.png")
        try:
            ok = self.capture(path, window_only)
        except (OSError, subprocess.SubprocessError) as e:
            ok, why = False, type(e).__name__
        else:
            why = "the screenshot tool failed"
        if ok and os.path.exists(path):
            os.chmod(path, 0o600)
            return path
        if not self.warned:
            log(f"screenshots are on but none could be taken ({why}); see docs/desktop-watcher.md")
            self.warned = True
        return None

    def capture(self, path, window_only):
        run = lambda cmd, **kw: subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                               timeout=10, **kw).returncode == 0
        if self.platform == "darwin":
            cmd = ["screencapture", "-x"]
            wid = mac_front_window_id() if window_only else None
            if wid:
                cmd += ["-o", "-l", str(wid)]
            return run(cmd + [path])
        if self.platform == "win32":
            env = {**os.environ, "POS_SHOT": path, "POS_SHOT_WINDOW": "1" if window_only else ""}
            return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                        WIN_SHOT_PS], env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if self.which("import"):
            target = "root"
            if window_only:
                target = x_active_window(self.which) or "root"
            return run(["import", "-window", target, path])
        if self.which("gnome-screenshot"):
            return run(["gnome-screenshot"] + (["-w"] if window_only else []) + ["-f", path])
        return False


WIN_SHOT_PS = r"""
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
Add-Type @"
using System; using System.Runtime.InteropServices;
public class PosShot {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
"@
[PosShot]::SetProcessDPIAware() | Out-Null
if ($env:POS_SHOT_WINDOW) {
  $r = New-Object PosShot+RECT
  [PosShot]::GetWindowRect([PosShot]::GetForegroundWindow(), [ref]$r) | Out-Null
  $x = $r.Left; $y = $r.Top; $w = $r.Right - $r.Left; $h = $r.Bottom - $r.Top
} else {
  $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
  $x = $b.X; $y = $b.Y; $w = $b.Width; $h = $b.Height
}
if ($w -le 0 -or $h -le 0) { exit 1 }
$bmp = New-Object System.Drawing.Bitmap $w, $h
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($x, $y, 0, 0, $bmp.Size)
$bmp.Save($env:POS_SHOT, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
"""


def mac_front_window_id():
    """The CGWindowID of the frontmost app's front window (UNTESTED: needs macOS and pyobjc-framework-Quartz)."""
    try:
        import AppKit
        import Quartz
        pid = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier()
        opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:  # front to back
            if w.get("kCGWindowOwnerPID") == pid and w.get("kCGWindowLayer") == 0:
                return int(w["kCGWindowNumber"])
    except Exception:
        return None
    return None


def x_active_window(which=shutil.which):
    """The active X11 window id as a string, via xdotool or xprop; None when neither works."""
    try:
        if which("xdotool"):
            out = subprocess.run(["xdotool", "getactivewindow"], capture_output=True, text=True, timeout=3)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        if which("xprop"):
            out = subprocess.run(["xprop", "-root", "_NET_ACTIVE_WINDOW"], capture_output=True, text=True, timeout=3)
            m = re.search(r"window id # (0x[0-9a-f]+)", out.stdout, re.I)
            if m and int(m.group(1), 16):
                return m.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


# ---------------------------------------------------------------- backends
#
# A backend has `name`, `check() -> (ok, message)` and `run(handle, allowed, stop)`: it calls handle(signal) for UI
# signals (see Recorder) until stop is set. `allowed(app, ids)` tells it whether to look inside an app at all: for
# apps not on the list it sends only a bare "window" signal, without reading any element or value.

class Unavailable(Exception):
    pass


# ----- macOS: Accessibility API through pyobjc. UNTESTED: written against the documented API, not run on a Mac.

MAC_ROLES = {"AXButton": "button", "AXMenuButton": "button", "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem",
             "AXLink": "link", "AXTab": "tab", "AXRadioButton": "radio", "AXCheckBox": "checkbox",
             "AXTextField": "text", "AXTextArea": "text", "AXSearchField": "text", "AXDateField": "date",
             "AXComboBox": "combobox", "AXPopUpButton": "combobox", "AXSlider": "slider", "AXIncrementor": "spin",
             "AXSecureTextField": "password"}
MAC_HELP = ("macOS needs the Accessibility permission for the program that runs the watcher. Open System Settings > "
            "Privacy & Security > Accessibility, click +, add that program (Terminal, iTerm, or the python3 the "
            "watcher runs with) and turn it on; then start the watcher again. Clicks also need it under "
            "Input Monitoring on some macOS versions; screenshots need Screen Recording.")


class MacBackend:
    name = "macOS Accessibility (pyobjc)"

    def check(self):
        if sys.platform != "darwin":
            return False, "the macOS backend runs only on macOS"
        try:
            import ApplicationServices as AS  # noqa: F401
            import AppKit  # noqa: F401
            import CoreFoundation  # noqa: F401
        except ImportError:
            return False, ("pyobjc is not installed. Run: pip3 install pyobjc-framework-ApplicationServices "
                           "pyobjc-framework-Cocoa pyobjc-framework-Quartz")
        if not AS.AXIsProcessTrusted():
            try:  # shows macOS's own "grant access" prompt
                key = getattr(AS, "kAXTrustedCheckOptionPrompt", "AXTrustedCheckOptionPrompt")
                AS.AXIsProcessTrustedWithOptions({key: True})
            except Exception:
                pass
            return False, "the Accessibility permission is missing. " + MAC_HELP
        return True, "ready"

    def run(self, handle, allowed, stop):
        import ApplicationServices as AS
        import AppKit
        import CoreFoundation as CF
        self.AS, self.CF = AS, CF
        system = AS.AXUIElementCreateSystemWide()
        loop = CF.CFRunLoopGetCurrent()
        observers = {}   # pid -> AXObserver, or None when the app gives no notifications (then it is polled)
        apps = {}        # pid -> (name, ids)
        state = {"ctx": None, "poll_el": None, "poll_val": None}

        def app_info(pid):
            if pid not in apps:
                ra = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                name = str(ra.localizedName() or "") if ra else ""
                ids = [str(ra.bundleIdentifier() or "")] if ra else []
                exe = ra.executableURL() if ra else None
                if exe is not None:
                    ids.append(os.path.basename(str(exe.path())))
                apps[pid] = (name, ids)
            return apps[pid]

        def on_notify(observer, element, notification, refcon):
            try:
                n = str(notification)
                pid = self.pid_of(element)
                name, ids = app_info(pid)
                if not allowed(name, ids):
                    return
                if n in ("AXFocusedWindowChanged", "AXWindowCreated", "AXMainWindowChanged"):
                    handle(self.window_signal(element, name, ids))
                elif n == "AXFocusedUIElementChanged":
                    handle(self.signal("focus", element, name, ids))
                elif n == "AXValueChanged":
                    handle(self.signal("value", element, name, ids))
                elif n == "AXMenuItemSelected":
                    handle(self.signal("invoke", element, name, ids, role="menuitem"))
            except Exception as e:
                log(f"macOS notification skipped ({type(e).__name__})")

        self._keep = on_notify  # pyobjc needs the callback alive

        def observe(pid):
            try:
                err, obs = AS.AXObserverCreate(pid, on_notify, None)
                if err or obs is None:
                    return None
                app_el = AS.AXUIElementCreateApplication(pid)
                ok = 0
                for n in ("AXFocusedUIElementChanged", "AXValueChanged", "AXWindowCreated",
                          "AXFocusedWindowChanged", "AXMenuItemSelected"):
                    if AS.AXObserverAddNotification(obs, app_el, n, None) == 0:
                        ok += 1
                if not ok:
                    return None
                CF.CFRunLoopAddSource(loop, AS.AXObserverGetRunLoopSource(obs), CF.kCFRunLoopDefaultMode)
                return obs
            except Exception:
                return None

        tap = self.click_tap(system, app_info, allowed, handle, loop)
        if tap is None:
            log("clicks can't be seen (no event-tap permission); focus, fields and windows still are. " + MAC_HELP)
        while not stop.is_set():
            CF.CFRunLoopRunInMode(CF.kCFRunLoopDefaultMode, 0.25, False)
            app = self.ax(system, "AXFocusedApplication")
            if app is None:
                continue
            pid = self.pid_of(app)
            name, ids = app_info(pid)
            if not allowed(name, ids):
                if state["ctx"] != (pid, None):
                    handle({"type": "window", "app": name, "app_ids": ids})
                    state["ctx"] = (pid, None)
                continue
            if pid not in observers:
                observers[pid] = observe(pid)
                if observers[pid] is None:
                    log(f"{name} sends no accessibility notifications; polling it instead")
            win = self.ax(app, "AXFocusedWindow")
            title = norm(self.ax(win, "AXTitle")) if win is not None else ""
            if state["ctx"] != (pid, title):
                state["ctx"] = (pid, title)
                handle(self.window_signal(win, name, ids) if win is not None else
                       {"type": "window", "app": name, "app_ids": ids, "window": ""})
            if observers[pid] is None:  # polling fallback: focused element and its value
                el = self.ax(app, "AXFocusedUIElement")
                if el is None:
                    continue
                sig = self.signal("focus", el, name, ids)
                if sig["element"] != state["poll_el"]:
                    state["poll_el"], state["poll_val"] = sig["element"], sig.get("value")
                    handle(sig)
                elif sig.get("value") != state["poll_val"]:
                    state["poll_val"] = sig.get("value")
                    handle({**sig, "type": "value"})

    def click_tap(self, system, app_info, allowed, handle, loop):
        """A listen-only tap on left mouse-down. The position is used once to find the element under the pointer
        and then dropped; it is never put in a signal."""
        try:
            import Quartz
        except ImportError:
            log("pyobjc-framework-Quartz is not installed, so clicks can't be seen: pip3 install "
                "pyobjc-framework-Quartz")
            return None
        AS, CF = self.AS, self.CF
        holder = {}

        def on_mouse(proxy, etype, event, refcon):
            try:
                if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
                    Quartz.CGEventTapEnable(holder["tap"], True)
                    return event
                loc = Quartz.CGEventGetLocation(event)
                err, el = AS.AXUIElementCopyElementAtPosition(system, loc.x, loc.y, None)
                del loc
                for _ in range(4):  # the hit element can be a button's text or image
                    if err or el is None:
                        break
                    role = MAC_ROLES.get(str(self.ax(el, "AXRole") or ""), "other")
                    if role in CLICK_ROLES or role in CHOICE_ROLES:
                        pid = self.pid_of(el)
                        name, ids = app_info(pid)
                        if allowed(name, ids):
                            handle(self.signal("invoke", el, name, ids))
                        break
                    el = self.ax(el, "AXParent")
            except Exception:
                pass
            return event

        self._keep_tap = on_mouse
        tap = Quartz.CGEventTapCreate(Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
                                      Quartz.kCGEventTapOptionListenOnly,
                                      Quartz.CGEventMaskBit(Quartz.kCGEventLeftMouseDown), on_mouse, None)
        if tap is None:
            return None
        holder["tap"] = tap
        src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        CF.CFRunLoopAddSource(loop, src, CF.kCFRunLoopDefaultMode)
        Quartz.CGEventTapEnable(tap, True)
        return tap

    def ax(self, el, attr):
        if el is None:
            return None
        try:
            err, v = self.AS.AXUIElementCopyAttributeValue(el, attr, None)
        except Exception:
            return None
        return None if err else v

    def pid_of(self, el):
        err, pid = self.AS.AXUIElementGetPid(el, None)
        return pid

    def text(self, v):
        if v is None:
            return None
        if isinstance(v, bool):
            return "checked" if v else "unchecked"
        return str(v)

    def window_signal(self, win, app, ids):
        role = str(self.ax(win, "AXRole") or "")
        if role != "AXWindow" and role != "AXSheet":
            win = self.ax(win, "AXWindow") or win
        sub = str(self.ax(win, "AXSubrole") or "")
        return {"type": "window", "app": app, "app_ids": ids, "window": norm(self.ax(win, "AXTitle")),
                "dialog": sub in ("AXDialog", "AXSystemDialog") or str(self.ax(win, "AXRole")) == "AXSheet"}

    def signal(self, kind, el, app, ids, role=None):
        ax_role = str(self.ax(el, "AXRole") or "")
        sub = str(self.ax(el, "AXSubrole") or "")
        secure = sub == "AXSecureTextField" or ax_role == "AXSecureTextField"
        role = "password" if secure else (role or MAC_ROLES.get(ax_role, "other"))
        win = self.ax(el, "AXWindow")
        wsig = self.window_signal(win, app, ids) if win is not None else {"window": "", "dialog": False}
        label = None
        title_el = self.ax(el, "AXTitleUIElement")
        if title_el is not None:
            label = self.ax(title_el, "AXValue") or self.ax(title_el, "AXTitle")
        value = None
        if not secure and role in FIELD_ROLES:  # never read a secure field's value
            raw = self.ax(el, "AXValue")
            value = self.text(bool(raw) if role in ("checkbox", "radio") and raw is not None else raw)
        path, p = [], self.ax(el, "AXParent")
        for _ in range(12):
            if p is None or str(self.ax(p, "AXRole") or "") in ("AXWindow", "AXSheet", "AXApplication"):
                break
            n = norm(self.ax(p, "AXTitle") or self.ax(p, "AXDescription"))
            if n:
                path.append(n)
            p = self.ax(p, "AXParent")
        try:
            eid = f"{self.pid_of(el)}:{self.CF.CFHash(el)}"
        except Exception:
            eid = f"{ax_role}:{norm(self.ax(el, 'AXIdentifier'))}:{label}"
        return {"type": kind, "app": app, "app_ids": ids, "window": wsig["window"], "dialog": wsig["dialog"],
                "element": eid, "role": role, "secure": secure,
                "name": norm(self.ax(el, "AXTitle") or self.ax(el, "AXDescription")),
                "label": norm(label or self.ax(el, "AXDescription")), "ident": norm(self.ax(el, "AXIdentifier")),
                "placeholder": norm(self.ax(el, "AXPlaceholderValue")), "value": value, "path": path[::-1]}


# ----- Windows: UI Automation through comtypes. UNTESTED: written against the documented API, not run on Windows.

UIA_ROLES = {50000: "button", 50031: "button", 50011: "menuitem", 50005: "link", 50019: "tab", 50002: "checkbox",
             50013: "radio", 50003: "combobox", 50004: "text", 50015: "slider", 50016: "spin"}
UIA_INVOKED, UIA_VALUE_PROP, UIA_TOGGLE_PROP = 20009, 30045, 30086
UIA_VALUE_PATTERN, UIA_TOGGLE_PATTERN, UIA_SELECTION_PATTERN = 10002, 10015, 10001
UIA_WINDOW_CT, UIA_PANE_CT = 50032, 50033
TREE_SCOPE_SUBTREE = 7


class WindowsBackend:
    name = "Windows UI Automation (comtypes)"

    def check(self):
        if sys.platform != "win32":
            return False, "the Windows backend runs only on Windows"
        try:
            sys.coinit_flags = 0  # COINIT_MULTITHREADED: UIA events arrive on worker threads, no message pump
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
        except ImportError:
            return False, "comtypes is not installed. Run: pip install comtypes   (or: pip install uiautomation)"
        except OSError as e:
            return False, f"UI Automation is not available ({e})"
        return True, "ready"

    def run(self, handle, allowed, stop):
        import ctypes
        from ctypes import wintypes
        sys.coinit_flags = 0
        import comtypes
        import comtypes.client
        UIA = comtypes.client.GetModule("UIAutomationCore.dll")
        uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        self.UIA, self.uia = UIA, uia
        self.walker = uia.ControlViewWalker
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindow.restype = wintypes.HWND
        user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        procs = {}
        backend = self

        def app_info(pid):
            if pid not in procs:
                procs[pid] = process_name(pid)
            return procs[pid]

        def from_element(kind, el, role=None):
            pid = el.CurrentProcessId
            name, ids = app_info(pid)
            if not allowed(name, ids):
                return
            handle(backend.signal(kind, el, name, ids, role))

        class FocusHandler(comtypes.COMObject):
            _com_interfaces_ = [UIA.IUIAutomationFocusChangedEventHandler]

            def HandleFocusChangedEvent(self, sender):
                try:
                    from_element("focus", sender)
                except Exception:
                    pass
                return 0

        class InvokeHandler(comtypes.COMObject):
            _com_interfaces_ = [UIA.IUIAutomationEventHandler]

            def HandleAutomationEvent(self, sender, eventId):
                try:
                    if eventId == UIA_INVOKED:
                        from_element("invoke", sender)
                except Exception:
                    pass
                return 0

        class ValueHandler(comtypes.COMObject):
            _com_interfaces_ = [UIA.IUIAutomationPropertyChangedEventHandler]

            def HandlePropertyChangedEvent(self, sender, propertyId, newValue):
                try:
                    from_element("value", sender)  # re-read through the pattern; IsPassword is checked there
                except Exception:
                    pass
                return 0

        focus_h, invoke_h, value_h = FocusHandler(), InvokeHandler(), ValueHandler()
        root = uia.GetRootElement()
        uia.AddFocusChangedEventHandler(None, focus_h)
        uia.AddAutomationEventHandler(UIA_INVOKED, root, TREE_SCOPE_SUBTREE, None, invoke_h)
        props = (ctypes.c_int * 2)(UIA_VALUE_PROP, UIA_TOGGLE_PROP)
        watched_win = None
        last = None
        try:
            while not stop.wait(0.5):
                hwnd = user32.GetForegroundWindow()
                if not hwnd:
                    continue
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                name, ids = app_info(pid.value)
                n = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                title = norm(buf.value)
                if (hwnd, title) == last:
                    continue
                last = (hwnd, title)
                if not allowed(name, ids):
                    handle({"type": "window", "app": name, "app_ids": ids})
                    continue
                # value changes: watched on the foreground window only (cheaper than the whole desktop)
                if watched_win is not None:
                    try:
                        uia.RemovePropertyChangedEventHandler(watched_win, value_h)
                    except Exception:
                        pass
                    watched_win = None
                try:
                    win = uia.ElementFromHandle(hwnd)
                    uia.AddPropertyChangedEventHandlerNativeArray(win, TREE_SCOPE_SUBTREE, None, value_h, props, 2)
                    watched_win = win
                except Exception:
                    win = None
                dialog = bool(user32.GetWindow(hwnd, 4))  # GW_OWNER: owned top-level windows are dialogs
                handle({"type": "window", "app": name, "app_ids": ids, "window": title, "dialog": dialog})
        finally:
            try:
                uia.RemoveAllEventHandlers()
            except Exception:
                pass

    def value(self, el, role):
        UIA = self.UIA
        if role in ("checkbox", "radio"):
            try:
                p = el.GetCurrentPattern(UIA_TOGGLE_PATTERN)
                if p:
                    st = p.QueryInterface(UIA.IUIAutomationTogglePattern).CurrentToggleState
                    return "checked" if st == 1 else "unchecked"
            except Exception:
                pass
        try:
            p = el.GetCurrentPattern(UIA_VALUE_PATTERN)
            if p:
                return p.QueryInterface(UIA.IUIAutomationValuePattern).CurrentValue
        except Exception:
            pass
        return None

    def signal(self, kind, el, app, ids, role=None):
        secure = bool(el.CurrentIsPassword)
        ct = el.CurrentControlType
        role = "password" if secure else (role or UIA_ROLES.get(ct, "other"))
        label = None
        try:
            lb = el.CurrentLabeledBy
            if lb:
                label = lb.CurrentName
        except Exception:
            pass
        value = None if secure or role not in FIELD_ROLES else self.value(el, role)  # never read a password field
        path, window, dialog = [], "", False
        p = self.walker.GetParentElement(el)
        for _ in range(20):
            if not p:
                break
            pct = p.CurrentControlType
            if pct == UIA_WINDOW_CT and p.CurrentNativeWindowHandle:
                window = norm(p.CurrentName)
                try:
                    dialog = bool(p.CurrentIsDialog)  # Windows 10 1703+; else the owner check above
                except Exception:
                    pass
                break
            n = norm(p.CurrentName)
            if n and pct != UIA_PANE_CT:
                path.append(n)
            p = self.walker.GetParentElement(p)
        try:
            eid = ".".join(str(x) for x in el.GetRuntimeId())
        except Exception:
            eid = f"{el.CurrentProcessId}:{el.CurrentAutomationId}:{el.CurrentName}"
        return {"type": kind, "app": app, "app_ids": ids, "window": window, "dialog": dialog, "element": eid,
                "role": role, "secure": secure, "name": norm(el.CurrentName), "label": norm(label),
                "ident": norm(el.CurrentAutomationId), "placeholder": norm(el.CurrentHelpText),
                "value": value, "path": path[::-1]}


def process_name(pid):
    """(display name, [exe name, exe stem]) for a Windows process: the exe's FileDescription, e.g.
    "Microsoft Word" for WINWORD.EXE. UNTESTED on Windows."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "", []
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return "", []
        exe = buf.value
    finally:
        k32.CloseHandle(h)
    base = os.path.basename(exe)
    desc = ""
    try:
        ver = ctypes.windll.version
        n = ver.GetFileVersionInfoSizeW(exe, None)
        if n:
            data = ctypes.create_string_buffer(n)
            ver.GetFileVersionInfoW(exe, 0, n, data)
            ptr, ln = ctypes.c_void_p(), wintypes.UINT()
            if ver.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                lang, cp = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD * 2)).contents
                key = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                if ver.VerQueryValueW(data, key, ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                    desc = ctypes.wstring_at(ptr, ln.value - 1)
    except Exception:
        pass
    stem = os.path.splitext(base)[0]
    return norm(desc) or stem, [base, stem]


# ----- Linux: AT-SPI through pyatspi. UNTESTED here: pyatspi is not installed on the build machine.

class AtspiBackend:
    name = "Linux AT-SPI (pyatspi)"

    def check(self):
        if not sys.platform.startswith("linux"):
            return False, "the AT-SPI backend runs only on Linux"
        try:
            import pyatspi  # noqa: F401
        except ImportError:
            return False, ("pyatspi is not installed. Run: sudo apt install python3-pyatspi (Debian/Ubuntu) or "
                           "sudo dnf install python3-pyatspi (Fedora), and turn on accessibility: gsettings set "
                           "org.gnome.desktop.interface toolkit-accessibility true")
        return True, "ready"

    def run(self, handle, allowed, stop):
        import pyatspi
        from gi.repository import GLib
        R = pyatspi
        roles = {R.ROLE_PUSH_BUTTON: "button", R.ROLE_TOGGLE_BUTTON: "checkbox", R.ROLE_MENU_ITEM: "menuitem",
                 R.ROLE_CHECK_MENU_ITEM: "menuitem", R.ROLE_RADIO_MENU_ITEM: "menuitem", R.ROLE_LINK: "link",
                 R.ROLE_PAGE_TAB: "tab", R.ROLE_CHECK_BOX: "checkbox", R.ROLE_RADIO_BUTTON: "radio",
                 R.ROLE_COMBO_BOX: "combobox", R.ROLE_TEXT: "text", R.ROLE_ENTRY: "text",
                 R.ROLE_SPIN_BUTTON: "spin", R.ROLE_SLIDER: "slider", R.ROLE_DATE_EDITOR: "date",
                 R.ROLE_PASSWORD_TEXT: "password"}
        windows = (R.ROLE_FRAME, R.ROLE_DIALOG, R.ROLE_WINDOW, R.ROLE_ALERT, R.ROLE_FILE_CHOOSER)

        def app_of(acc):
            try:
                a = acc.getApplication()
                name = norm(a.name)
            except Exception:
                return "", []
            ids = []
            try:
                pid = a.get_process_id()
                with open(f"/proc/{pid}/comm") as f:
                    ids.append(f.read().strip())
            except Exception:
                pass
            return name, ids

        def window_of(acc):
            p = acc
            for _ in range(40):
                if p is None:
                    break
                if p.getRole() in windows:
                    return p
                p = p.parent
            return None

        def text_of(acc, role):
            try:
                if role in ("checkbox", "radio"):
                    st = acc.getState()
                    return "checked" if st.contains(R.STATE_CHECKED) or st.contains(R.STATE_PRESSED) else "unchecked"
                if role == "combobox":
                    return norm(acc.name) or None
                try:
                    t = acc.queryText()
                    return t.getText(0, min(t.characterCount, 4000))
                except NotImplementedError:
                    pass
                try:
                    return str(acc.queryValue().currentValue)
                except NotImplementedError:
                    return None
            except Exception:
                return None

        def label_of(acc):
            try:
                for rel in acc.getRelationSet():
                    if rel.getRelationType() == R.RELATION_LABELLED_BY and rel.getNTargets():
                        return norm(rel.getTarget(0).name)
            except Exception:
                pass
            return ""

        def signal(kind, acc, app, ids):
            role = roles.get(acc.getRole(), "other")
            secure = role == "password"
            win = window_of(acc)
            path, p = [], acc.parent
            for _ in range(12):
                if p is None or p == win:
                    break
                n = norm(p.name)
                if n:
                    path.append(n)
                p = p.parent
            try:
                eid = acc.path if hasattr(acc, "path") else f"{id(acc)}"
                eid = f"{acc.getApplication().name}:{eid}"
            except Exception:
                eid = str(hash(acc))
            return {"type": kind, "app": app, "app_ids": ids, "window": norm(win.name) if win else "",
                    "dialog": bool(win and win.getRole() in (R.ROLE_DIALOG, R.ROLE_ALERT)), "element": eid,
                    "role": role, "secure": secure, "name": norm(acc.name), "label": label_of(acc),
                    "ident": norm(getattr(acc, "accessibleId", "") or ""), "placeholder": "",
                    "value": None if secure or role not in FIELD_ROLES else text_of(acc, role), "path": path[::-1]}

        def on_event(ev):
            try:
                acc = ev.source
                if acc is None:
                    return
                app, ids = app_of(acc)
                if not allowed(app, ids):
                    if ev.type.startswith("window:activate"):
                        handle({"type": "window", "app": app, "app_ids": ids})
                    return
                t = ev.type
                if t.startswith("window:activate"):
                    handle({"type": "window", "app": app, "app_ids": ids, "window": norm(acc.name),
                            "dialog": acc.getRole() in (R.ROLE_DIALOG, R.ROLE_ALERT)})
                elif t.startswith("object:state-changed:focused") and ev.detail1:
                    handle(signal("focus", acc, app, ids))
                elif t.startswith("object:text-changed") or t.startswith("object:property-change:accessible-value"):
                    handle(signal("value", acc, app, ids))
                elif t.startswith("object:state-changed:checked"):
                    handle(signal("value", acc, app, ids))
                elif (t.startswith("object:state-changed:armed") or t.startswith("object:state-changed:pressed")) \
                        and ev.detail1 and roles.get(acc.getRole()) in CLICK_ROLES:
                    handle(signal("invoke", acc, app, ids))
            except Exception:
                pass

        kinds = ["window:activate", "object:state-changed:focused", "object:text-changed:insert",
                 "object:text-changed:delete", "object:property-change:accessible-value",
                 "object:state-changed:checked", "object:state-changed:armed", "object:state-changed:pressed"]
        pyatspi.Registry.registerEventListener(on_event, *kinds)

        def check_stop():
            if stop.is_set():
                pyatspi.Registry.stop()
                return False
            return True

        GLib.timeout_add(500, check_stop)
        try:
            pyatspi.Registry.start()
        finally:
            pyatspi.Registry.deregisterEventListener(on_event, *kinds)


# ----- Linux fallback: poll the active window's title with xdotool or xprop (nav events only)

class XPollBackend:
    name = "Linux window titles (xdotool/xprop)"

    def __init__(self, which=shutil.which, interval=1.0):
        self.which, self.interval = which, interval

    def check(self):
        if not os.environ.get("DISPLAY"):
            return False, "no X display (DISPLAY is not set; on Wayland only X11 apps can be seen)"
        if not (self.which("xdotool") or self.which("xprop")):
            return False, ("neither xdotool nor xprop is installed. Run: sudo apt install xdotool (or x11-utils for "
                           "xprop). This fallback sees only which window is in front, not clicks or fields; for "
                           "those, install pyatspi.")
        return True, "ready (window changes only)"

    def sh(self, *cmd):
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
        return out.stdout if out.returncode == 0 else ""

    def active(self):
        """(app name, ids, window title) of the active window, or None."""
        wid = x_active_window(self.which)
        if not wid:
            return None
        title, pid, wm_class = "", None, []
        if self.which("xprop"):
            out = self.sh("xprop", "-id", wid, "_NET_WM_NAME", "WM_NAME", "_NET_WM_PID", "WM_CLASS")
            for line in out.splitlines():
                key, _, val = line.partition("=")
                key = key.split("(")[0].strip()
                strings = re.findall(r'"((?:[^"\\]|\\.)*)"', val)
                if key == "_NET_WM_NAME" and strings:
                    title = strings[0]
                elif key == "WM_NAME" and strings and not title:
                    title = strings[0]
                elif key == "_NET_WM_PID" and val.strip().isdigit():
                    pid = int(val.strip())
                elif key == "WM_CLASS":
                    wm_class = strings
        else:
            title = self.sh("xdotool", "getwindowname", wid).strip()
            p = self.sh("xdotool", "getwindowpid", wid).strip()
            pid = int(p) if p.isdigit() else None
        ids = list(wm_class)
        if pid:
            try:
                with open(f"/proc/{pid}/comm") as f:
                    ids.append(f.read().strip())
            except OSError:
                pass
        name = wm_class[-1] if wm_class else (ids[0] if ids else "")
        return (name, [i for i in ids if i], norm(title)) if name else None

    def run(self, handle, allowed, stop):
        last = None
        while not stop.is_set():
            try:
                got = self.active()
            except (OSError, subprocess.SubprocessError):
                got = None
            if got and got != last:
                last = got
                name, ids, title = got
                if allowed(name, ids):
                    handle({"type": "window", "app": name, "app_ids": ids, "window": title})
                else:
                    handle({"type": "window", "app": name, "app_ids": ids})
            stop.wait(self.interval)


BACKENDS = {"mac": MacBackend, "windows": WindowsBackend, "atspi": AtspiBackend, "xprop": XPollBackend}


def pick_backend(choice="auto"):
    """(backend or None, report lines)."""
    if choice != "auto":
        order = [choice]
    elif sys.platform == "darwin":
        order = ["mac"]
    elif sys.platform == "win32":
        order = ["windows"]
    else:
        order = ["atspi", "xprop"]
    report = []
    for key in order:
        b = BACKENDS[key]()
        ok, msg = b.check()
        report.append(f"{b.name}: {msg}")
        if ok:
            return b, report
    return None, report


# ---------------------------------------------------------------- running

class Watcher:
    def __init__(self, backend, settings, sender=None, dry_run=False, out=None):
        self.backend, self.settings, self.sender, self.dry_run = backend, settings, sender, dry_run
        self.out = out or sys.stdout
        self.stop = threading.Event()
        self.recorder = Recorder(settings, self.sink, shooter=Shooter(settings.shots_dir))

    def sink(self, ev):
        if self.dry_run:
            print(json.dumps(ev), file=self.out, flush=True)
        elif self.sender:
            self.sender.put(ev)

    def run(self):
        t = None
        if self.sender and not self.dry_run:
            t = threading.Thread(target=self.sender.run, args=(self.stop,), daemon=True)
            t.start()
        try:
            self.backend.run(self.recorder.handle, self.recorder.allowed, self.stop)
        finally:
            self.stop.set()
            with self.recorder.lock:
                self.recorder._commit()
            if t:
                t.join(timeout=5)
            if self.sender and not self.dry_run:
                self.sender.close()


def take(args, flag, default=None, has_value=True):
    if flag not in args:
        return default
    i = args.index(flag)
    if not has_value:
        del args[i]
        return True
    if i + 1 >= len(args):
        raise SystemExit(f"{flag} needs a value")
    v = args[i + 1]
    del args[i:i + 2]
    return v


def describe(settings):
    cfg = settings.config()
    apps = cfg.get("apps") or []
    lines = [f"settings: {settings.config_path}",
             "apps watched: " + (", ".join(apps) if apps else "none yet (add one with --allow \"App Name\")"),
             f"screenshots: {'on' if cfg.get('screenshots') else 'off'}"
             + (" (active window only)" if cfg.get("screenshots") and cfg.get("screenshot_window_only") else "")]
    until = settings.paused_until()
    if until is None:
        lines.append("paused: no")
    elif until == 0:
        lines.append(f"paused: until resumed (delete {settings.pause_path} or run --resume)")
    else:
        lines.append("paused: until " + datetime.datetime.fromtimestamp(until).strftime("%H:%M"))
    return "\n".join(lines)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    records = take(args, "--records")
    settings = Settings(records)
    allow, disallow = take(args, "--allow"), take(args, "--disallow")
    if allow or disallow:
        cfg = dict(settings.config())
        apps = [a for a in cfg.get("apps") or [] if app_key(a) != app_key(allow or disallow)]
        if allow:
            apps.append(norm(allow))
        cfg["apps"] = apps
        settings.save(cfg)
        print(describe(settings))
        return 0
    pause = take(args, "--pause")
    if pause is not None:
        try:
            minutes = float(pause)
        except ValueError:
            raise SystemExit("--pause takes minutes, e.g. --pause 60 (0 = until --resume)")
        settings.pause(minutes)
        print(describe(settings))
        return 0
    if take(args, "--resume", has_value=False):
        settings.resume()
        print(describe(settings))
        return 0
    if take(args, "--apps", has_value=False):
        print(describe(settings))
        return 0
    choice = take(args, "--backend", "auto")
    if choice != "auto" and choice not in BACKENDS:
        raise SystemExit(f"--backend is one of auto, {', '.join(BACKENDS)}")
    check = take(args, "--check", has_value=False)
    dry = take(args, "--dry-run", has_value=False)
    server = take(args, "--server", "http://127.0.0.1:8740")
    token = take(args, "--token") or os.environ.get("POS_WATCH_TOKEN", "")
    device = take(args, "--device") or socket.gethostname()
    interval = float(take(args, "--interval", "10"))
    if args:
        raise SystemExit(f"unknown argument: {args[0]} (see --help)")
    backend, report = pick_backend(choice)
    if check:
        print("\n".join(report))
        print(describe(settings))
        return 0 if backend else 2
    if backend is None:
        log("no way to watch desktop apps on this computer yet:\n  " + "\n  ".join(report))
        return 2
    if not dry and not token:
        log("no token: nothing is sent without one. Pass --token (or set POS_WATCH_TOKEN), or use --dry-run.")
        return 2
    sender = None if dry else Sender(server, token, device, interval,
                                     spool=os.path.join(settings.records, "watch_desktop.queue.jsonl"))
    w = Watcher(backend, settings, sender, dry_run=dry)
    log(f"watching with {backend.name}" + (" (dry run: printing, not sending)" if dry else f", sending to {server}"))
    log(describe(settings).replace("\n", "; "))

    def on_signal(signum, frame):
        w.stop.set()
    for s in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(s, on_signal)
        except (ValueError, OSError, AttributeError):
            pass
    try:
        w.run()
    except KeyboardInterrupt:
        w.stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
