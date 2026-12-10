---
when: every 15m
gate: patient-outreach
run: python3 skills/referral-intake/intake.py new
---
New faxes arrived (paths below). Follow skills/referral-intake/SKILL.md for each: read, decide, file, welcome
text, eligibility. Answer with one line per fax, by chart id. Put urgent referrals first, marked URGENT.
