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
from practiceos import ladder  # noqa: E402
for _job in ladder.jobs():
    ladder.set_stage(_job, "do", "test")
import shutil  # noqa: E402
shutil.rmtree(os.path.join(TMP, "specs"))  # the tests start from unapproved specs, not the demo's approved ones
shutil.copytree(os.path.join(ROOT, "practiceos", "packs", "clinic", "specs"), os.path.join(TMP, "specs"))
from practiceos import trust  # noqa: E402
trust.save("approvals.json", {})  # and no approvals on record either
open(trust.path("approvals.json") + ".migrated", "w").close()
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
        ladder.set_stage("referral-intake", "watch", "dr")
        try:
            self.assertIn("referral-sweep: gated", calendar.run_due(boom, now=when))
            ladder.set_stage("referral-intake", "shadow", "dr")
            self.assertIn("referral-sweep: nothing to do", calendar.run_due(boom, now=when))
        finally:
            ladder.set_stage("referral-intake", "do", "test")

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
        trust.save("approvals.json", {})

    def approve_directly(self):  # what `pos specs approve` does, without its terminal prompt
        self.specs.approve_page(self.page, "dr")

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


class TestLadder(unittest.TestCase):
    def setUp(self):
        self.ladder = ladder

    def tearDown(self):
        for job in ladder.jobs():
            ladder.set_stage(job, "do", "test")

    def welcome(self):
        return subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send",
                               "P1001", "welcome"], capture_output=True, text=True, env=ENV)

    def outbox_len(self):
        p = os.path.join(TMP, "records", "outbox.jsonl")
        return len(open(p).readlines()) if os.path.exists(p) else 0

    def test_watch_refuses(self):
        ladder.set_stage("patient-outreach", "watch", "dr")
        p = self.welcome()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("watch stage", p.stderr)

    def test_shadow_records_a_prediction_and_staff_grade_it(self):
        ladder.set_stage("patient-outreach", "shadow", "dr")
        before = self.outbox_len()
        p = self.welcome()
        self.assertIn("[shadow]", p.stdout)
        self.assertEqual(self.outbox_len(), before, "a shadow action must not happen")
        item = ladder.pending("shadow")[-1]
        self.assertIn("Maria", item["summary"])
        ladder.grade(item["id"], False, "maria", "We don't text Medicare patients before 9")
        self.assertEqual(ladder.accuracy("patient-outreach"), {"graded": 1, "correct": 0, "rate": 0.0})
        self.assertEqual(ladder.items("corrections")[-1]["note"], "We don't text Medicare patients before 9")
        self.assertIn("19 more graded predictions", " ".join(ladder.next_step("patient-outreach")["needs"]))

    def test_draft_queues_and_approval_runs_it(self):
        ladder.set_stage("patient-outreach", "draft", "dr")
        before = self.outbox_len()
        self.assertIn("[draft]", self.welcome().stdout)
        self.assertEqual(self.outbox_len(), before)
        item = ladder.pending("queue")[-1]
        state, result = ladder.decide(item["id"], True, "maria")
        self.assertEqual(state, "done", result)
        self.assertEqual(self.outbox_len(), before + 1)
        self.assertEqual(ladder.accuracy("patient-outreach")["correct"], 1)
        with self.assertRaises(KeyError):
            ladder.decide(item["id"], True, "maria")  # not twice

    def test_do_drops_to_draft_when_specs_break(self):
        ok, why = ladder.may_run("billing-mind")  # at do, with no approved specs
        self.assertTrue(ok)
        self.assertEqual(ladder.stage("billing-mind"), "draft")
        self.assertIn("dropped", why)
        ladder.set_stage("billing-mind", "watch", "dr")
        self.assertFalse(ladder.may_run("billing-mind")[0])

    def test_promotion_to_do_needs_approved_specs(self):
        ladder.set_stage("eligibility", "draft", "dr")
        needs = " ".join(ladder.next_step("eligibility")["needs"])
        self.assertIn("Approved specs", needs)
        self.assertIn("30 more graded approvals", needs)


class TestWebAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from practiceos import serve, staff
        cls.doc = staff.add("drdemo", "Dr. Demo", "physician")
        cls.desk = staff.add("maria", "Maria", "staff")
        cls.srv = serve.make_server(0)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        for job in ladder.jobs():
            ladder.set_stage(job, "do", "test")

    def call(self, path, token=None, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data, {"authorization": f"Bearer {token}"} if token else {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"null") if "json" in r.headers.get("content-type", "") else r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_login_and_roles(self):
        self.assertEqual(self.call("/api/me")[0], 401)
        self.assertEqual(self.call("/api/me", self.desk)[1]["role"], "staff")
        code, _ = self.call("/api/jobs/eligibility/stage", self.desk, {"stage": "watch"})
        self.assertEqual(code, 403)
        code, job = self.call("/api/jobs/eligibility/stage", self.doc, {"stage": "shadow"})
        self.assertEqual((code, job["stage"]), (200, "shadow"))
        self.assertEqual(self.call("/p/smith-eye/api/me", self.doc)[1]["id"], "drdemo")  # behind the host prefix

    def test_watcher_events_land_in_records(self):
        ev = [{"at": "2026-12-10T15:00:00Z", "kind": "submit", "host": "portal.example", "path": "/elig/123",
               "fields": {"Member ID": "W1", "Password": "hunter2"}}]
        code, out = self.call("/v1/observe", self.desk, {"device": "frontdesk-1", "events": ev})
        self.assertEqual((code, out["kept"]), (200, 1))
        from practiceos import observe
        self.assertIn("portal.example/elig/{n}", observe.new_since_last())
        self.assertEqual(observe.new_since_last(), "")
        kept = open(glob_one(os.path.join(TMP, "records", "observed", "watch-*.jsonl"))).read()
        self.assertNotIn("hunter2", kept)

    def test_queue_through_the_api(self):
        ladder.set_stage("patient-outreach", "draft", "dr")
        subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1002",
                        "welcome"], capture_output=True, env=ENV)
        graded = ladder.accuracy("patient-outreach")["graded"]
        code, queue = self.call("/api/queue", self.desk)
        item = [q for q in queue if q["patient"] == "P1002"][-1]
        code, out = self.call(f"/api/queue/{item['id']}", self.desk, {"action": "reject", "note": "not yet"})
        self.assertEqual(out["state"], "rejected")
        jobs = {j["job"]: j for j in self.call("/api/jobs", self.desk)[1]}
        self.assertEqual(jobs["patient-outreach"]["accuracy"]["graded"], graded + 1)

    def test_setup_and_specs(self):
        code, s = self.call("/api/setup", self.doc)
        self.assertEqual(code, 200)
        self.assertIn("fees", [x["id"] for x in s["steps"]])
        fees = open(os.path.join(TMP, "skills/billing-mind/fee-schedule.csv")).read()
        code, s = self.call("/api/setup/upload?id=fees", self.doc, raw=fees.replace("280,180", "290,180").encode())
        self.assertTrue(next(x for x in s["steps"] if x["id"] == "fees")["done"])
        self.assertEqual(self.call("/api/setup/upload?id=fees", self.doc, raw=b"a,b\n1,2\n")[0], 400)
        code, specs = self.call("/api/specs", self.desk)
        self.assertTrue(specs and "decision:Estimate" in specs[0]["body"])
        self.assertEqual(self.call("/api/specs/approve", self.desk, {"page": specs[0]["page"]})[0], 403)
        self.assertEqual(self.call("/api/specs/approve", self.doc, {"page": "../config.json"})[0], 400)
        with open(os.path.join(TMP, "skills/billing-mind/fee-schedule.csv"), "w") as f:
            f.write(fees)


def glob_one(pattern):
    import glob
    return sorted(glob.glob(pattern))[-1]


class TestTrust(unittest.TestCase):
    """The agent cannot approve, promote, grade or let itself in."""

    def tearDown(self):
        trust.save("approvals.json", {})
        for job in ladder.jobs():
            ladder.set_stage(job, "do", "test")

    def test_a_page_that_says_approved_is_not(self):
        from practiceos import specs
        page = os.path.join(TMP, "specs", "billing-mind", "EstimateMath.md")
        original = open(page).read()
        meta, body, _ = specs.read(page)
        meta.update(status="approved", approved_by="dr-rao", approved_sha=specs.digest(meta, body))
        try:
            with open(page, "w") as f:
                f.write(json.dumps(meta) + "\n" + body)
            self.assertEqual(specs.run_page(page)["status"], "draft")
            self.assertFalse(specs.gate("billing-mind")[0])
        finally:
            with open(page, "w") as f:
                f.write(original)

    def test_an_approval_env_var_alone_does_nothing(self):
        ladder.set_stage("patient-outreach", "draft", "dr")
        env = {**ENV, "POS_APPROVED": "abc123"}
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                            "welcome"], capture_output=True, text=True, env=env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no approval on record", p.stderr)

    def test_the_agent_shell_never_gets_the_approval_var(self):
        from practiceos import tools
        os.environ["POS_APPROVED"] = "x"
        try:
            self.assertNotIn("POS_APPROVED", tools.shell_env()[0])
        finally:
            del os.environ["POS_APPROVED"]

    def test_read_and_edit_refuse_the_server_folder(self):
        from practiceos import tools
        out, err = tools.run("edit", {"path": "records/server/stages.json", "old": "", "new": "{}"})
        self.assertTrue(err)
        os.symlink(trust.path("stages.json"), os.path.join(TMP, "sneaky.json"))
        try:
            out, err = tools.run("read", {"path": "sneaky.json"})
            self.assertTrue(err, "a symlink into records/server must be refused too")
        finally:
            os.remove(os.path.join(TMP, "sneaky.json"))

    def test_edit_refuses_server_settings(self):
        from practiceos import tools
        for f in ("config.json", "mcp.json"):
            out, err = tools.run("edit", {"path": f, "old": "", "new": "{}"})
            self.assertTrue(err, f)

    def test_an_approval_cannot_be_replayed(self):
        ladder.set_stage("patient-outreach", "draft", "dr")
        subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                        "welcome"], capture_output=True, env=ENV)
        item = ladder.pending("queue")[-1]
        self.assertEqual(ladder.decide(item["id"], True, "maria")[0], "done")
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                            "welcome"], capture_output=True, text=True, env={**ENV, "POS_APPROVED": item["id"]})
        self.assertIn("no approval on record", p.stderr)

    def test_a_stale_draft_expires_and_cannot_be_approved(self):
        from practiceos import home
        ladder.set_stage("patient-outreach", "draft", "dr")
        subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                        "welcome"], capture_output=True, env=ENV)
        item = ladder.items("queue")[-1]
        cfg = home.load_cfg()
        try:
            home.save_cfg({**cfg, "queue_ttl_hours": -1})
            with self.assertRaises(KeyError):
                ladder.decide(item["id"], True, "maria")
            self.assertEqual([i for i in ladder.items("queue") if i["id"] == item["id"]][0]["state"], "expired")
        finally:
            home.save_cfg(cfg)

    def test_proposals_cannot_mark_themselves_graded(self):
        ladder.set_stage("patient-outreach", "shadow", "dr")
        subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                        "welcome"], capture_output=True, env=ENV)
        item = ladder.pending("shadow")[-1]
        with open(os.path.join(TMP, "records", "shadow.jsonl"), "a") as f:  # a forged "graded right"
            f.write(json.dumps({"id": item["id"], "state": "graded", "correct": True}) + "\n")
        self.assertIn(item["id"], [i["id"] for i in ladder.pending("shadow")])
        before = ladder.accuracy("patient-outreach")["graded"]
        self.assertEqual(ladder.accuracy("patient-outreach")["graded"], before)

    @unittest.skipUnless(os.geteuid() == 0 and shutil.which("setpriv"), "needs root and setpriv")
    def test_isolated_agent_cannot_write_the_server_folder(self):
        from practiceos import home, tools
        cfg = home.load_cfg()
        try:
            home.save_cfg({**cfg, "agent_user": "nobody"})
            os.chmod(TMP, 0o755)
            out, err = tools.run("bash", {"command": f"echo forged > {trust.path('stages.json')}; id -un"})
            self.assertIn("Permission denied", out)
            self.assertIn("nobody", out)
            self.assertNotIn("forged", open(trust.path("stages.json")).read())
        finally:
            home.save_cfg(cfg)


class TestSpotChecks(unittest.TestCase):
    def tearDown(self):
        from practiceos import home
        cfg = home.load_cfg()
        cfg.pop("spot_rate", None)
        home.save_cfg(cfg)
        for job in ladder.jobs():
            ladder.set_stage(job, "do", "test")

    def test_spot_checks_grade_autonomous_work_and_can_demote(self):
        from practiceos import home, specs
        home.save_cfg({**home.load_cfg(), "spot_rate": 1.0, "ladder": {"do": {"graded": 3, "rate": 0.9}}})
        specs.approve_page(os.path.join(TMP, "specs", "patient-outreach", "WhenWeMayText.md"), "dr")
        ladder.set_stage("patient-outreach", "do", "dr")
        n = len(open(os.path.join(TMP, "records", "outbox.jsonl")).readlines())
        for _ in range(3):
            subprocess.run([sys.executable, os.path.join(TMP, "skills/patient-outreach/message.py"), "send", "P1001",
                            "welcome"], capture_output=True, env=ENV)
        self.assertEqual(len(open(os.path.join(TMP, "records", "outbox.jsonl")).readlines()), n + 3, "done for real")
        spots = [i for i in ladder.pending("shadow") if i["summary"].startswith("[spot check")]
        self.assertEqual(len(spots), 3)
        for it in spots:
            ladder.grade(it["id"], False, "maya", "wrong for this patient")
        ok, why = ladder.may_run("patient-outreach")
        self.assertEqual(ladder.stage("patient-outreach"), "draft")
        self.assertIn("spot checks", why)
        trust.save("approvals.json", {})


class TestStrictInput(unittest.TestCase):
    def test_emr_create_refuses_unknown_and_missing_fields(self):
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/emr/emr.py"), "create",
                            json.dumps({"first": "A", "last": "B", "dob": "1990-01-01", "insurance": "Aetna"})],
                           capture_output=True, text=True, env=ENV)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("insurance", p.stderr)
        p = subprocess.run([sys.executable, os.path.join(TMP, "skills/emr/emr.py"), "create", json.dumps({"first": "A"})],
                           capture_output=True, text=True, env=ENV)
        self.assertIn("last", p.stderr)


if __name__ == "__main__":
    unittest.main()
