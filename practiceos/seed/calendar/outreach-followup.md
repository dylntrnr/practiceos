---
when: every 2h
gate: patient-outreach
run: python3 skills/patient-outreach/message.py replies; python3 skills/patient-outreach/message.py followups --hours 24
---
Patient replies and quiet referrals are below. Follow skills/patient-outreach/SKILL.md: answer replies or route
them to staff, and call each referral that went quiet for 24 hours (`message.py call`). Answer [SILENT] if no
person needs to act.
