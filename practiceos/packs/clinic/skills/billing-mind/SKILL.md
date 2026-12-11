---
name: billing-mind
description: The practice's own billing mind: fee schedule, visit types and codes, payer rules, denials and their lessons, patient estimates.
---

# Billing mind

This is the practice's billing brain, and it is the practice's own. It starts generic and becomes theirs. Each
denial, payer quirk and correction from the physician or the biller is written here the day it happens, under
the heading of its payer or its code. The estimate script reads the CSVs, so a fixed number fixes every later
estimate.

## Files
- `fee-schedule.csv`: per CPT: the charge, the self-pay price, `copay_applies` (y for E/M and eye exam codes),
  `noncovered` (y when medical plans exclude it, such as refraction 92015), then one column per payer with
  its allowed amount. The column name is the payer name exactly as the EMR's coverage gives it.
  **The numbers in the seed are made up. Replace them with the practice's real charges and contracted rates
  before any real estimate goes out.**
- `visit-types.csv`: the visit types on the schedule and the CPTs each usually bills. The schedule's visit text
  must match a row, or estimates stop and ask.
- `estimate.py <id> [--date D] [--visit V | --cpt a,b]`: the estimate. See its docstring for the math.

## The night before (calendar: tomorrow-estimates)
For each patient on tomorrow's schedule:
1. `eligibility.py day --date next`: one line each (next is the next business day, as the calendar uses).
2. Inactive or unknown coverage: send the `coverage-problem` text and list them for the front desk.
3. Active: `estimate.py <id> --date next`. If `caveats` holds anything but the OOP cap, do not send; list it
   for the biller. Otherwise send the `estimate` text with date= and amount= (`total`).
4. A self-pay or uninsured patient gets a Good Faith Estimate under the No Surprises Act: in writing, from 1
   business day after scheduling for a visit 3+ days out. Say so to staff; the GFE document is theirs to send
   until a template for it lives here.
5. Answer the physician with: how many checked, coverage problems by chart id, estimates held back and why.

## Coding rules (general, verify against current CPT/CMS guidance)
- New vs established: new means no professional service from this physician or the same specialty in the same
  group within 3 years.
- Eye codes (920xx) and E/M codes (992xx) are alternatives for the same visit. Bill one, not both.
- Refraction (92015) is excluded by Medicare and most medical plans. Collect self-pay, with a signed waiver (an ABN for Medicare).
- Diagnostic tests (OCT 92133/92134, fields 92083, photos 92250) need a supporting diagnosis, and payers limit how often.

## Payer rules
### Medicare
- Annual Part B deductible; then 20% coinsurance. Refraction never covered.
### Blue Cross Blue Shield of Texas
### Aetna

## Denials and lessons
(Each: date, payer, code, denial reason code, what fixed it, the rule for next time. Never a patient's name.)
