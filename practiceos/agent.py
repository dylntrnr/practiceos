"""One loop: the model answers or calls tools; the harness runs the calls and sends back the results, until an answer.

A session is one JSONL file in records/sessions/ (PHI, so never in git). The system prompt is built once per
session and never changes inside it, so the provider's cache holds from the first step to the last.
"""
import datetime
import hashlib
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

from . import home, provider, tools

LOOK_BACK = ("[harness] Look back over this turn. Is there something you would want next time? A billing or payer "
             "lesson goes in skills/billing-mind/SKILL.md (or its CSVs), a lesson about one job in the skill of that "
             "job, a staff member's preference in their users/ file, a durable fact about the practice in BODY.md. "
             "Never PHI. Edit the files now, then answer in a few words. If there is nothing, answer `nothing to keep`.")
COMPACT = ("[harness] The conversation is long. Write a summary that lets you continue without it: what was asked, "
           "what is done, what is left, chart ids and file paths you need. Plain text, no tools.")


class BaaRequired(SystemExit):
    pass


class Agent:
    def __init__(self, cfg, session=None, user=None, on_event=None, tool_names=None):
        if not cfg.get("baa") and not cfg.get("demo"):
            raise BaaRequired(
                "practiceOS sends PHI to the model. Set \"baa\": true in config.json once you have a signed BAA with "
                "your model provider, or run `pos demo` for synthetic patients only.")
        self.cfg, self.user, self.on_event = cfg, user, on_event or (lambda e: None)
        os.makedirs(home.SESSIONS, exist_ok=True)
        self.sid = session or datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + os.urandom(2).hex()
        self.file = os.path.join(home.SESSIONS, f"{self.sid}.jsonl")
        self.messages, self.told = [], None
        if os.path.exists(self.file):
            for line in open(self.file):
                rec = json.loads(line)
                if "m" in rec:
                    self.messages.append(rec["m"])
                elif "compact" in rec:
                    self.messages = rec["compact"]
                elif "told" in rec:
                    self.told = rec["told"]
        self.system = home.prompt(cfg)
        self.tools = [t for t in tools.schemas() if not tool_names or t["name"] in tool_names]
        self.usage = {"in": 0, "cached": 0, "out": 0, "calls": 0}

    def log(self, rec):
        with open(self.file, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def add(self, msg):
        self.messages.append(msg)
        self.log({"m": msg})

    def who(self):
        """Who writes, said once before their message, and again when another writes or their file changed."""
        if not self.user:
            return []
        text = home.read(f"users/{self.user}.md", 2000)
        told = [self.user, hashlib.sha1(text.encode()).hexdigest()[:12]]
        if told == self.told:
            return []
        self.told = told
        self.log({"told": told})
        return [{"type": "text", "text": f"[harness] The writer is {self.user}. users/{self.user}.md:\n"
                                         f"{text or '(no file yet: write one as you learn who they are)'}"}]

    def step(self):
        provider.current_session = self.sid
        reply = provider.call(self.cfg, self.system, self.messages, self.tools)
        for k in ("in", "cached", "out"):
            self.usage[k] += reply["usage"][k]
        self.last_in = reply["usage"]["in"]
        self.add({"role": "assistant", "content": reply["content"] or [{"type": "text", "text": "(empty)"}]})
        return reply

    def loop(self):
        """Steps until an answer; returns (answer, tool calls made)."""
        calls = 0
        for _ in range(self.cfg["max_steps"]):
            reply = self.step()
            uses = [b for b in reply["content"] if b["type"] == "tool_use"]
            text = "".join(b.get("text", "") for b in reply["content"] if b["type"] == "text").strip()
            if text:
                self.on_event({"type": "text", "text": text})
            if reply["stop"] != "tool_use" or not uses:
                if reply["stop"] == "max_tokens":
                    text += "\n[cut off at max_tokens]"
                return text, calls
            for u in uses:
                self.on_event({"type": "tool", "name": u["name"], "summary": tools.summary(u["name"], u["input"])})
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda u: tools.run(u["name"], u["input"]), uses))
            calls += len(uses)
            self.usage["calls"] += len(uses)
            self.add({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": u["id"], "content": c, **({"is_error": True} if err else {})}
                for u, (c, err) in zip(uses, results)]})
        return "[stopped: too many steps. The work so far is in the session; say `continue` to go on]", calls

    def turn(self, text):
        self.add({"role": "user", "content": self.who() + [{"type": "text", "text": text}]})
        answer, calls = self.loop()
        if self.cfg["learn_after"] and calls >= self.cfg["learn_after"] and "[cut off" not in answer:
            self.add({"role": "user", "content": [{"type": "text", "text": LOOK_BACK}]})
            self.loop()
        if getattr(self, "last_in", 0) > self.cfg["compact_at"]:
            self.compact()
        commit(self.sid)
        self.on_event({"type": "done", "text": answer, "session": self.sid, "usage": self.usage})
        return answer

    def compact(self):
        self.messages.append({"role": "user", "content": [{"type": "text", "text": COMPACT}]})
        reply = provider.call(self.cfg, self.system, self.messages, [])
        summary = "".join(b.get("text", "") for b in reply["content"] if b["type"] == "text")
        self.messages = [{"role": "user", "content": [{"type": "text", "text": "[harness] Summary of the "
                                                       "conversation so far:\n" + summary}]},
                         {"role": "assistant", "content": [{"type": "text", "text": "Understood. I'll go on from there."}]}]
        self.log({"compact": self.messages})


def commit(sid):
    """With the home under git, every turn that changed a skill, the memory or the calendar is one commit.
    The message names the session and the files, never the prompt: a prompt can hold PHI."""
    if not os.path.isdir(home.path(".git")):
        return
    git = ["git", "-C", home.HOME]
    subprocess.run(git + ["add", "-A"], capture_output=True)
    staged = subprocess.run(git + ["diff", "--cached", "--name-only"], capture_output=True, text=True).stdout.split()
    leaked = [f for f in staged if f.startswith(("records/", "inbox/"))]
    if leaked:  # .gitignore should make this impossible; if someone removed it, refuse loudly
        subprocess.run(git + ["reset", "-q"], capture_output=True)
        raise RuntimeError(f"refusing to commit PHI paths: {leaked[:3]}. Restore .gitignore.")
    if staged:
        msg = f"session {sid}: " + ", ".join(staged[:6]) + (f" and {len(staged) - 6} more" if len(staged) > 6 else "")
        subprocess.run(git + ["-c", "user.name=practiceOS", "-c", "user.email=agent@practiceos.local",
                              "commit", "-q", "-m", msg], capture_output=True)
