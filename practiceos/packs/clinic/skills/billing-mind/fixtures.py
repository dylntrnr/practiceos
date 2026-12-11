"""Fixtures for specs/billing-mind/: the estimate math, as the physician and biller expect it."""
from estimate import compute, table


class Estimate:
    """Inputs: payer, active, copay, coinsurance, deductible left, oop left, cpts (a;b). Outputs: total,
    insurance part, self pay part, held (yes when a caveat would hold the text for the biller)."""
    fees = {r["cpt"]: r for r in table("fee-schedule.csv")}

    def reset(self):
        self.payer, self.active, self.copay, self.coinsurance = "", "yes", "0", "0.2"
        self.deductible_left, self.oop_left, self.cpts, self.result = "0", "", "", None

    def execute(self):
        num = lambda v: float(v) if str(v).strip() else None  # noqa: E731
        elig = {"payer": self.payer, "active": self.active.lower() in ("yes", "y", "true"),
                "copay": num(self.copay), "coinsurance": num(self.coinsurance),
                "deductible": {"remaining": num(self.deductible_left)}, "oop": {"remaining": num(self.oop_left)}}
        self.result = compute([c.strip() for c in self.cpts.split(";") if c.strip()], elig, self.fees)

    def total(self):
        return self.result["total"]

    def insurance_part(self):
        return self.result["insurance_part"]

    def self_pay_part(self):
        return self.result["self_pay_part"]

    def held(self):
        return any("out-of-pocket" not in c for c in self.result["caveats"])


class VisitCodes:
    """Input: visit. Output: cpts, as the schedule's visit type maps to codes."""
    visits = {v["visit"].lower(): v["cpts"] for v in table("visit-types.csv")}

    def cpts(self):
        return self.visits.get(self.visit.lower(), "(unknown visit type)")
