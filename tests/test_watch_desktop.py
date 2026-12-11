"""Tests for the desktop watcher: standard library only, no OS accessibility API needed.

    python3 -m unittest tests.test_watch_desktop
"""
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from practiceos import watch_desktop as wd  # noqa: E402

KEYS = {"at", "kind", "host", "path", "title", "label", "value", "fields"}


def read(path):
    with open(path) as f:
        return f.read()


EMA = {"app": "ModMed EMA", "app_ids": ["ema.exe"]}


def sig(type_, window="Patient Chart", **kw):
    return {"type": type_, **EMA, "window": window, **kw}


class FakeBackend:
    """Plays a scripted stream of UI signals. A callable in the script is run instead (e.g. to pause)."""
    name = "fake"

    def __init__(self, script):
        self.script = script
        self.asked = []

    def check(self):
        return True, "ready"

    def run(self, handle, allowed, stop):
        for item in self.script:
            if callable(item):
                item()
                continue
            self.asked.append((item.get("app"), allowed(item.get("app"), item.get("app_ids") or ())))
            handle(item)


class Server:
    """A tiny /v1/observe that records what it gets. `fail` = how many requests to answer with 500 first."""

    def __init__(self, fail=0):
        self.posts, self.fail = [], fail
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                if outer.fail > 0:
                    outer.fail -= 1
                    self.send_response(500)
                    self.end_headers()
                    return
                outer.posts.append({"path": self.path, "auth": self.headers.get("authorization"),
                                    "ctype": self.headers.get("content-type"), "body": json.loads(body)})
                data = json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pos-watch-")
        self.settings = wd.Settings(self.dir)
        self.settings.save({"apps": ["ModMed EMA", "Microsoft Word"]})
        self.logs, self._log = [], wd.log
        wd.log = self.logs.append  # keep test output quiet; the messages are checked where it matters

    def tearDown(self):
        wd.log = self._log
        shutil.rmtree(self.dir, ignore_errors=True)

    def play(self, script, settings=None, shooter=None):
        out = []
        rec = wd.Recorder(settings or self.settings, out.append, shooter=shooter)
        FakeBackend(script).run(rec.handle, rec.allowed, threading.Event())
        with rec.lock:
            rec._commit()
        return out


SCRIPT = [
    sig("window"),
    sig("focus", element="e1", role="text", label="Member ID", value="", path=["Insurance"]),
    sig("value", element="e1", role="text", label="Member ID", value="X"),
    sig("value", element="e1", role="text", label="Member ID", value="XJ55120", path=["Insurance"]),
    # a password field: the backend says secure; even a value it (wrongly) passed must not come out
    sig("focus", element="e2", role="password", secure=True, label="Portal password", value="hunter2"),
    sig("value", element="e2", role="password", secure=True, label="Portal password", value="hunter22"),
    # the same, flagged only by the secure bit (e.g. AXSecureTextField reported with a plain text role)
    sig("focus", element="e2b", role="text", secure=True, label="PIN", value=""),
    sig("value", element="e2b", role="text", secure=True, label="PIN", value="9911"),
    # a sensitive label: the label is kept, the value is not
    sig("focus", element="e3", role="text", label="Patient SSN", value=""),
    sig("value", element="e3", role="text", label="Patient SSN", value="123-45-6789"),
    sig("focus", element="e4", role="text", label="Notes", value=""),
    sig("value", element="e4", role="text", label="Notes", value="n" * 500),
    sig("invoke", element="b1", role="button", name="Save", dialog=True, path=["Insurance"],
        x=412, y=88, keys="XJ55120"),  # coordinates and keys from a buggy backend: must never come out
    # an app not on the list
    {"type": "window", "app": "Outlook", "app_ids": ["OUTLOOK.EXE"], "window": "Inbox - Outlook"},
    {"type": "focus", "app": "Outlook", "window": "Inbox", "element": "o1", "role": "text", "label": "To",
     "value": ""},
    {"type": "value", "app": "Outlook", "window": "Inbox", "element": "o1", "role": "text", "label": "To",
     "value": "someone@example.com"},
    {"type": "invoke", "app": "Outlook", "window": "Inbox", "element": "o2", "role": "button", "name": "Send"},
    # back to a watched app, by its other name (exe), in another window
    {"type": "window", "app": "Word", "app_ids": ["WINWORD.EXE"], "window": "referral.docx - Word"},
    {"type": "invoke", "app": "Word", "app_ids": ["WINWORD.EXE"], "window": "referral.docx - Word",
     "element": "m1", "role": "menuitem", "name": "Print"},
]


class RecorderTest(Base):
    def setUp(self):
        super().setUp()
        self.settings.save({"apps": ["ModMed EMA", "Microsoft Word", "winword.exe"]})

    def test_scripted_stream(self):
        out = self.play(SCRIPT)
        self.assertTrue(all(set(e) == KEYS for e in out), out)
        kinds = [(e["kind"], e["host"], e["label"]) for e in out]
        self.assertEqual(kinds, [
            ("nav", "app:ModMed EMA", None),
            ("input", "app:ModMed EMA", "Member ID"),
            ("input", "app:ModMed EMA", "Patient SSN"),
            ("input", "app:ModMed EMA", "Notes"),
            ("click", "app:ModMed EMA", "Save"),
            ("submit", "app:ModMed EMA", "Save"),
            ("nav", "app:Word", None),
            ("click", "app:Word", "Print"),
        ])
        nav, member, ssn, notes, click, submit = out[:6]
        self.assertEqual(nav["path"], "/Patient Chart")
        self.assertEqual(nav["title"], "Patient Chart")
        self.assertEqual(member["value"], "XJ55120")  # one input per field, on leaving it, with the last value
        self.assertEqual(member["path"], "/Patient Chart/Insurance")
        self.assertEqual(ssn["value"], "[not recorded]")
        self.assertEqual(len(notes["value"]), 200)
        self.assertEqual(click["path"], "/Patient Chart/Insurance")
        self.assertIsNone(click["value"])
        self.assertIsNone(click["fields"])
        self.assertEqual(submit["fields"], {"Member ID": "XJ55120", "Patient SSN": "[not recorded]",
                                            "Notes": "n" * 200})

    def test_password_absent_everywhere(self):
        blob = json.dumps(self.play(SCRIPT))
        for secret in ("hunter2", "Portal password", "9911", "PIN", "123-45-6789"):
            self.assertNotIn(secret, blob)

    def test_no_coordinates_or_keys(self):
        blob = json.dumps(self.play(SCRIPT))
        self.assertNotIn("412", blob)
        self.assertNotIn('"x"', blob)
        self.assertNotIn("keys", blob)

    def test_not_allowlisted_app_ignored(self):
        out = self.play(SCRIPT)
        blob = json.dumps(out)
        self.assertNotIn("Outlook", blob)
        self.assertNotIn("someone@example.com", blob)
        self.assertNotIn("Send", blob)

    def test_empty_allowlist_records_nothing(self):
        self.settings.save({"apps": []})
        self.assertEqual(self.play(SCRIPT), [])
        os.remove(self.settings.config_path)
        self.assertEqual(self.play(SCRIPT), [])

    def test_backend_told_what_is_allowed(self):
        b = FakeBackend(SCRIPT)
        rec = wd.Recorder(self.settings, lambda e: None)
        b.run(rec.handle, rec.allowed, threading.Event())
        self.assertIn(("Outlook", False), b.asked)
        self.assertIn(("ModMed EMA", True), b.asked)
        self.assertIn(("Word", True), b.asked)  # matched through its exe name

    def test_field_committed_when_leaving_app(self):
        out = self.play([
            sig("focus", element="e1", role="text", label="Last name", value=""),
            sig("value", element="e1", role="text", label="Last name", value="Rivera"),
            {"type": "window", "app": "Finder", "window": "Desktop"},
        ])
        self.assertEqual([(e["kind"], e["label"], e["value"]) for e in out],
                         [("nav", None, None), ("input", "Last name", "Rivera")])

    def test_unchanged_field_not_recorded(self):
        out = self.play([
            sig("focus", element="e1", role="text", label="Last name", value="Rivera"),
            sig("focus", element="e2", role="text", label="First name", value=""),
        ])
        self.assertEqual([e["kind"] for e in out], ["nav"])

    def test_checkbox_change_without_focus(self):
        out = self.play([sig("value", element="c1", role="checkbox", name="Self-pay", value="checked")])
        self.assertEqual([(e["kind"], e["label"], e["value"]) for e in out],
                         [("nav", None, None), ("input", "Self-pay", "checked")])

    def test_pause(self):
        def pause():
            self.settings.pause(0)

        def resume():
            self.settings.resume()
        out = self.play([
            sig("window"),
            pause,
            sig("focus", element="e1", role="text", label="Last name", value=""),
            sig("value", element="e1", role="text", label="Last name", value="Paused-Value"),
            sig("invoke", element="b1", role="button", name="Search"),
            resume,
            sig("invoke", element="b1", role="button", name="Search again"),
        ])
        blob = json.dumps(out)
        self.assertNotIn("Paused-Value", blob)
        self.assertNotIn('"Search"', blob)
        self.assertEqual([(e["kind"], e["label"]) for e in out],
                         [("nav", None), ("nav", None), ("click", "Search again")])

    def test_pause_file_with_time(self):
        with open(self.settings.pause_path, "w") as f:
            f.write(str(time.time() - 5))
        self.assertFalse(self.settings.paused())  # an expired pause
        self.settings.pause(30)
        self.assertGreater(self.settings.paused_until(), time.time() + 60 * 29)
        self.assertEqual(self.play([sig("window")]), [])
        with open(self.settings.pause_path, "w") as f:
            f.write("garbage")
        self.assertTrue(self.settings.paused())  # unreadable: stay paused

    def test_submit_detection(self):
        out = self.play([
            sig("invoke", element="b1", role="button", name="OK"),  # no dialog, nothing filled: just a click
            sig("submit", label="Eligibility"),                       # a backend-detected submit
        ])
        self.assertEqual([e["kind"] for e in out], ["nav", "click", "submit"])
        self.assertEqual(out[2]["fields"], {})

    def test_screenshots_on_action_only(self):
        shots = []

        def shooter(kind, window_only):
            shots.append((kind, window_only))
            return f"/shots/{len(shots)}.png"
        out = self.play(SCRIPT, shooter=shooter)
        self.assertEqual(shots, [])  # off by default
        for e in out:
            self.assertTrue(e["fields"] is None or "screenshot" not in e["fields"])
        self.settings.save({"apps": ["ModMed EMA"], "screenshots": True, "screenshot_window_only": True})
        out = self.play(SCRIPT, shooter=shooter)
        self.assertEqual(shots, [("click", True), ("submit", True)])
        by_kind = {e["kind"]: e for e in out}
        self.assertEqual(by_kind["click"]["fields"], {"screenshot": "/shots/1.png"})
        self.assertEqual(by_kind["submit"]["fields"]["screenshot"], "/shots/2.png")
        self.assertEqual(by_kind["submit"]["fields"]["Member ID"], "XJ55120")
        self.assertIsNone(by_kind["nav"]["fields"])
        self.assertIsNone(by_kind["input"]["fields"])

    def test_dry_run_prints(self):
        buf = io.StringIO()
        w = wd.Watcher(FakeBackend(SCRIPT), self.settings, sender=None, dry_run=True, out=buf)
        w.run()
        lines = [json.loads(x) for x in buf.getvalue().splitlines()]
        self.assertEqual([e["kind"] for e in lines], ["nav", "input", "input", "input", "click", "submit", "nav", "click"])


@unittest.skipIf(os.name != "posix", "uses small shell scripts as stand-ins for OS tools")
class OsToolsTest(Base):
    def tool(self, name, body):
        d = os.path.join(self.dir, "bin")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(p, 0o755)
        return d

    def which(self, d):
        return lambda name: shutil.which(name, path=d)

    def test_linux_screenshot_with_import(self):
        d = self.tool("import", 'for a; do last="$a"; done\necho "$@" > "$last.args"\nprintf PNG > "$last"\n')
        shooter = wd.Shooter(self.settings.shots_dir, platform="linux", which=self.which(d))
        old = os.environ["PATH"]
        os.environ["PATH"] = d + os.pathsep + old
        try:
            p = shooter("click", False)
        finally:
            os.environ["PATH"] = old
        self.assertTrue(p.startswith(self.settings.shots_dir))
        self.assertTrue(p.endswith("-click.png"))
        self.assertEqual(read(p), "PNG")
        self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
        self.assertEqual(read(p + ".args").split()[:2], ["-window", "root"])

    def test_screenshot_failure_returns_none(self):
        d = self.tool("import", "exit 1\n")
        shooter = wd.Shooter(self.settings.shots_dir, platform="linux", which=self.which(d))
        old = os.environ["PATH"]
        os.environ["PATH"] = d + os.pathsep + old
        try:
            self.assertIsNone(shooter("submit", False))
            self.assertIsNone(shooter("submit", False))
        finally:
            os.environ["PATH"] = old
        self.assertEqual(len([m for m in self.logs if "screenshots are on" in m]), 1)  # said once

    def test_xprop_poll_backend(self):
        d = self.tool("xprop", r'''case "$*" in
  "-root _NET_ACTIVE_WINDOW") echo "_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3c00007" ;;
  *) echo '_NET_WM_NAME(UTF8_STRING) = "Patient Chart - ModMed EMA"'
     echo 'WM_NAME(STRING) = "old name"'
     echo "_NET_WM_PID(CARDINAL) = $$"
     echo 'WM_CLASS(STRING) = "ema", "ModMed EMA"' ;;
esac
''')
        b = wd.XPollBackend(which=self.which(d), interval=0.01)
        old = os.environ["PATH"]
        os.environ["PATH"] = d + os.pathsep + old
        try:
            name, ids, title = b.active()
            self.assertEqual((name, title), ("ModMed EMA", "Patient Chart - ModMed EMA"))
            self.assertIn("ema", ids)
            out = []
            rec = wd.Recorder(self.settings, out.append)
            stop = threading.Event()
            t = threading.Thread(target=b.run, args=(rec.handle, rec.allowed, stop))
            t.start()
            time.sleep(0.3)
            stop.set()
            t.join(5)
        finally:
            os.environ["PATH"] = old
        self.assertEqual([(e["kind"], e["host"], e["path"]) for e in out],
                         [("nav", "app:ModMed EMA", "/Patient Chart - ModMed EMA")])


class SenderTest(Base):
    def setUp(self):
        super().setUp()
        self.server = Server()

    def tearDown(self):
        self.server.close()
        super().tearDown()

    def ev(self, i):
        return {"at": "2026-12-10T15:04:05.123Z", "kind": "click", "host": "app:ModMed EMA", "path": "/Chart",
                "title": "Chart", "label": f"b{i}", "value": None, "fields": None}

    def test_batches_of_200(self):
        s = wd.Sender(self.server.url, "T0K", "frontdesk")
        for i in range(450):
            s.put(self.ev(i))
        self.assertTrue(s.flush())
        self.assertEqual([len(p["body"]["events"]) for p in self.server.posts], [200, 200, 50])
        p = self.server.posts[0]
        self.assertEqual(p["path"], "/v1/observe")
        self.assertEqual(p["auth"], "Bearer T0K")
        self.assertEqual(p["ctype"], "application/json")
        self.assertEqual(p["body"]["device"], "frontdesk")
        self.assertEqual(p["body"]["events"][0], self.ev(0))
        self.assertEqual([e["label"] for q in self.server.posts for e in q["body"]["events"]],
                         [f"b{i}" for i in range(450)])
        self.assertEqual(s.pending(), 0)

    def test_retry_keeps_events_in_order(self):
        self.server.fail = 1
        s = wd.Sender(self.server.url, "T", "d", interval=10)
        for i in range(3):
            s.put(self.ev(i))
        self.assertFalse(s.flush())
        self.assertIn("HTTP 500", self.logs[-1])
        self.assertEqual(s.pending(), 3)
        self.assertEqual(s.delay(), 20)  # backing off
        s.put(self.ev(3))
        self.assertTrue(s.flush())
        self.assertEqual([e["label"] for e in self.server.posts[0]["body"]["events"]], ["b0", "b1", "b2", "b3"])
        self.assertEqual(s.delay(), 10)

    def test_unreachable_spools_to_disk(self):
        spool = os.path.join(self.dir, "watch_desktop.queue.jsonl")
        s = wd.Sender("http://127.0.0.1:9", "T", "d", spool=spool, timeout=2)  # nothing listens on port 9
        s.put(self.ev(0))
        s.close()
        self.assertTrue(os.path.exists(spool))
        s2 = wd.Sender(self.server.url, "T", "d", spool=spool)
        self.assertEqual(s2.pending(), 1)
        self.assertTrue(s2.flush())
        self.assertEqual(self.server.posts[0]["body"]["events"], [self.ev(0)])

    def test_end_to_end(self):
        self.settings.save({"apps": ["ModMed EMA"]})
        sender = wd.Sender(self.server.url, "T", "frontdesk", interval=0.05)
        w = wd.Watcher(FakeBackend(SCRIPT), self.settings, sender)
        w.run()
        events = [e for p in self.server.posts for e in p["body"]["events"]]
        self.assertEqual([e["kind"] for e in events], ["nav", "input", "input", "input", "click", "submit"])
        self.assertNotIn("hunter2", json.dumps(self.server.posts))
        self.assertTrue(all(p["body"]["device"] == "frontdesk" for p in self.server.posts))

    def test_server_accepts_events(self):
        """The events are what practiceos.observe.add_watch keeps."""
        from practiceos import observe
        old = observe.OUT
        observe.OUT = os.path.join(self.dir, "observed")
        try:
            n = observe.add_watch("frontdesk", self.play(SCRIPT))
            day = sorted(os.listdir(observe.OUT))[0]
            rows = [json.loads(x) for x in read(os.path.join(observe.OUT, day)).splitlines()]
        finally:
            observe.OUT = old
        self.assertEqual(n, len(rows))
        self.assertEqual([r["method"] for r in rows], ["NAV", "INPUT", "INPUT", "INPUT", "CLICK", "SUBMIT"])
        self.assertEqual(rows[1]["host"], "app:ModMed EMA")


class CliTest(Base):
    def run_main(self, *args):
        buf, old = io.StringIO(), sys.stdout
        sys.stdout = buf
        try:
            code = wd.main(["--records", self.dir, *args])
        finally:
            sys.stdout = old
        return code, buf.getvalue()

    def test_allow_disallow_pause_resume(self):
        os.remove(self.settings.config_path)
        code, out = self.run_main("--allow", "ModMed EMA")
        self.assertEqual(code, 0)
        self.assertIn("ModMed EMA", out)
        self.run_main("--allow", "Microsoft Word")
        self.run_main("--allow", "modmed ema")  # no duplicates, case-insensitive
        self.assertEqual(json.loads(read(self.settings.config_path))["apps"], ["Microsoft Word", "modmed ema"])
        self.run_main("--disallow", "Microsoft Word")
        self.assertEqual(json.loads(read(self.settings.config_path))["apps"], ["modmed ema"])
        self.assertFalse(json.loads(read(self.settings.config_path))["screenshots"])
        self.run_main("--pause", "0")
        self.assertTrue(self.settings.paused())
        _, out = self.run_main("--apps")
        self.assertIn("until resumed", out)
        self.run_main("--resume")
        self.assertFalse(self.settings.paused())

    def test_needs_token_unless_dry_run(self):
        old = wd.pick_backend
        wd.pick_backend = lambda choice: (FakeBackend([]), ["fake: ready"])
        try:
            os.environ.pop("POS_WATCH_TOKEN", None)
            code, _ = self.run_main()
            self.assertEqual(code, 2)
            self.assertIn("no token", self.logs[-1])
            code, _ = self.run_main("--dry-run")
            self.assertEqual(code, 0)
        finally:
            wd.pick_backend = old


if __name__ == "__main__":
    unittest.main()
