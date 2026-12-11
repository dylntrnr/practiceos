"""Fixtures for specs/sessions/: the code a session earns, from the code that runs."""
from sessions import code


class SessionCode:
    """Inputs: kind, minutes, telehealth (yes/no). Outputs: cpt, modifier."""
    def reset(self):
        self.kind, self.minutes, self.telehealth, self.r = "individual", "50", "no", None

    def execute(self):
        self.r = code(self.kind, self.minutes, self.telehealth.lower() in ("yes", "y"))

    def cpt(self):
        return self.r[0] or "not billable"

    def modifier(self):
        return self.r[1] or "none"
