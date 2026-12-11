# A 9-day simulated clinic

`sim/` runs practiceOS at Cedar Ridge Eye Care, a fictional practice: synthetic patients, referral faxes, payers and
a schedule, plus simulated staff who follow three office rules that appear in no file:
1. Lakeside Urgent Care referrals are always urgent.
2. Patients 75 and older get a call, not a text.
3. Estimates over $300 are called, never texted.

The staff grade and approve the agent's work through the real web API. The physician approves specs that pass and
moves jobs up when they're ready. Everything else is the real practiceOS. When no API key exists, a Claude agent
can serve the model requests through `sim/bridge.py` (see `sim/WORKER.md`).

First run (December 2026, Claude Sonnet 5.5 as the model, ladder thresholds compressed to 5 graded actions):

| | Before | After |
|---|---|---|
| Held-out exam on the three rules | 0 of 3 | 3 of 3 |
| Standard eval cases | 5 of 7 | 6 of 7 |
| Practice (shadow) work graded right | 6 of 9 on day 3 | 33 of 33 on days 5 to 8 |
| Drafts approved | | 24 of 24 |
| Actions working alone, day 9, checked against the rules | | 9 of 9 |

Three of the four jobs reached "do". Insurance checks stayed at "shadow" because it only got 3 graded actions.

**What the agent got wrong:**
- It dropped insurance from 5 charts it filed. It fixed the cause and the charts when the biller reported it.
- It misread the fee schedule, until the physician corrected it.
- 3 of its 4 self-written eval cases are shallow.

**What the run found in practiceOS:** 7 bugs, all fixed in the commit that adds `sim/`. Among them, eval folders
named after their case leaked the answer into the prompt.

```
SIM_STATE=/tmp/cedar python3 sim/clinic.py setup
python3 sim/clinic.py exam
python3 sim/clinic.py day 1             # watch days need no model
python3 sim/clinic.py start-day 3       # later days: then point a model worker at the bridge
```
