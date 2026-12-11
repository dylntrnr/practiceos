"""Fixtures for specs/patient-outreach/: when we may reach a patient, and what a text may say."""
import re

from message import may_send, templates

CLINICAL = re.compile(r"diabet|glaucoma|retin|cataract|cancer|tumou?r|biopsy|result|diagnos|a1c|hiv|pregnan", re.I)


class MaySend:
    """Inputs: hour, opted out, phone. Output: allowed (yes, or the reason not)."""
    def reset(self):
        self.hour, self.opted_out, self.phone = "12", "no", "555-010-1000"

    def allowed(self):
        return may_send(int(self.hour), self.opted_out.lower() in ("yes", "y"), self.phone)


class TemplateText:
    """Input: template. Outputs: names practice, offers stop, clinical words (any word a text must never hold)."""
    def body(self):
        return templates()[self.template]

    def names_practice(self):
        return "{practice}" in self.body()

    def offers_stop(self):
        return "STOP" in self.body()

    def clinical_words(self):
        return ", ".join(sorted(set(m.lower() for m in CLINICAL.findall(self.body())))) or "none"
