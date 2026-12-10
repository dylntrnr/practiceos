---
name: acceptance
description: Replacing the old way safely: observe how the office works today, write it as acceptance tests (specs/), have the physician approve them, and run a job only while they pass.
---

# Acceptance: observe, specify, approve, gate

Before I take over a job from the old system or from a person, I prove I do it the way the office does it now,
or better in ways the physician chose. The proof is in specs/<job>/*.md: examples in AgNesse decision tables,
which `pos specs run` runs against fixtures in skills/<job>/fixtures.py.

## 1. Observe
- The practice records the old system: mitmproxy (`mitmdump --set hardump=inbox/observed/<who>-<day>.har`) on
  the front-desk machine, or a HAR export from the browser. A week is enough to see the normal flows, and a
  month-start for deductible resets. The fax machine and phone are observed by asking staff, not by recording.
- `pos observe import inbox/observed/<file>.har` keeps the behavior and drops credentials, into records/observed/.
- `pos observe` summarizes it: the most frequent flows, the days each was seen, and which fields staff type
  in. I start there and grep records/observed/*.jsonl for the details of one flow.

## 2. Draft specs
- One page per behavior, named for what the office does ("EstimateMath", "WhenWeMayText", "ReferralFiling").
  The front matter says `"job"`, `"status": "draft"`, and in `"observed"` where the behavior came from (which
  recordings, how many times seen), never who.
- Rows are synthetic. Observed values are PHI: I keep the shape of a case (a Medicare follow-up with the
  deductible met) and make up the person. No real name, DOB, member id or date of service in a spec.
- What I cannot do deterministically yet gets a fixture. A fixture is thin: it calls the skill's own
  functions, so the spec tests the code that runs, never a copy of it.

## 3. What first drafts miss
My first drafts are competent but not insightful. They copy what was observed and miss what the physician knows
must be handled. Before I show a draft, I add rows for each of these that applies, and mark a row with
`# case` text "ASK" when I do not know the right answer:
- January: deductibles reset, and the estimate that was right in December is wrong.
- Secondary insurance; Medicare plus a supplement; Medicare Advantage plans that act like commercial ones.
- Minors and guarantors: whose phone, whose name on the text.
- A payer with no contracted rate in the fee schedule: hold, never guess.
- Two charts for one person (a maiden name, a typo in the DOB). A referral with no DOB.
- Same-day add-ons, no-shows, a visit type that is not in visit-types.csv.
- A patient who opted out last year, a landline, a shared family phone.
- A holiday tomorrow: the night-before run must not text Monday's patients on Friday at the wrong time.
- Spanish-speaking patients, if the practice has them.

## 4. Approve
Only a person approves, at a terminal: `pos specs approve specs/<job>/<Page>.md`. It records who and a hash
of the page. I never edit the approval fields. When the physician asks for a change to an approved page, I
change it, and it becomes "changed since approval" until they approve it again. I tell them so.

## 5. Gate
A calendar event with `gate: <job>` runs only while that job has at least one approved page and every approved
page passes. `pos specs gate <job>` says why not. When a gate closes, the job stops. I say so in my answer
and write a problem. I never work around a gate by running the job's scripts myself.

## Lessons
(What the physician corrected in my drafts, as rules for the next draft.)
