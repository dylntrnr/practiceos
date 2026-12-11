"""Discovery: recurring work is found, noise isn't, variants merge, ids in paths don't split a job."""
import random
import unittest


def _d():  # imported late: practiceos binds its home at import, and test_pos sets that up first
    from practiceos import discover
    return discover


def job(day, n, extra_before=False):
    t = f"2026-12-0{day}T09:{n:02d}:00+00:00"
    steps = [("NAV", "ehr", "/inquiries", None), ("CLICK", "ehr", f"/inquiries/Q{day}{n:03d}", "Open inquiry"),
             ("NAV", "ehr", "/clients/new", None), ("INPUT", "ehr", "/clients/new", "Client name"),
             ("SUBMIT", "ehr", "/clients/new", "Save client"), ("NAV", "ehr", f"/clients/P{day}{n}/forms", None),
             ("CLICK", "ehr", f"/clients/P{day}{n}/forms", "Send intake packet")]
    if extra_before:
        steps.insert(0, ("NAV", "ehr", "/dashboard", None))
    return [{"at": t, "device": "d", "method": m, "host": h, "path": p, "label": l, "value": "x" if m == "INPUT" else None}
            for m, h, p, l in steps]


class TestDiscover(unittest.TestCase):
    def test_finds_the_job_across_noise_and_ids(self):
        r = random.Random(1)
        events = []
        for day in range(1, 5):
            for n in range(3):
                events += job(day, n * 15, extra_before=r.random() < 0.5)
                events += [{"at": f"2026-12-0{day}T09:{n * 15 + 9:02d}:00+00:00", "device": "d", "method": "NAV",
                            "host": "ehr", "path": f"/random/{r.randint(1, 99)}x", "label": None}]
        found = _d().mine(events, min_count=4, min_days=2)
        self.assertEqual(len(found), 1, [c["steps"] for c in found])
        self.assertEqual(found[0]["count"], 12)
        self.assertIn("SUBMIT ehr/clients/new [Save client]", found[0]["steps"])
        self.assertEqual(found[0]["fields"]["Client name"], 1)

    def test_too_rare_is_not_a_job(self):
        events = job(1, 0) + job(1, 30)
        self.assertEqual(_d().mine(events, min_count=4, min_days=2), [])

    def test_ids_come_out_of_paths(self):
        self.assertEqual(_d().shape("/matters/M0003/deadlines/new"), "/matters/{id}/deadlines/new")
        self.assertEqual(_d().shape("/time/new"), "/time/new")


if __name__ == "__main__":
    unittest.main()
