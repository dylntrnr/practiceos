#!/usr/bin/env python3
"""Act in an app that has no API, through the screen: look with a screenshot, act with a short plan.

  screen.py shot [--window]        a screenshot in records/screens/; prints its path, to look at with `read`.
                                   Always allowed: looking is not acting.
  screen.py plan <job> <plan.json> run a plan of clicks and keys as ONE action of <job>, gated by its stage:
                                   shadow records it, draft queues it (approval runs it), do runs it.
  screen.py doctor                 what this computer has and lacks to drive the screen

A plan:
  {"goal": "Save the new chart in EMA",
   "steps": [{"do": "click", "x": 812, "y": 604, "why": "Save button"},
             {"do": "type", "text": "Smith", "why": "Last name field"},
             {"do": "key", "keys": "cmd+s"},
             {"do": "wait", "seconds": 1},
             {"do": "check", "expect": "Patient saved"}]}

Coordinates are pixels of a full-screen `shot`. "cmd" is the shortcut key of the OS (Command on a Mac, Ctrl
elsewhere). The plan ends with a check: a screenshot the agent reads to see that `expect` is on screen.
Each run leaves records/screens/<plan-id>/: plan.json, a screenshot after each click, type and check, and log.jsonl.

It refuses: more than 50 steps, a type step whose text or field looks like a secret, keys it does not know.
POS_SCREEN_BACKEND=fake (for tests) writes the actions to POS_SCREEN_FAKE_LOG and makes 1x1 screenshots.
"""
import datetime
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import time
import uuid
import zlib

from practiceos import kit
from practiceos.observe import SECRET  # the regex that keeps secrets out of what the watcher records

MAX_STEPS = 50
MAX_WAIT = 30
MAX_TEXT = 2000
# a value shaped like a credential: API keys and tokens, long unbroken base64
CREDENTIAL = re.compile(r"\b(sk-|ghp_|gho_|github_pat_|xox[abposr]-|AKIA|ASIA)[A-Za-z0-9_\-]{8,}|[A-Za-z0-9+/_\-]{32,}={0,2}")
STEP_FIELDS = {
    "click": ({"x", "y", "why"}, {"do", "x", "y", "why", "button", "double"}),
    "type": ({"text"}, {"do", "text", "why"}),
    "key": ({"keys"}, {"do", "keys", "why"}),
    "wait": ({"seconds"}, {"do", "seconds", "why"}),
    "check": ({"expect"}, {"do", "expect", "why"}),
}
KEYS = {  # portable name -> (xdotool, macOS key code or modifier, Windows virtual key)
    "cmd": ("ctrl", "command", 0x11), "ctrl": ("ctrl", "control", 0x11), "alt": ("alt", "option", 0x12),
    "shift": ("shift", "shift", 0x10), "super": ("super", "command", 0x5B),
    "enter": ("Return", 36, 0x0D), "tab": ("Tab", 48, 0x09), "esc": ("Escape", 53, 0x1B),
    "backspace": ("BackSpace", 51, 0x08), "delete": ("Delete", 117, 0x2E), "space": ("space", 49, 0x20),
    "up": ("Up", 126, 0x26), "down": ("Down", 125, 0x28), "left": ("Left", 123, 0x25), "right": ("Right", 124, 0x27),
    "home": ("Home", 115, 0x24), "end": ("End", 119, 0x23), "pageup": ("Prior", 116, 0x21),
    "pagedown": ("Next", 121, 0x22),
    **{f"f{n}": (f"F{n}", c, 0x6F + n) for n, c in
       zip(range(1, 13), (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111))},
}
ALIASES = {"return": "enter", "escape": "esc", "control": "ctrl", "command": "cmd", "option": "alt", "win": "super",
           "meta": "super", "del": "delete", "pgup": "pageup", "pgdn": "pagedown"}
MODIFIERS = ("cmd", "ctrl", "alt", "shift", "super")
X_PUNCT = {"/": "slash", "\\": "backslash", ".": "period", ",": "comma", ";": "semicolon", "'": "apostrophe",
           "-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright", "`": "grave", "+": "plus"}


# ---------- the plan: checked before anything is written, recorded or done ----------

def secret_like(text):
    return bool(SECRET.search(text) or CREDENTIAL.search(text))


def key_names(keys):
    """'cmd+shift+s' -> ['cmd', 'shift', 's'], or SystemExit for a key this script cannot press everywhere."""
    names = []
    for k in keys.split("+") if keys != "+" else ["+"]:
        k = ALIASES.get(k.strip().lower(), k.strip().lower())
        if k not in KEYS and not (len(k) == 1 and k.isprintable() and k != " "):
            raise SystemExit(f"unknown key {k!r} in {keys!r}: use one character, or {', '.join(sorted(KEYS))}")
        names.append(k)
    if not names or all(k in MODIFIERS for k in names):
        raise SystemExit(f"keys {keys!r} press no key, only modifiers")
    return names


def validate(plan):
    """The plan as given, or SystemExit saying what is wrong. Nothing is written before it passes."""
    kit.check(plan, required=("goal", "steps"), allowed={"goal", "steps", "app"}, what="plan")
    steps = plan["steps"]
    if not isinstance(steps, list) or not steps:
        raise SystemExit("plan: steps must be a non-empty list")
    if len(steps) > MAX_STEPS:
        raise SystemExit(f"plan has {len(steps)} steps; at most {MAX_STEPS}. Keep a plan to one form and one save, "
                         "check, then plan the next part. Nothing was done.")
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict) or s.get("do") not in STEP_FIELDS:
            raise SystemExit(f"step {i}: \"do\" must be one of {', '.join(STEP_FIELDS)}")
        required, allowed = STEP_FIELDS[s["do"]]
        kit.check(s, required=required, allowed=allowed, what=f"step {i} ({s['do']})")
        if s["do"] == "click":
            if not all(isinstance(s[c], int) and not isinstance(s[c], bool) and s[c] >= 0 for c in ("x", "y")):
                raise SystemExit(f"step {i}: x and y are whole pixels of a full-screen shot")
            if s.get("button", "left") not in ("left", "right"):
                raise SystemExit(f"step {i}: button is left or right")
        elif s["do"] == "type":
            if not isinstance(s["text"], str) or len(s["text"]) > MAX_TEXT:
                raise SystemExit(f"step {i}: text is a string of at most {MAX_TEXT} characters")
            if secret_like(s["text"]) or secret_like(str(s.get("why", ""))):
                raise SystemExit(f"step {i}: refused: this looks like typing a secret (a password, token, key or "
                                 "code), or into a field for one. practiceOS never types credentials; a person "
                                 "signs in. If it is an ordinary word the check mistook, rephrase it. Nothing was done.")
        elif s["do"] == "key":
            key_names(str(s["keys"]))
        elif s["do"] == "wait":
            if not isinstance(s["seconds"], (int, float)) or not 0 < s["seconds"] <= MAX_WAIT:
                raise SystemExit(f"step {i}: wait 0 to {MAX_WAIT} seconds")
    if steps[-1]["do"] != "check":
        raise SystemExit("plan: end with a check step that says what should be on screen when it worked")
    return plan


# ---------- backends: each does click, type, key and shot on one OS ----------

class Missing(SystemExit):
    pass


def run(cmd, what, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)
    except FileNotFoundError:
        raise SystemExit(f"{what}: {cmd[0]} is not installed")
    if p.returncode:
        raise SystemExit(f"{what} failed ({cmd[0]} exit {p.returncode}): {(p.stderr or p.stdout).strip()[:400]}")
    return p.stdout


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24]) if head[:8] == b"\x89PNG\r\n\x1a\n" else (None, None)


def png_1x1():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b""))


class Fake:
    """For tests: each action is a line in POS_SCREEN_FAKE_LOG; each screenshot is a white 1x1 PNG."""
    name = "fake"

    def __init__(self):
        self.log = os.environ.get("POS_SCREEN_FAKE_LOG") or kit.records("screens", "fake-actions.jsonl")

    def missing(self, acting=True):
        return []

    def _write(self, rec):
        with open(self.log, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def click(self, x, y, button="left", double=False):
        self._write({"do": "click", "x": x, "y": y, "button": button, "double": double})

    def type(self, text):
        self._write({"do": "type", "text": text})

    def key(self, names):
        self._write({"do": "key", "keys": names})

    def shot(self, path, window=False):
        with open(path, "wb") as f:
            f.write(png_1x1())
        return None


class Linux:
    """X11: xdotool for the mouse and keys; ImageMagick's `import`, or scrot, for screenshots."""
    name = "linux"
    window = False

    def missing(self, acting=True):
        out = []
        if not os.environ.get("DISPLAY"):
            out.append("an X display: DISPLAY is not set" + (
                ". This is a Wayland session, where xdotool cannot drive other apps' windows: log in with "
                "\"Ubuntu on Xorg\" (or your desktop's X11 session)" if os.environ.get("WAYLAND_DISPLAY") else
                ". Run this in the desktop session of the computer whose screen it drives"))
        if (acting or self.window) and not shutil.which("xdotool"):
            out.append("xdotool: sudo apt install xdotool (Fedora: sudo dnf install xdotool)")
        if not (shutil.which("import") or shutil.which("scrot")):
            out.append("a screenshot tool: sudo apt install imagemagick, or sudo apt install scrot")
        return out

    def click(self, x, y, button="left", double=False):
        run(["xdotool", "mousemove", "--sync", str(x), str(y), "click", "--repeat", "2" if double else "1",
             "3" if button == "right" else "1"], "click")

    def type(self, text):
        run(["xdotool", "type", "--delay", "30", "--", text], "type")

    def key(self, names):
        run(["xdotool", "key", "--clearmodifiers",
             "+".join(KEYS[k][0] if k in KEYS else X_PUNCT.get(k, k) for k in names)], "key")

    def shot(self, path, window=False):
        if window:
            wid = run(["xdotool", "getactivewindow"], "active window").strip()
            if shutil.which("import"):
                run(["import", "-window", wid, path], "screenshot")
            else:
                run(["scrot", "-u", "-o", path], "screenshot")
            geo = dict(line.split("=", 1) for line in
                       run(["xdotool", "getwindowgeometry", "--shell", wid], "window position").split())
            return int(geo.get("X", 0)), int(geo.get("Y", 0))
        if shutil.which("import"):
            run(["import", "-window", "root", path], "screenshot")
        else:
            run(["scrot", "-o", path], "screenshot")
        return None


class Mac:
    """macOS: screencapture for screenshots; cliclick for the mouse when installed, else AppleScript.
    Needs Screen Recording and Accessibility for the terminal (System Settings > Privacy & Security)."""
    name = "macos"
    scale = None

    def missing(self, acting=True):
        out = [] if shutil.which("screencapture") and shutil.which("osascript") else ["screencapture and osascript (part of macOS)"]
        return out

    def osa(self, script, *args, what="AppleScript"):
        cmd = ["osascript"]
        for line in script.strip().splitlines():
            cmd += ["-e", line.strip()]
        try:
            return run(cmd + ["--", *map(str, args)], what)
        except SystemExit as e:
            raise SystemExit(f"{e}. If macOS refused, allow this terminal (or Python) under System Settings > "
                             "Privacy & Security > Accessibility and > Screen Recording, then try again.")

    def points(self, x, y):
        """Screenshots are in pixels (2x on Retina); clicks are in points."""
        if self.scale is None:
            self.scale = float(os.environ.get("POS_SCREEN_SCALE") or 0) or self._scale()
        return round(x / self.scale), round(y / self.scale)

    def _scale(self):
        tmp = kit.records("screens", f".scale-{uuid.uuid4().hex[:6]}.png")
        try:
            run(["screencapture", "-x", "-m", tmp], "screenshot")
            px = png_size(tmp)[0]
            bounds = self.osa('tell application "Finder" to get bounds of window of desktop', what="screen size")
            pt = int(bounds.split(",")[2])
            return (px / pt) if px and pt else 1.0
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def click(self, x, y, button="left", double=False):
        x, y = self.points(x, y)
        if shutil.which("cliclick"):
            run(["cliclick", f"{'rc' if button == 'right' else 'dc' if double else 'c'}:{x},{y}"], "click")
            return
        if button == "right":
            raise SystemExit("a right click needs cliclick on macOS: brew install cliclick")
        self.osa("""on run argv
                    tell application "System Events" to click at {(item 1 of argv) as integer, (item 2 of argv) as integer}
                    end run""", x, y, what="click")
        if double:
            self.osa("""on run argv
                        tell application "System Events" to click at {(item 1 of argv) as integer, (item 2 of argv) as integer}
                        end run""", x, y, what="click")

    def type(self, text):
        for n, part in enumerate(text.split("\n")):
            if n:
                self.key(["enter"])
            if part:
                self.osa("""on run argv
                            tell application "System Events" to keystroke (item 1 of argv)
                            end run""", part, what="type")

    def key(self, names):
        mods = [KEYS[k][1] + " down" for k in names if k in MODIFIERS]
        main = [k for k in names if k not in MODIFIERS][-1]
        using = f" using {{{', '.join(mods)}}}" if mods else ""
        if main in KEYS:
            self.osa(f'tell application "System Events" to key code {KEYS[main][1]}{using}', what="key")
        else:
            self.osa(f"""on run argv
                         tell application "System Events" to keystroke (item 1 of argv){using}
                         end run""", main, what="key")

    def shot(self, path, window=False):
        if window:
            b = self.osa("""tell application "System Events"
                            set p to first application process whose frontmost is true
                            set {x, y} to position of front window of p
                            set {w, h} to size of front window of p
                            end tell
                            return (x as text) & "," & (y as text) & "," & (w as text) & "," & (h as text)""",
                         what="front window")
            x, y, w, h = (int(float(v)) for v in b.strip().split(","))
            run(["screencapture", "-x", f"-R{x},{y},{w},{h}", path], "screenshot")
            return x, y
        run(["screencapture", "-x", "-m", path], "screenshot")
        return None


WIN_HELPER = r'''
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class PosInput {
  [StructLayout(LayoutKind.Sequential)] public struct MOUSEINPUT { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Sequential)] public struct KEYBDINPUT { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public IntPtr dwExtraInfo; }
  [StructLayout(LayoutKind.Explicit)] public struct UNION { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
  [StructLayout(LayoutKind.Sequential)] public struct INPUT { public uint type; public UNION u; }
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll", SetLastError=true)] static extern uint SendInput(uint n, INPUT[] i, int size);
  [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  static void Send(INPUT i) { if (SendInput(1, new INPUT[] { i }, Marshal.SizeOf(typeof(INPUT))) != 1) throw new Exception("SendInput was blocked (a window of higher integrity, or the lock screen?)"); }
  static void Mouse(uint f) { INPUT i = new INPUT(); i.type = 0; i.u.mi.dwFlags = f; Send(i); }
  public static void Click(int x, int y, bool right, int times) {
    SetCursorPos(x, y); System.Threading.Thread.Sleep(50);
    for (int k = 0; k < times; k++) { Mouse(right ? 0x0008u : 0x0002u); Mouse(right ? 0x0010u : 0x0004u); }
  }
  public static void Key(ushort vk, bool up) { INPUT i = new INPUT(); i.type = 1; i.u.ki.wVk = vk; i.u.ki.dwFlags = up ? 2u : 0u; Send(i); }
  public static void Text(string s) {
    foreach (char c in s) {
      if (c == '\r') continue;
      if (c == '\n') { Key(0x0D, false); Key(0x0D, true); continue; }
      foreach (bool up in new bool[] { false, true }) { INPUT i = new INPUT(); i.type = 1; i.u.ki.wScan = c; i.u.ki.dwFlags = 4u | (up ? 2u : 0u); Send(i); }
    }
  }
}
"@
[PosInput]::SetProcessDPIAware() | Out-Null
function Arg($n) { [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($n)) }
'''


class Windows:
    """Windows: PowerShell with System.Windows.Forms for screenshots and user32 SendInput (via Add-Type) for input.
    Coordinates are physical pixels of the primary screen."""
    name = "windows"

    def ps(self):
        return shutil.which("powershell") or shutil.which("powershell.exe") or shutil.which("pwsh")

    def missing(self, acting=True):
        return [] if self.ps() else ["Windows PowerShell (powershell.exe), part of Windows: check that it is on PATH"]

    def call(self, body, what, **args):
        import base64
        sets = "".join(f"${k} = Arg '{base64.b64encode(str(v).encode()).decode()}'\n" for k, v in args.items())
        script = "$ErrorActionPreference = 'Stop'\n" + WIN_HELPER + sets + body
        return run([self.ps(), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                    base64.b64encode(script.encode("utf-16-le")).decode()], what)

    def click(self, x, y, button="left", double=False):
        self.call(f"[PosInput]::Click([int]$x, [int]$y, ${'true' if button == 'right' else 'false'}, "
                  f"{2 if double else 1})", "click", x=x, y=y)

    def type(self, text):
        self.call("[PosInput]::Text($t)", "type", t=text)

    def key(self, names):
        # a named key has its virtual key; a character gets the one of this keyboard layout from VkKeyScan
        codes = [str(KEYS[k][2]) if k in KEYS else f"([P.K]::VkKeyScan([char]{ord(k)}) -band 0xFF)" for k in names]
        body = ("Add-Type -Name K -Namespace P -MemberDefinition "
                "'[DllImport(\"user32.dll\")] public static extern short VkKeyScan(char c);'\n")
        self.call(body + "\n".join([f"[PosInput]::Key({c}, $false)" for c in codes] +
                                   [f"[PosInput]::Key({c}, $true)" for c in reversed(codes)]), "key")

    def shot(self, path, window=False):
        if window:
            out = self.call("""$r = New-Object PosInput+RECT
[PosInput]::GetWindowRect([PosInput]::GetForegroundWindow(), [ref]$r) | Out-Null
$w = $r.Right - $r.Left; $h = $r.Bottom - $r.Top
$bmp = New-Object System.Drawing.Bitmap $w, $h
$g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($r.Left, $r.Top, 0, 0, $bmp.Size)
$bmp.Save($p, [System.Drawing.Imaging.ImageFormat]::Png); "$($r.Left),$($r.Top)" """, "screenshot", p=path)
            x, y = out.strip().splitlines()[-1].split(",")
            return int(x), int(y)
        self.call("""$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
$g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
$bmp.Save($p, [System.Drawing.Imaging.ImageFormat]::Png)""", "screenshot", p=path)
        return None


def backend():
    name = os.environ.get("POS_SCREEN_BACKEND") or {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}.get(
        platform.system(), "")
    b = {"fake": Fake, "linux": Linux, "macos": Mac, "windows": Windows}.get(name)
    if not b:
        raise SystemExit(f"no screen backend for {platform.system()!r} (POS_SCREEN_BACKEND={name!r}): "
                         "use linux, macos or windows")
    return b()


def ready(b, acting=True, window=False):
    b.window = window
    need = b.missing(acting)
    if need:
        raise Missing(f"screen.py ({b.name}) needs:\n" + "\n".join(f"  - {n}" for n in need) +
                      "\nNothing was done.")
    return b


# ---------- commands ----------

def screens(*parts):
    d = os.path.join(kit.RECORDS, "screens", *parts)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def take(b, path, window=False):
    origin = b.shot(path, window)
    os.chmod(path, 0o600)
    return origin


def shot(window=False):
    b = ready(backend(), acting=False, window=window)
    path = os.path.join(screens(), f"shot-{datetime.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}.png")
    origin = take(b, path, window)
    kit.audit("screen.shot", None, file=os.path.relpath(path, kit.HOME), window=window)
    w, h = png_size(path)
    print(path)
    print(f"{w}x{h} pixels" + (f"; this window's top-left is at ({origin[0]},{origin[1]}) on screen: add it to "
                               "what you measure here, or plan from a full-screen shot" if origin else "") +
          ". Look at it with `read`.")


def queued_plan(item_id):
    from practiceos import ladder
    it = next((i for i in ladder.items("queue") if i["id"] == item_id), None)
    try:
        return json.loads(it["detail"]) if it else None
    except ValueError:
        return None


def plan(job, path):
    with open(path) as f:
        try:
            p = json.load(f)
        except ValueError as e:
            raise SystemExit(f"{path} is not JSON: {e}")
    validate(p)
    from practiceos import ladder
    if job not in ladder.jobs():
        raise SystemExit(f"no job {job!r}: a plan acts for one of {', '.join(ladder.jobs())}")
    approved = os.environ.get("POS_APPROVED")
    root = os.path.realpath(os.path.join(kit.RECORDS, "screens"))
    here = os.path.dirname(os.path.realpath(path))
    if approved:
        # a person approved this queued plan: it runs in the folder it was queued in, exactly as they saw it
        if os.path.dirname(here) != root or queued_plan(approved) != p:
            raise SystemExit(f"the plan in {path} is not the one approved as {approved}: nothing was done")
        pid, d = os.path.basename(here), here
    else:
        pid = f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        d = screens(pid)
        with open(os.path.join(d, "plan.json"), "w") as f:
            json.dump(p, f, indent=1)
        os.chmod(os.path.join(d, "plan.json"), 0o600)
    # what an approval re-runs is the copy in records/, not a file that may change after a person saw it
    sys.argv = [os.path.abspath(__file__), "plan", job, os.path.join(d, "plan.json")]
    if not kit.act(job, p["goal"], p):
        print(f"plan {pid}: {len(p['steps'])} steps, in {d}")
        return
    execute(job, p, pid, d)


def execute(job, p, pid, d):
    b = ready(backend())
    log = open(os.path.join(d, "log.jsonl"), "a")
    os.chmod(log.name, 0o600)

    def note(rec):
        log.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), **rec}) + "\n")
        log.flush()

    checks, n, result = [], len(p["steps"]), "stopped before the first step"
    try:
        before = os.path.join(d, "00-before.png")
        take(b, before)
        note({"step": 0, "do": "before", "shot": os.path.basename(before)})
        for i, s in enumerate(p["steps"], 1):
            img = None
            try:
                if s["do"] == "click":
                    b.click(s["x"], s["y"], s.get("button", "left"), bool(s.get("double")))
                elif s["do"] == "type":
                    b.type(s["text"])
                elif s["do"] == "key":
                    b.key(key_names(s["keys"]))
                elif s["do"] == "wait":
                    time.sleep(s["seconds"])
                if s["do"] in ("click", "type", "check"):
                    time.sleep(float(os.environ.get("POS_SCREEN_SETTLE", "0.3")))
                    img = os.path.join(d, f"{i:02d}-{s['do']}.png")
                    take(b, img)
            except (SystemExit, Exception) as e:
                note({"step": i, **s, "ok": False, "error": str(e)})
                result = f"failed at step {i}: {e}"
                raise SystemExit(f"plan {pid} stopped at step {i} of {n} ({s['do']}): {e}\nSteps before it were done. "
                                 f"Take a fresh shot, look at what the screen shows now, then plan again. "
                                 f"Log: {os.path.join(d, 'log.jsonl')}")
            note({"step": i, **s, "ok": True, **({"shot": os.path.basename(img)} if img else {})})
            what = {"click": lambda: f"click ({s['x']},{s['y']}) {s.get('why', '')}",
                    "type": lambda: f"type {len(s['text'])} characters" + (f" into {s['why']}" if s.get("why") else ""),
                    "key": lambda: f"key {s['keys']}", "wait": lambda: f"wait {s['seconds']}s",
                    "check": lambda: f"check: {s['expect']}"}[s["do"]]()
            print(f"{i}/{n} {what}" + (f" -> {img}" if img else ""))
            if s["do"] == "check":
                checks.append((s["expect"], img))
        result = "done"
    finally:
        log.close()
        kit.audit("screen.plan", None, job=job, plan=pid, goal=p["goal"][:200], steps=n, result=result,
                  **({"approved": os.environ["POS_APPROVED"]} if os.environ.get("POS_APPROVED") else {}))
    print(f"plan {pid}: {n} steps done. Screenshots and log.jsonl in {d}")
    for expect, img in checks:
        print(f"VERIFY: read {img} and confirm that this is visible: {expect!r}. If it is not, the plan did not "
              "work: take a fresh shot, look again, and plan the fix.")


def doctor():
    b = backend()
    for acting, what in ((False, "look (shot)"), (True, "act (plan)")):
        b.window = False
        need = b.missing(acting)
        print(f"{b.name}: {what}: " + ("ready" if not need else "needs " + "; ".join(need)))
    if b.name == "macos" and not shutil.which("cliclick"):
        print("macos: clicks go through AppleScript; for steadier clicks: brew install cliclick")


if __name__ == "__main__":
    os.umask(0o077)  # screenshots can show anything on screen, patients included
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "shot":
        shot("--window" in a[1:])
    elif a[0] == "plan" and len(a) == 3:
        plan(a[1], a[2])
    elif a[0] == "doctor":
        doctor()
    else:
        sys.exit(__doc__)
