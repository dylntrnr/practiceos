# A 4-week pilot with one practice

This is a playbook for running practiceOS at one friendly practice for four weeks. The goal is to learn whether
it saves staff time without new risk, using one job: **insurance checks** (the `eligibility` job). The other
jobs stay at watch for the whole pilot.

| Week | Insurance checks | Everything else | What staff do differently |
|---|---|---|---|
| 0 | Setup | Setup | A one-hour training. Sign the watcher notice. |
| 1 | watch | watch | Nothing. Work as usual with the watcher on. |
| 2 | watch | watch | Nothing. The physician reads draft tests on the Tests screen. |
| 3 | shadow | watch | Grade the agent's guesses on Today. Keep doing every check yourselves. |
| 4 | draft | watch | Approve or reject each action on Today before it happens. |

practiceOS will not reach "do" (acting alone) in this pilot. That is on purpose.

Roles to fill before week 0:

| Role | Who | Time it takes |
|---|---|---|
| Physician | `[[BLANK]]` | 10 minutes a week, plus moving the job twice |
| Pilot lead (usually the practice manager) | `[[BLANK]]` | The daily 5-minute check-in |
| Front-desk grader | `[[BLANK]]` | 5 to 10 minutes a day in weeks 3 and 4 |
| Technical owner (host, consultant or IT) | `[[BLANK]]` | Setup, then on call |

## Week 0: setup checklist

Paperwork first. No real patient data reaches practiceOS until every box in this section is checked.

- [ ] BAA signed between the practice and the host, if hosted ([compliance/baa-template.md](compliance/baa-template.md)).
- [ ] BAAs in place with the AI model provider, the clearinghouse, and the hosting provider
      ([compliance/subprocessors.md](compliance/subprocessors.md)). Fax and texting BAAs too if those will be
      connected, even though those jobs stay at watch.
- [ ] Risk assessment filled in and signed ([compliance/risk-assessment.md](compliance/risk-assessment.md)).
- [ ] Watcher notice given to every person at a watched computer, and acknowledgments signed
      ([compliance/watcher-notice.md](compliance/watcher-notice.md)).
- [ ] Retention schedule agreed, and someone named to run it
      ([compliance/retention-and-incidents.md](compliance/retention-and-incidents.md)).
- [ ] Incident contacts filled in (the table at the end of the runbook).

Then the install. See [install.md](install.md) for the steps.

- [ ] practiceOS installed (self-hosted) or the practice created on the host (`pos host create`).
- [ ] Full-disk encryption on the server and on every watched front-desk computer.
- [ ] `pos serve` behind TLS.
- [ ] Backups running, and one restore tested.
- [ ] Logins made with `pos staff add` for the physician (`--role physician`) and each staff member. One per
      person. Links sent privately.
- [ ] Setup screen worked through: practice, team, AI model under a BAA, fee schedule, EMR, insurance checks,
      watcher, background work. (Fax and texting can wait.)
- [ ] `agent_user` set in `config.json`, so the agent's commands run as a separate OS user.
- [ ] Watcher installed on `[[BLANK: number]]` front-desk computers, one token per computer. Site list holds only
      the EMR, the payer portals and the clearinghouse or eligibility site. The pilot lead approved the list.
- [ ] Every job shows "Learning" (watch) on the Jobs screen.
- [ ] Baseline timed (see "What to measure"): staff time per insurance check, and checks per day.

Training (one hour, the pilot lead and front desk):

- [ ] Run a demo practice with synthetic patients, in a separate home so it never mixes with real data:
      `POS_HOME=~/practiceos-demo pos demo`. Walk through Today, Jobs, Ask and Tests on it.
- [ ] Show the watcher pill, the REC badge, and how to pause.
- [ ] Explain grading: "right" or "wrong", and a note when wrong. The note is how it learns.
- [ ] Explain who to call and when (the incident runbook).

**Go/no-go to start week 1:** every paperwork box is checked, `"baa": true` is set only after the model BAA is
signed, the watcher sends a test event, and the physician says go.

## Weeks 1 and 2: watch only

practiceOS learns. It cannot act: at watch the scripts refuse.

What happens:

- The watcher records how staff check insurance in the EMR and the payer portals.
- Each weekday at 7 pm the `learn-from-watching` event turns new activity into the job's skill and draft
  acceptance tests. It writes no patient data into either.
- The Jobs screen shows "Learning" and a count of actions observed.

What the pilot lead does:

- Daily check-in (below).
- End of week 1: open one day of watcher data with the technical owner and check it holds nothing it should not
  (a site off the list, a personal page, a secret field). Fix the site list if needed.

What the physician does in week 2:

- Read the draft tests for insurance checks on the Tests screen. Tell the agent in Ask what is wrong ("Medicare
  Advantage plans need the plan name, not just Medicare"). Approve nothing yet unless it is right.

**Go/no-go to move insurance checks to shadow (end of week 2):**

| Check | Go |
|---|---|
| Watched actions | The Jobs screen shows no remaining need for "eligibility". It wants about 200 observed actions in 30 days on the job's sites. |
| Clearinghouse | BAA signed, key stored, and the Setup step "Insurance checks" is done. |
| Spot test | The technical owner asks in Ask: "Check insurance for `<chart id>`" for 3 patients staff already checked. All 3 match the staff result. |
| Watcher | No open watcher concern from staff. |
| Incidents | None open. |
| Physician | Agrees. Moves the job on the Jobs screen. |

If no-go: stay at watch another week. Do not lower the bar.

## Week 3: insurance checks in shadow

practiceOS does each check as if it were real. Any action it would take (for example a text to a patient whose
coverage could not be confirmed) is recorded as a guess and **not** done. Staff still do every check themselves.

Note: the nightly `tomorrow-estimates` event is gated on the cost-estimates job, which stays at watch, so it will
not run. Add a calendar event for insurance checks alone. The technical owner saves this as
`calendar/pilot-eligibility.md` in the home:

```
---
when: 0 14 * * 1-5
gate: eligibility
run: python3 skills/emr/emr.py appointments --date next
---
Tomorrow's schedule is below. Check insurance for every patient, following skills/eligibility/SKILL.md. Do not
estimate costs. For each coverage problem, follow the skill. Answer staff in one line per patient, by chart id:
active or not, copay, deductible left, and anything to check. If the schedule is empty, answer [SILENT].
```

Each afternoon:

1. At 2 pm practiceOS checks tomorrow's patients. Its answer appears under "What I did" on Today.
2. The front desk does its own checks as usual.
3. The grader compares, using the pilot tally sheet (below), and grades every item under "Was I right?" on
   Today. Every "wrong" gets a one-line note.

**Go/no-go to move insurance checks to draft (end of week 3):**

| Check | Go |
|---|---|
| Ladder bar | The Jobs screen shows no remaining need: at least 20 graded, at least 80% right. |
| Tally sheet | At least 90% of patients match the staff result on active/inactive, and no wrong "active" for a patient who was not covered. |
| Corrections | Every "wrong" has a note, and the agent has written a lesson for each. |
| Incidents | None. |
| Staff | The grader says the guesses are useful, not noise. |
| Physician | Agrees. Moves the job on the Jobs screen. |

If no-go because of too few graded items (likely in a small practice, where few patients have coverage
problems): stay in shadow for week 4 and extend the pilot. If no-go because of accuracy: stay in shadow, read
the corrections with the physician, and retry after a week.

## Week 4: insurance checks in draft

Now each action waits under "Needs your OK" on Today. Approving runs exactly that action. Rejecting stops it.
Staff keep checking a sample themselves.

Each afternoon:

1. practiceOS checks tomorrow's patients at 2 pm.
2. The front desk reads its summary and, for at least `[[BLANK: e.g. 5]]` patients a day, checks them by hand.
3. Someone approves or rejects every item under "Needs your OK" before `[[BLANK: e.g. 4 pm]]`. Reject with a
   note when wrong.

Stop rule: one wrong action that reaches a patient (wrong text, wrong patient) moves the job back. The physician
uses the Jobs screen, or at a terminal: `pos jobs eligibility shadow`. Then follow the runbook in
[compliance/retention-and-incidents.md](compliance/retention-and-incidents.md).

**Go/no-go at the end of the pilot (continue with this practice):**

| Check | Go |
|---|---|
| Time | Staff minutes saved per day is above zero on insurance checks, counting grading and approving time. |
| Accuracy | Approvals at least 95% of decided items, and the tally sheet at least 95% match. |
| Incidents | No breach. Any other incident was found by the controls (a rejection, a grade, a spot check) and not by a patient. |
| Staff | The front desk wants to keep it. |
| Physician | Agrees. Then pick the next job to start in shadow, usually referral intake. |

## What to measure

Keep it to four numbers. Write them down every Friday.

| Metric | How to get it | Target |
|---|---|---|
| **Staff minutes saved per day** | Baseline in week 0: time 10 insurance checks done the usual way; minutes per check times checks per day. Each week: minutes staff spent checking, grading and approving. Saved = baseline minus now. | Week 3: about zero (staff do both). Week 4: positive. |
| **Graded accuracy** | Jobs screen: right out of graded, for the current stage. Plus the tally sheet. | 80% or more in shadow. 95% or more in draft. |
| **Approvals** | Count approved, rejected, and failed on Today and under "What I did". | 95% or more approved in week 4. |
| **Incidents** | Count anything in the runbook: wrong text, wrong chart, leaked key, PHI where it should not be, watcher concern. Record severity. | Zero breaches. |

Also note, without a target: model cost per day (the technical owner can see it in the provider's console), and
how many coverage problems practiceOS found that staff missed, or the reverse.

### Pilot tally sheet (weeks 3 and 4)

One row per patient checked. Use chart ids, not names. Keep this sheet with the other PHI, or on paper in a locked
drawer, and destroy it at the end of the pilot per the retention schedule.

| Date | Chart id | Staff: active? | practiceOS: active? | Copay match? | Deductible match? | Notes |
|---|---|---|---|---|---|---|
| | | | | | | |

## The daily 5-minute check-in

The pilot lead runs it, standing, at the same time each day (`[[BLANK: e.g. 8:45 am]]`). The front desk and,
when they can, the technical owner. Read these out loud and write one line of answers.

1. "Open Today. How many items wait under Needs your OK, and how many under Was I right?" Clear them today.
2. "Open Jobs. What stage is insurance checks at, and what does it say it still needs?"
3. "Did anything look wrong yesterday? Anything practiceOS did, or the watcher recorded, that worried you?"
   If yes, is it an incident? Use the runbook.
4. "Did anyone pause the watcher for work, and why?" (Pausing for personal things is fine and need not be
   reported.)
5. "How many minutes did grading and approving take yesterday?" Write it down.
6. "Anything to tell the physician?" If yes, the pilot lead sends it today.

## One-page summary for the physician

Print this page and hand it over.

---

**practiceOS pilot: what you are agreeing to**

**What it is.** An AI assistant for the front office. It learns jobs by watching staff, then takes them over
one at a time, only as fast as it proves itself. You decide every step up.

**What we are piloting.** One job: insurance checks for tomorrow's patients. Four weeks. All other jobs only
watch.

**The four stages**

| Stage | What it does | Your role |
|---|---|---|
| Watch ("Learning") | Nothing. Learns from what staff do. | Read its draft tests on the Tests screen in week 2. |
| Shadow ("Practicing") | Does the job on paper. Nothing happens. Staff grade it. | Move it here at the end of week 2 if the checks pass. |
| Draft ("Needs approval") | Does the job, but a person approves each action first. | Move it here at the end of week 3 if it is 80% right over 20 graded. |
| Do ("Doing it") | Acts alone. | Not in this pilot. |

Only you can move a job up. It cannot move itself. You can move it back down any time, on the Jobs screen.

**Your time.** About 10 minutes a week, plus two decisions.

**What protects patients.**
- Patient data stays in two locked folders on the server, never in its memory or its code history.
- Every touch of a chart is logged: who, what, which patient, when.
- Texts to patients never name a diagnosis or test result.
- Anything clinical comes to you. It does not decide clinical questions.
- Every vendor that sees patient data has signed a BAA.

**What we measure.** Staff minutes saved per day, graded accuracy, approvals, and incidents. You get the four
numbers every Friday.

**When we stop.** Any breach. Any wrong action that reaches a patient moves the job back at once. If staff do
not want it at the end, we stop.

**Your decisions**

| When | Decision | Your answer |
|---|---|---|
| End of week 0 | Start watching? | |
| End of week 2 | Move insurance checks to shadow? | |
| End of week 3 | Move insurance checks to draft? | |
| End of week 4 | Continue, and which job next? | |

Questions: the pilot lead `[[BLANK: name, phone]]`, or the technical owner `[[BLANK: name, phone]]`.

---
