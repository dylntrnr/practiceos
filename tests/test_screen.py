"""The screen skill: plans of clicks and keys, gated by the ladder. Standard library only.

`python3 -m unittest tests.test_screen`. Runs on the fake backend (POS_SCREEN_BACKEND=fake), which writes each action
to a file and makes 1x1 screenshots. TestRealScreen drives a real X server, when Xvfb, xdotool, a screenshot tool and
tkinter are all here.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if "practiceos.home" in sys.modules:  # run with the other tests: the home is already fixed for this process
    TMP = sys.modules["practiceos.home"].HOME
else:
    TMP = tempfile.mkdtemp(prefix="pos-screen-test-")
    os.environ["POS_HOME"] = TMP
os.environ["PYTHONPATH"] = ROOT
os.environ["POS_SCREEN_BACKEND"] = "fake"
os.environ["POS_SCREEN_SETTLE"] = "0"

from practiceos import demo, ladder  # noqa: E402

if not os.path.exists(os.path.join(TMP, "config.json")):
    demo.seed()  # a demo home from the seed, skills/screen included
SCREEN = os.path.join(TMP, "skills", "screen", "screen.py")
SCREENS = os.path.join(TMP, "records", "screens")
JOB = "referral-intake" if "referral-intake" in ladder.jobs() else next(iter(ladder.jobs()))


def jsonl(path):
    with open(path) as f:
        return [json.loads(x) for x in f]


def plan_file(steps, goal="Save the new chart"):
    fd, path = tempfile.mkstemp(suffix=".json", dir=TMP)
    with os.fdopen(fd, "w") as f:
        json.dump({"goal": goal, "steps": steps}, f)
    return path


SAVE = [{"do": "click", "x": 412, "y": 230, "why": "Last name field"},
        {"do": "type", "text": "Rivera", "why": "Last name"},
        {"do": "key", "keys": "cmd+s"},
        {"do": "wait", "seconds": 0.01},
        {"do": "check", "expect": "Patient saved"}]


class TestScreen(unittest.TestCase):
    def setUp(self):
        self.actions = os.path.join(tempfile.mkdtemp(dir=TMP), "actions.jsonl")
        os.environ["POS_SCREEN_FAKE_LOG"] = self.actions
        self.was = ladder.stage(JOB)

    def tearDown(self):
        ladder.set_stage(JOB, self.was, "test")
        os.environ.pop("POS_SCREEN_FAKE_LOG", None)

    def screen(self, *args):
        return subprocess.run([sys.executable, SCREEN, *args], capture_output=True, text=True, env=os.environ)

    def done(self):
        return jsonl(self.actions) if os.path.exists(self.actions) else []

    def plan_dir(self, out):
        line = next(x for x in out.splitlines() if x.startswith("plan "))
        return os.path.join(SCREENS, line.split()[1].rstrip(":"))

    def test_shot_works_at_every_stage(self):
        ladder.set_stage(JOB, "watch", "dr")
        p = self.screen("shot")
        self.assertEqual(p.returncode, 0, p.stderr)
        path = p.stdout.splitlines()[0]
        self.assertTrue(path.startswith(SCREENS) and path.endswith(".png"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertIn("1x1 pixels", p.stdout)
        self.assertEqual(self.done(), [], "looking is not acting")

    def test_watch_refuses(self):
        ladder.set_stage(JOB, "watch", "dr")
        p = self.screen("plan", JOB, plan_file(SAVE))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("watch stage", p.stderr)
        self.assertEqual(self.done(), [])

    def test_shadow_records_and_does_not_run(self):
        ladder.set_stage(JOB, "shadow", "dr")
        p = self.screen("plan", JOB, plan_file(SAVE, "Shadow: save the chart"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("[shadow]", p.stdout)
        self.assertEqual(self.done(), [], "a shadow plan must not run")
        item = ladder.pending("shadow")[-1]
        self.assertEqual(item["summary"], "Shadow: save the chart")
        self.assertEqual(json.loads(item["detail"])["steps"], SAVE)
        self.assertFalse(os.path.exists(os.path.join(self.plan_dir(p.stdout), "log.jsonl")))

    def test_draft_queues_and_approval_runs_it(self):
        ladder.set_stage(JOB, "draft", "dr")
        p = self.screen("plan", JOB, plan_file(SAVE, "Draft: save the chart"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("[draft]", p.stdout)
        self.assertEqual(self.done(), [], "a draft plan waits for a person")
        item = ladder.pending("queue")[-1]
        self.assertEqual(item["summary"], "Draft: save the chart")
        d = self.plan_dir(p.stdout)
        self.assertEqual(item["argv"][-1], os.path.join(d, "plan.json"), "approval runs the stored copy")
        state, result = ladder.decide(item["id"], True, "maria")
        self.assertEqual(state, "done", result)
        self.assertEqual([a["do"] for a in self.done()], ["click", "type", "key"])
        self.assertEqual(self.done()[1]["text"], "Rivera")
        log = jsonl(os.path.join(d, "log.jsonl"))
        self.assertEqual([r["step"] for r in log], [0, 1, 2, 3, 4, 5])
        audit = jsonl(os.path.join(TMP, "records", "audit.jsonl"))
        self.assertEqual(audit[-1]["action"], "screen.plan")
        self.assertEqual(audit[-1]["approved"], item["id"])
        with self.assertRaises(KeyError):
            ladder.decide(item["id"], True, "maria")  # not twice

    def test_approval_of_a_changed_plan_is_refused(self):
        ladder.set_stage(JOB, "draft", "dr")
        p = self.screen("plan", JOB, plan_file(SAVE))
        item = ladder.pending("queue")[-1]
        stored = os.path.join(self.plan_dir(p.stdout), "plan.json")
        with open(stored) as f:
            changed = json.load(f)
        changed["steps"][1]["text"] = "Somebody else"
        with open(stored, "w") as f:
            json.dump(changed, f)
        state, result = ladder.decide(item["id"], True, "maria")
        self.assertEqual(state, "failed")
        self.assertIn("not the one approved", result)
        self.assertEqual(self.done(), [])

    def test_do_runs_and_logs_each_step(self):
        ladder.set_stage(JOB, "do", "dr")
        p = self.screen("plan", JOB, plan_file(SAVE))
        self.assertEqual(p.returncode, 0, p.stderr)
        acts = self.done()
        self.assertEqual(acts[0], {"do": "click", "x": 412, "y": 230, "button": "left", "double": False})
        self.assertEqual(acts[2], {"do": "key", "keys": ["cmd", "s"]})
        d = self.plan_dir(p.stdout)
        log = jsonl(os.path.join(d, "log.jsonl"))
        self.assertEqual([r.get("do") for r in log], ["before", "click", "type", "key", "wait", "check"])
        self.assertTrue(all(r.get("ok", True) for r in log))
        shots = sorted(f for f in os.listdir(d) if f.endswith(".png"))
        self.assertEqual(shots, ["00-before.png", "01-click.png", "02-type.png", "05-check.png"])
        for f in shots + ["log.jsonl", "plan.json"]:
            self.assertEqual(os.stat(os.path.join(d, f)).st_mode & 0o777, 0o600, f)
        self.assertIn(f"VERIFY: read {os.path.join(d, '05-check.png')}", p.stdout)
        self.assertIn("Patient saved", p.stdout)

    def test_secret_looking_text_is_refused(self):
        ladder.set_stage(JOB, "do", "dr")
        before = len(ladder.items("shadow"))
        for step in ({"do": "type", "text": "hunter2", "why": "Password"},
                     {"do": "type", "text": "my password is hunter2"},
                     {"do": "type", "text": "sk-ant-api03-abcdefghijklmnop"},
                     {"do": "type", "text": "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"}):
            p = self.screen("plan", JOB, plan_file([step, {"do": "check", "expect": "signed in"}]))
            self.assertNotEqual(p.returncode, 0, step)
            self.assertIn("looks like typing a secret", p.stderr)
        ladder.set_stage(JOB, "shadow", "dr")
        p = self.screen("plan", JOB, plan_file([{"do": "type", "text": "x", "why": "One-time code (OTP)"},
                                                {"do": "check", "expect": "in"}]))
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(len(ladder.items("shadow")), before, "a refused secret is not even recorded")
        self.assertEqual(self.done(), [])

    def test_more_than_50_steps_is_refused(self):
        ladder.set_stage(JOB, "do", "dr")
        steps = [{"do": "key", "keys": "tab"}] * 50 + [{"do": "check", "expect": "done"}]
        p = self.screen("plan", JOB, plan_file(steps))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("at most 50", p.stderr)
        self.assertEqual(self.done(), [])
        p = self.screen("plan", JOB, plan_file(steps[1:]))  # exactly 50 is allowed
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_bad_plans_are_refused(self):
        ladder.set_stage(JOB, "do", "dr")
        for steps, why in (([{"do": "click", "x": 1, "y": 2, "why": "OK"}], "end with a check"),
                           ([{"do": "drag"}, {"do": "check", "expect": "x"}], "must be one of"),
                           ([{"do": "click", "x": 1, "y": 2}, {"do": "check", "expect": "x"}], "missing why"),
                           ([{"do": "click", "x": "1", "y": 2, "why": "a"}, {"do": "check", "expect": "x"}],
                            "whole pixels"),
                           ([{"do": "key", "keys": "hyper+q"}, {"do": "check", "expect": "x"}], "unknown key"),
                           ([{"do": "wait", "seconds": 600}, {"do": "check", "expect": "x"}], "wait 0 to 30")):
            p = self.screen("plan", JOB, plan_file(steps))
            self.assertNotEqual(p.returncode, 0, steps)
            self.assertIn(why, p.stderr)
        p = self.screen("plan", "no-such-job", plan_file(SAVE))
        self.assertIn("no job", p.stderr)
        self.assertEqual(self.done(), [])

    def test_missing_tools_are_named(self):
        env = {**os.environ, "POS_SCREEN_BACKEND": "linux", "PATH": "/nonexistent", "DISPLAY": ""}
        p = subprocess.run([sys.executable, SCREEN, "shot"], capture_output=True, text=True, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("DISPLAY is not set", p.stderr)
        self.assertIn("sudo apt install imagemagick", p.stderr)
        p = subprocess.run([sys.executable, SCREEN, "doctor"], capture_output=True, text=True, env=env)
        self.assertIn("xdotool: sudo apt install xdotool", p.stdout)


TOOLS = all(shutil.which(t) for t in ("Xvfb", "xdotool")) and (shutil.which("import") or shutil.which("scrot"))
try:
    import tkinter  # noqa: F401
    TK = True
except ImportError:
    TK = False

APP = """import tkinter as tk, sys
r = tk.Tk(); r.geometry("200x100+0+0"); r.title("pos-smoke")
def hit():
    open(sys.argv[1], "w").write(e.get()); r.after(100, r.destroy)
e = tk.Entry(r); e.place(x=10, y=10, width=180)
tk.Button(r, text="Save", command=hit).place(x=10, y=50, width=180, height=40)
r.after(20000, r.destroy); r.mainloop()
"""


@unittest.skipUnless(TOOLS and TK and sys.platform.startswith("linux"),
                     "needs Xvfb, xdotool, import or scrot, and tkinter")
class TestRealScreen(unittest.TestCase):
    """A real X server: screen.py types into a Tk entry and clicks its Save button."""

    def test_click_and_type_on_xvfb(self):
        display = ":97"
        xvfb = subprocess.Popen(["Xvfb", display, "-screen", "0", "400x300x24"], stderr=subprocess.DEVNULL)
        try:
            env = {**os.environ, "DISPLAY": display, "POS_SCREEN_BACKEND": "linux", "POS_SCREEN_SETTLE": "0.3"}
            time.sleep(1)
            out = os.path.join(tempfile.mkdtemp(dir=TMP), "saved.txt")
            app = os.path.join(os.path.dirname(out), "app.py")
            with open(app, "w") as f:
                f.write(APP)
            tk_app = subprocess.Popen([sys.executable, app, out], env=env)
            time.sleep(2)
            was = ladder.stage(JOB)
            ladder.set_stage(JOB, "do", "test")
            try:
                p = subprocess.run([sys.executable, SCREEN, "plan", JOB, plan_file([
                    {"do": "click", "x": 100, "y": 20, "why": "Entry"},
                    {"do": "type", "text": "hello"},
                    {"do": "click", "x": 100, "y": 70, "why": "Save button"},
                    {"do": "check", "expect": "window closed"}])], capture_output=True, text=True, env=env)
            finally:
                ladder.set_stage(JOB, was, "test")
            self.assertEqual(p.returncode, 0, p.stderr)
            tk_app.wait(timeout=10)
            with open(out) as f:
                self.assertEqual(f.read(), "hello")
        finally:
            xvfb.terminate()
            xvfb.wait()


if __name__ == "__main__":
    unittest.main()
