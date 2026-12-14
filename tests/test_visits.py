"""After the visit: doxy.me call events become billing cards, edits become rules, decisions become evals,
autopilot opens after a clean streak and closes on an edit or undo."""
import datetime
import json
import os
import threading
import unittest
import urllib.error
import urllib.request


def _v():  # imported late: practiceos binds its home at import, and test_pos sets that up first
    from practiceos import visits
    return visits


WHO = {"id": "dr", "role": "physician"}


def call(v, sid, minutes, start=None, pause=0):
    t = start or v.now()
    v.on_event("app-events:provider-joined", {"sessionId": sid}, t)
    if pause:
        v.on_event("app-events:provider-left", {"sessionId": sid}, t + datetime.timedelta(minutes=10))
        v.on_event("app-events:provider-joined", {"sessionId": sid}, t + datetime.timedelta(minutes=10 + pause))
    return v.on_event("app-events:session-ended", {"sessionId": sid},
                      t + datetime.timedelta(minutes=minutes + pause))


class TestVisits(unittest.TestCase):
    def setUp(self):
        os.environ.pop("POS_TIME_SCALE", None)
        self.v = _v()
        self.v.seed_demo()

    def test_code_comes_from_minutes_and_network(self):
        s, _ = self.v.suggest(self.v.db(), {"payer": "Aetna", "network": "in"}, "individual", 54)
        self.assertEqual((s["cpt"], s["modifier"], s["doc"]), ("90837", "95", "claim"))
        s, _ = self.v.suggest(self.v.db(), {"payer": "x", "network": "out"}, "individual", 40)
        self.assertEqual((s["cpt"], s["doc"]), ("90834", "superbill"))
        s, _ = self.v.suggest(self.v.db(), {"network": "in"}, "individual", 12)
        self.assertEqual((s["cpt"], s["doc"]), (None, "none"))
        s, _ = self.v.suggest(self.v.db(), self.v.db()["clients"]["C103"], "individual", 12)
        self.assertEqual((s["cpt"], s["doc"]), (None, "none"))  # the Cigna claim rule does not make it billable

    def test_call_matches_the_appointment_and_pauses_do_not_count(self):
        card = call(self.v, "s1", 50, pause=7)
        self.assertEqual(card["client"], "C101")  # A2 starts a minute from now
        self.assertEqual(card["minutes"], 50)
        self.assertEqual(card["suggest"]["cpt"], "90834")

    def test_history_rule_applies_and_checks_pass(self):
        s, why = self.v.suggest(self.v.db(), self.v.db()["clients"]["C103"], "individual", 55)
        self.assertEqual(s["doc"], "claim")  # the demo's Cigna rule
        self.assertTrue(any("your rule" in w for w in why))
        r = self.v.check()
        self.assertEqual((r["passed"], r["cases"]), (7, 7))

    def test_edit_learns_a_rule_and_conflicting_history_shows_in_check(self):
        card = call(self.v, "s2", 54)
        self.v.decide(card["id"], "send", WHO, {"pos": "02"})
        rules = self.v.view()["rules"]
        self.assertTrue(any("Aetna" in r["text"] and "place of service 02" in r["text"] for r in rules))
        r = self.v.check()
        self.assertEqual(r["cases"], 8)
        self.assertEqual(r["passed"], 6)  # the two past Aetna visits were billed POS 10: the new rule now disagrees

    def test_decisions_carry_no_names(self):
        card = call(self.v, "s3", 54)
        self.v.decide(card["id"], "send", WHO)
        text = open(self.v.kit.records(self.v.DECISIONS)).read()
        for c in self.v.CLIENTS.values():
            self.assertNotIn(c["last"], text)
            self.assertNotIn(c["phone"], text)

    def test_autopilot_opens_after_streak_and_closes_on_undo(self):
        with self.assertRaises(SystemExit):
            self.v.autopilot(True, WHO)  # 6 of 7
        card = call(self.v, "s4", 54)
        self.v.decide(card["id"], "send", WHO)
        self.assertTrue(self.v.view()["autopilot"]["available"])
        self.v.autopilot(True, WHO)
        t = self.v.now() + datetime.timedelta(minutes=8)
        auto = call(self.v, "s5", 52, start=t)  # matches A3 (Cigna, out of network, the claim rule)
        self.assertEqual(auto["state"], "auto")
        self.assertEqual(auto["final"]["doc"], "claim")
        self.v.decide(auto["id"], "undo", WHO)
        self.assertFalse(self.v.db()["autopilot"]["on"])

    def test_no_show_card(self):
        made = self.v.view()["open"]
        self.assertEqual([(c["type"], c["client"]) for c in made], [("no-show", "C102")])
        self.v.decide(made[0]["id"], "send", WHO)
        out = open(self.v.kit.records("outbox", "texts.jsonl")).read().splitlines()
        self.assertEqual(json.loads(out[-1])["template"], "no-show")

    def test_time_scale(self):
        os.environ["POS_TIME_SCALE"] = "60"
        try:
            t = self.v.now()
            self.v.on_event("app-events:provider-joined", {"sessionId": "s6"}, t)
            card = self.v.on_event("app-events:session-ended", {"sessionId": "s6"}, t + datetime.timedelta(seconds=54))
            self.assertEqual(card["minutes"], 54)
        finally:
            os.environ.pop("POS_TIME_SCALE")


class TestDoxyEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from practiceos import serve
        os.environ["POS_CORS_ORIGINS"] = "https://app.example"
        cls.srv = serve.make_server(0)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        os.environ.pop("POS_CORS_ORIGINS", None)

    def post(self, path, obj, origin="https://app.example"):
        req = urllib.request.Request(self.url + path, json.dumps(obj).encode(),
                                     {"content-type": "application/json", "origin": origin})
        with urllib.request.urlopen(req) as r:
            return r.headers, json.load(r)

    def test_events_with_key_make_a_card(self):
        v = _v()
        v.seed_demo()
        key = v.settings()["key"]
        self.post(f"/v1/doxy/{key}", {"type": "app-events:provider-joined", "payload": {"sessionId": "h1"}})
        h, body = self.post(f"/v1/doxy/{key}", {"type": "app-events:session-ended", "payload": {"sessionId": "h1"}})
        self.assertTrue(body["payload"]["card"])
        self.assertEqual(h["access-control-allow-origin"], "https://app.example")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/v1/doxy/wrong", {"type": "app-events:session-ended", "payload": {"sessionId": "h2"}})
        self.assertEqual(e.exception.code, 404)

    def test_preflight(self):
        req = urllib.request.Request(self.url + "/api/visits", method="OPTIONS",
                                     headers={"origin": "https://app.example"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.status, 204)
            self.assertIn("authorization", r.headers["access-control-allow-headers"])
        req = urllib.request.Request(self.url + "/api/visits", method="OPTIONS", headers={"origin": "https://evil.example"})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req)
