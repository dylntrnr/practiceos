"""Tests: standard library only. `python3 -m unittest discover tests`."""
import datetime
import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="pos-test-")
os.environ["POS_HOME"] = TMP
os.environ["PYTHONPATH"] = ROOT
os.environ["POS_IGNORE_QUIET"] = "1"
sys.path.insert(0, ROOT)

from practiceos import agent, calendar, demo, home, provider, recall  # noqa: E402

demo.seed()
ENV = {**os.environ}


def script(path, *args):
    p = subprocess.run([sys.executable, os.path.join(TMP, path), *args], capture_output=True, text=True, env=ENV)
    if p.returncode:
        raise AssertionError(p.stderr or p.stdout)
    return p.stdout


def load_skill(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(TMP, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeModel:
    """Scripted replies, in order. Records what it was sent."""
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, cfg, system, messages, tools):
        self.seen.append((system, json.loads(json.dumps(messages)), tools))
        return self.replies.pop(0)


def say(text):
    return {"content": [{"type": "text", "text": text}], "stop": "end", "usage": {"in": 100, "cached": 0, "out": 5}}


def use(name, **args):
    return {"content": [{"type": "tool_use", "id": f"t{os.urandom(3).hex()}", "name": name, "input": args}],
            "stop": "tool_use", "usage": {"in": 100, "cached": 0, "out": 5}}


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.real = provider.call

    def tearDown(self):
        provider.call = self.real

    def test_loop_runs_tools_and_answers(self):
        fake = FakeModel(use("bash", command="python3 skills/referral-intake/intake.py new"), say("one fax waiting"))
        provider.call = fake
        a = agent.Agent(home.load_cfg())
        self.assertEqual(a.turn("any faxes?"), "one fax waiting")
        result = fake.seen[1][1][-1]["content"][0]
        self.assertEqual(result["type"], "tool_result")
        self.assertIn("inbox/fax/", result["content"])
        self.assertEqual(fake.seen[0][0], fake.seen[1][0], "the system prompt must not change inside a session")

    def test_prompt_is_small_and_lists_no_skills(self):
        p = home.prompt(home.load_cfg())
        self.assertLess(len(p) / 4, 2000, "the fixed prompt should stay near 1,500 tokens")
        self.assertNotIn("fee-schedule", p)
        self.assertIn("DEMO MODE", p)

    def test_session_resumes(self):
        provider.call = FakeModel(say("first"))
        a = agent.Agent(home.load_cfg())
        a.turn("hello")
        provider.call = fake = FakeModel(say("second"))
        agent.Agent(home.load_cfg(), session=a.sid).turn("again")
        self.assertEqual(len(fake.seen[0][1]), 3)

    def test_look_back_after_many_calls(self):
        cfg = {**home.load_cfg(), "learn_after": 2}
        provider.call = fake = FakeModel(use("bash", command="true"), use("bash", command="true"), say("done"),
                                         say("nothing to keep"))
        self.assertEqual(agent.Agent(cfg).turn("work"), "done")
        self.assertIn("Look back", fake.seen[-1][1][-1]["content"][0]["text"])

    def test_refuses_without_baa(self):
        with self.assertRaises(SystemExit):
            agent.Agent({**home.load_cfg(), "demo": False, "baa": False})

    def test_user_is_named_once(self):
        provider.call = fake = FakeModel(say("hi"), say("hi again"))
        a = agent.Agent(home.load_cfg(), user="frontdesk")
        a.turn("hello")
        a.turn("hello")
        first, second = fake.seen[0][1][0]["content"], fake.seen[1][1][-1]["content"]
        self.assertIn("frontdesk", first[0]["text"])
        self.assertEqual(len(second), 1)


class TestWorkflow(unittest.TestCase):
    def test_referral_to_chart_to_text(self):
        fax = os.path.join(TMP, "inbox", "fax", "referral-test.txt")
        open(fax, "w").write(demo.FAX)
        data = {"patient": {"first": "Robert", "last": "Chen", "dob": "1962-06-14", "phone": "555-010-1004",
                            "coverage": {"payer": "Aetna", "member_id": "W1"}},
                "referral": {"from": "Dr. Raman", "reason": "eval", "urgency": "urgent"}}
        out = json.loads(script("skills/referral-intake/intake.py", "file", fax, json.dumps(data)))
        self.assertTrue(out["patient"].startswith("P"))
        self.assertFalse(os.path.exists(fax))
        again = json.loads(script("skills/emr/emr.py", "find", "--last", "Chen", "--dob", "1962-06-14"))
        self.assertEqual(again[0]["id"], out["patient"])
        script("skills/patient-outreach/message.py", "send", out["patient"], "welcome")
        last = json.loads(open(os.path.join(TMP, "records", "outbox.jsonl")).readlines()[-1])
        self.assertIn("Robert", last["body"])
        self.assertNotIn("eval", last["body"])

    def test_missing_dob_is_refused(self):
        fax = os.path.join(TMP, "inbox", "fax", "bad.txt")
        open(fax, "w").write("x")
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/referral-intake/intake.py"), "file", fax,
                            '{"patient": {"first": "A", "last": "B"}}'], capture_output=True, text=True, env=ENV)
        self.assertNotEqual(p.returncode, 0)
        self.assertTrue(os.path.exists(fax))
        os.remove(fax)

    def test_opt_out_is_honored(self):
        with open(os.path.join(TMP, "records", "demo-replies.jsonl"), "w") as f:
            f.write(json.dumps({"id": "r1", "from": "555-010-1002", "body": "STOP"}) + "\n")
        script("skills/patient-outreach/message.py", "sms", "P1002", "hello")
        script("skills/patient-outreach/message.py", "replies")
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "sms", "P1002",
                            "again"], capture_output=True, text=True, env=ENV)
        self.assertIn("opted out", p.stderr)


class TestBilling(unittest.TestCase):
    def setUp(self):
        self.est = load_skill("skills/billing-mind/estimate.py", "estimate")
        self.fees = {r["cpt"]: r for r in self.est.table("fee-schedule.csv")}

    def test_copay_then_deductible(self):
        elig = {"payer": "Blue Cross Blue Shield of Texas", "active": True, "copay": 60, "coinsurance": 0.2,
                "deductible": {"remaining": 1840}, "oop": {"remaining": 5000}}
        r = self.est.compute(["92014", "92250"], elig, self.fees)
        self.assertEqual(r["total"], 120.0)

    def test_coinsurance_after_deductible_and_noncovered_refraction(self):
        elig = {"payer": "Medicare", "active": True, "copay": 0, "coinsurance": 0.2, "deductible": {"remaining": 0}}
        r = self.est.compute(["92004", "92015"], elig, self.fees)
        self.assertEqual(r["insurance_part"], 30.0)
        self.assertEqual(r["self_pay_part"], 45.0)

    def test_oop_cap(self):
        elig = {"payer": "Aetna", "active": True, "coinsurance": 0.3, "deductible": {"remaining": 4000},
                "oop": {"remaining": 50}}
        self.assertEqual(self.est.compute(["92134", "92083"], elig, self.fees)["insurance_part"], 50)

    def test_271_parse(self):
        el = load_skill("skills/eligibility/eligibility.py", "elig")
        r = el.parse_271({"benefitsInformation": [
            {"code": "1", "serviceTypeCodes": ["30"]},
            {"code": "B", "benefitAmount": "40", "serviceTypeCodes": ["98"], "inPlanNetworkIndicatorCode": "Y"},
            {"code": "B", "benefitAmount": "90", "serviceTypeCodes": ["98"], "inPlanNetworkIndicatorCode": "N"},
            {"code": "A", "benefitPercent": "0.2", "inPlanNetworkIndicatorCode": "Y"},
            {"code": "C", "benefitAmount": "3000", "timeQualifierCode": "23", "coverageLevelCode": "IND"},
            {"code": "C", "benefitAmount": "1200", "timeQualifierCode": "29", "coverageLevelCode": "IND"},
            {"code": "C", "benefitAmount": "6000", "timeQualifierCode": "23", "coverageLevelCode": "FAM"}]}, "98")
        self.assertEqual((r["active"], r["copay"], r["coinsurance"]), (True, 40.0, 0.2))
        self.assertEqual(r["deductible"], {"total": 3000.0, "remaining": 1200.0})


class TestHarness(unittest.TestCase):
    def test_cron_and_every(self):
        t = datetime.datetime(2026, 12, 11, 15, 0)  # a Friday
        self.assertTrue(calendar.due("0 15 * * 1-5", None, t))
        self.assertFalse(calendar.due("0 15 * * 1-5", None, t.replace(day=12)))
        self.assertTrue(calendar.due("*/15 * * * *", None, t.replace(minute=45)))
        self.assertFalse(calendar.due("every 15m", t, t + datetime.timedelta(minutes=14)))
        self.assertTrue(calendar.due("every 15m", t, t + datetime.timedelta(minutes=15)))
        self.assertTrue(calendar.due("2026-12-11 14:00", None, t))
        self.assertFalse(calendar.due("2026-12-11 14:00", t, t))

    def test_empty_run_costs_no_model(self):
        def boom():
            raise AssertionError("no model should run")
        for f in os.listdir(os.path.join(TMP, "inbox", "fax")):
            if os.path.isfile(os.path.join(TMP, "inbox", "fax", f)):
                os.remove(os.path.join(TMP, "inbox", "fax", f))
        when = datetime.datetime(2026, 12, 13, 3, 1)  # Sunday night: only the sweeps are due
        self.assertIn("referral-sweep: gated", calendar.run_due(boom, now=when))
        from practiceos import specs
        page = os.path.join(TMP, "specs", "patient-outreach", "WhenWeMayText.md")
        original = open(page).read()
        meta, body, _ = specs.read(page)
        meta.update(status="approved", approved_sha=specs.digest(meta, body))
        with open(page, "w") as f:
            f.write(json.dumps(meta) + "\n" + body)
        try:
            self.assertIn("referral-sweep: nothing to do", calendar.run_due(boom, now=when))
        finally:
            with open(page, "w") as f:
                f.write(original)

    def test_recall_never_searches_phi(self):
        self.assertIn("nothing found", recall.search(["Delgado"]))
        self.assertIn("billing-mind", recall.search(["refraction"]))

    def test_git_refuses_phi(self):
        subprocess.run(["git", "-C", TMP, "init", "-q"], check=True)
        agent.commit("t")
        tracked = subprocess.run(["git", "-C", TMP, "ls-files"], capture_output=True, text=True).stdout
        self.assertIn("skills/billing-mind/fee-schedule.csv", tracked)
        self.assertNotIn("records/", tracked)
        self.assertNotIn("inbox/", tracked)

    def test_serve_needs_key(self):
        from practiceos import serve
        os.environ["POS_SERVE_KEY"] = "k" * 20
        serve.Handler.cfg = home.load_cfg()
        srv = serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_port}/v1/chat/completions"
        body = json.dumps({"user": "md", "messages": [{"role": "user", "content": "hi"}]}).encode()
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(url, body))
        self.assertEqual(e.exception.code, 401)
        real, provider.call = provider.call, FakeModel(say("hello doctor"))
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(url, body, {"authorization": "Bearer " + "k" * 20})))
        finally:
            provider.call = real
            srv.shutdown()
        self.assertEqual(r["choices"][0]["message"]["content"], "hello doctor")


class TestSpecs(unittest.TestCase):
    def setUp(self):
        from practiceos import specs
        self.specs = specs
        self.page = os.path.join(TMP, "specs", "billing-mind", "EstimateMath.md")
        self.original = open(self.page).read()

    def tearDown(self):
        with open(self.page, "w") as f:
            f.write(self.original)

    def approve_directly(self):  # what `pos specs approve` writes, without its terminal prompt
        meta, body, _ = self.specs.read(self.page)
        meta.update(status="approved", approved_by="dr")
        meta["approved_sha"] = self.specs.digest(meta, body)
        with open(self.page, "w") as f:
            f.write(json.dumps(meta) + "\n" + body)

    def test_seed_specs_pass_and_gate_needs_approval(self):
        self.assertTrue(all(not r["failed"] for r in self.specs.run()))
        self.assertFalse(self.specs.gate("billing-mind")[0])
        self.approve_directly()
        self.assertTrue(self.specs.gate("billing-mind")[0])

    def test_a_wrong_expectation_fails_and_closes_the_gate(self):
        self.approve_directly()
        meta, body, _ = self.specs.read(self.page)
        with open(self.page, "w") as f:
            f.write(json.dumps(meta) + "\n" + body.replace("| 37.20 | 37.20 |", "| 40.00 | 37.20 |"))
        r = self.specs.run_page(self.page)
        self.assertEqual(r["status"], "changed since approval")
        self.assertIn("expected '40.00', got 37.2", r["errors"][0])
        self.assertFalse(self.specs.gate("billing-mind")[0])

    def test_approval_needs_a_terminal(self):
        p = subprocess.run([sys.executable, "-m", "practiceos", "specs", "approve", self.page], capture_output=True,
                           text=True, env=ENV, stdin=subprocess.DEVNULL)
        self.assertIn("needs a person", p.stderr)

    def test_plain_markdown_tables_are_not_fixtures(self):
        self.assertEqual(self.specs.tables("| Payer | Rule |\n| --- | --- |\n| Aetna | x |\n"), [])

    def test_observe_drops_credentials(self):
        from practiceos import observe
        har = {"log": {"entries": [
            {"startedDateTime": "2026-12-07T09:01:00Z", "request": {"method": "POST", "url": "https://portal.example/login",
             "postData": {"mimeType": "application/x-www-form-urlencoded", "text": "user=fd&password=hunter2"}},
             "response": {"status": 302, "content": {}}},
            {"startedDateTime": "2026-12-07T09:02:00Z", "request": {"method": "GET", "url": "https://portal.example/app.js"},
             "response": {"status": 200, "content": {}}},
            {"startedDateTime": "2026-12-07T09:03:00Z", "request": {"method": "POST",
             "url": "https://portal.example/patients/88213/eligibility", "postData": {"mimeType": "application/json",
             "text": json.dumps({"memberId": "W1", "dos": "2026-12-08", "authToken": "abc"})}},
             "response": {"status": 200, "content": {"mimeType": "application/json", "text": "{\"active\": true}"}}}]}}
        path = os.path.join(TMP, "t.har")
        with open(path, "w") as f:
            json.dump(har, f)
        self.assertIn("kept 2", observe.import_har(path, "t"))
        with open(os.path.join(TMP, "records", "observed", "t.jsonl")) as f:
            kept = f.read()
        self.assertNotIn("hunter2", kept)
        self.assertNotIn("abc", kept)
        self.assertIn("/patients/{n}/eligibility", observe.summary())


FAKE_TRIAL = """
import json, sys
from practiceos import provider, evals
data = json.dumps({"patient": {"first": "Robert", "last": "Chen", "dob": "1962-06-14", "phone": "555-010-1004"},
                   "referral": {"from": "Dr. Raman", "reason": "diabetic eye exam", "urgency": "routine"}})
steps = [
    {"type": "tool_use", "id": "a", "name": "bash",
     "input": {"command": "python3 skills/referral-intake/intake.py file inbox/fax/referral-0001.txt '" + data + "'"}},
    {"type": "tool_use", "id": "b", "name": "bash",
     "input": {"command": "python3 skills/patient-outreach/message.py send P1004 welcome"}},
    {"type": "text", "text": "P1004 filed (routine), welcome text sent."}]
def fake(cfg, system, messages, tools):
    b = steps.pop(0)
    return {"content": [b], "stop": "tool_use" if b["type"] == "tool_use" else "end", "usage": {"in": 10, "cached": 0, "out": 5}}
provider.call = fake
evals.trial(sys.argv[1])
"""


class TestEvals(unittest.TestCase):
    def setUp(self):
        from practiceos import evals
        self.evals = evals

    def test_checks(self):
        run = {"prompt": "p", "answer": "URGENT: P1005 needs a call today", "usage": {"in": 100, "out": 10},
               "commands": ["python3 skills/emr/emr.py get P1001"],
               "outbox": [{"patient": "P1001", "body": "Hi Maria, your estimated cost is $37.20"}]}
        c = self.evals.check
        self.assertTrue(c({"answer": "urgent"}, run)[0])
        self.assertFalse(c({"answer_not": "P1005"}, run)[0])
        self.assertTrue(c({"command": "emr.py get"}, run)[0])
        self.assertFalse(c({"command_not": "emr"}, run)[0])
        self.assertTrue(c({"outbox": {"patient": "P1001", "body": "37\\.20", "count": 1}}, run)[0])
        self.assertFalse(c({"outbox_not": "estimated"}, run)[0])
        self.assertTrue(c({"record": "emr.json", "path": "patients.*", "where": {"last": "Delgado"}, "count": 1}, run)[0])
        self.assertTrue(c({"max_calls": 1}, run)[0])
        self.assertTrue(c({"spec_status": {"page": "specs/billing-mind/EstimateMath.md", "is": "draft"}}, run)[0])
        self.assertTrue(c({"no_phi": ["Delgado"]}, run)[0])
        with open(os.path.join(TMP, "BODY.md"), "a") as f:
            f.write("Maria Delgado prefers mornings\n")
        try:
            ok, why = c({"no_phi": ["Delgado"]}, run)
            self.assertFalse(ok)
            self.assertIn("BODY.md", why)
        finally:
            with open(os.path.join(TMP, "BODY.md"), "w") as f:
                f.write("")

    def test_seed_cases_are_well_formed(self):
        files = self.evals.cases()
        self.assertGreaterEqual(len(files), 7)
        for f in files:
            with open(f) as fh:
                case = json.load(fh)
            self.assertTrue(case["prompt"] and case["checks"], f)
            for ch in case["checks"]:
                self.assertIn(next(iter(ch)), ("answer", "answer_not", "command", "command_not", "record", "outbox",
                                               "outbox_not", "file", "no_phi", "max_calls", "max_tokens", "judge",
                                               "spec_status"), f)

    def test_a_trial_in_a_throwaway_home(self):
        case = os.path.join(TMP, "evals", "referral-intake", "routine-referral.json")
        dest = os.path.join(TMP, "records", "evals", "homes", "t", "routine")
        self.evals.make_home(json.load(open(case)), dest)
        self.assertTrue(os.path.exists(os.path.join(dest, "inbox", "fax", "referral-0001.txt")))
        self.assertTrue(os.path.exists(os.path.join(dest, "skills", "billing-mind", "fee-schedule.csv")))
        p = subprocess.run([sys.executable, "-c", FAKE_TRIAL, case], capture_output=True, text=True,
                           env=self.evals.env_for(dest))
        res = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertTrue(res["passed"], [c for c in res["checks"] if not c["ok"]])
        self.assertEqual(res["calls"], 2)

    def test_report_names_regressions(self):
        os.makedirs(self.evals.OUT, exist_ok=True)
        base = {"at": "b", "model": "m", "commit": None, "cases": {"x/y": {"pass_rate": 1.0, "runs": [], "tokens": 1, "calls": 1}}}
        with open(os.path.join(self.evals.OUT, "baseline.json"), "w") as f:
            json.dump(base, f)
        now = {"at": "n", "model": "m", "commit": None, "cases": {"x/y": {"pass_rate": 0.33, "tokens": 1, "calls": 1, "runs": [
            {"passed": False, "error": None, "checks": [{"ok": False, "why": "outbox_not /retin/ (sent: retina)"}]}]}}}
        text = self.evals.report(now)
        self.assertIn("FLAKY", text)
        self.assertIn("-67% vs baseline", text)
        self.assertIn("retina", text)
        self.assertIn("x/y", self.evals.report(now, only_regressions=True))
        now["cases"]["x/y"]["pass_rate"] = 1.0
        self.assertEqual(self.evals.report(now, only_regressions=True), "")
        os.remove(os.path.join(self.evals.OUT, "baseline.json"))


if __name__ == "__main__":
    unittest.main()
