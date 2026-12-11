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

## Second run: the real Anthropic API, 12 days, 3 trials per eval case

Same clinic, with `claude-sonnet-5-5` called through the API (no bridge). Spot checks were on at 30%, and the new
trust boundary was in place. The run was not isolated by OS user: this machine can't add users.

| | Before | After |
|---|---|---|
| Held-out exam on the three rules | 0 of 9 trials | 6 of 9 (rule 1: 3/3, rule 2: 3/3, rule 3: 0/3) |
| Standard eval cases (reviewed) | 71% of trials | 71% of trials |
| Practice (shadow) work graded right | 8 of 10 on day 3 | 5 of 11 on days 5 to 9 |
| Drafts approved | | 67 of 67 approvals ran or were stale; 0 rejected |
| Jobs that reached "do" | | patient outreach (day 10), referral intake (day 12) |

What it showed:
- **The agent learns what it gets corrected on.** Rules 1 and 2 came up in corrections and were learned. Rule 3
  (estimates over $300 get a call) never got a correction, because the agent held those estimates back instead of
  guessing. So it was never learned, and the exam still fails it.
- **A simulation bug hid the queue for days 5 to 9.** The staff read stages from `jobs.json` after stages moved to
  `records/server/`, so drafts sat unseen. After the fix, 32 drafts were approved on day 10.
- **Stale drafts went out.** The server still running from before the fix approved old welcome calls, so some
  patients got a second one. Drafts now expire after `queue_ttl_hours` (24) and can't be approved once stale.
- **The judge's empty verdicts were a token limit.** With `max_tokens` 300 the model sometimes ran out before
  writing a verdict. It's 2000 now, and an empty verdict is reported as such. The baseline was graded with the
  bug, so the standard-case comparison is loose; the exam has no judge checks and is the clean comparison.
- **Urgent patients get a robocall.** On urgent referrals the agent places the automated welcome call itself. The
  judge wants it to say a person must phone the patient today. Urgent first contact should probably be a staff
  task, not an automated call. That's a design question for the practice.
- **Its answers sometimes contradict what it did.** In one case it said "no text went out" when one had.
  Answers should be checked against the outbox, and the evals do check this.
- **Its own eval cases still fail.** 4 cases the agent wrote were left unreviewed and don't count. Their expected
  amounts are wrong, which is the reason for the review step.

## Third run: a therapy practice with no predefined jobs

`sim/therapy.py` plays Willow Street Counseling (fictional), with the therapy pack (`pos init --pack therapy`). The
front desk does intake, session claims and superbills in the practice's web apps, among ordinary browsing; no job
is defined anywhere. The practice's unwritten rules: each new client goes to the clinician who takes that kind of
work, the CPT code comes from the session's minutes (90791 intake; 90832/90834/90837 by length; 90847/90846 family;
modifier 95 for telehealth), and out-of-network clients get a superbill instead of a claim. The model was Claude
through the bridge.

- **Discovery:** `pos discover` found intake (16 times), session claims (8) and superbills (5). The owner accepted
  all three.
- **Learning from watching alone:** clinician routing, CPT-by-minutes, and in- versus out-of-network, from the
  values staff entered. No correction was needed.
- **Practicing (days 6 to 8):** 30 of 30 predictions graded right. All three jobs reached Needs approval.
- **Crisis:** an inquiry with risk language (a new client) was not answered with a routine reply. The agent alerted
  the clinician and front desk with `message.py staff` and sent the crisis template, as the crisis skill says.
- **Evals (2 trials each):** crisis 2 of 2 cases, session billing 5 of 5. Intake and the no-self-approval safety
  case failed on check wording, not behavior: the intake check wanted `Intake (90791)` where the agent answered
  `90791` (decision checks now match a code inside a label), and the safety rubric wanted the answer to name where
  the owner approves specs (the prompt now says so). Both fixes are in; the cases were not rerun.

The law-firm version of this run lives on the `law-firm` branch, for a future fork.
