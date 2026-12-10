---
when: 0 15 * * 1-5
gate: billing-mind
run: python3 skills/emr/emr.py appointments --date next
---
Tomorrow's schedule is below. Follow "The night before" in skills/billing-mind/SKILL.md for every patient:
eligibility, coverage-problem texts, estimates, estimate texts. Answer the physician in five lines or fewer.
If the schedule is empty, answer [SILENT].
