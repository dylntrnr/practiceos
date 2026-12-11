---
when: every 15m
run: python3 -m practiceos inbox
---
New work arrived (paths below). For each item: decide which accepted job covers it (`pos jobs`, and the job's
skill), and do it the way the skill says, through the job's scripts. The job's stage decides whether your action
is a prediction, a draft for approval, or done. If no job covers an item, leave it where it is for staff and say
so in one line. Answer with one line per item, by record id, putting anything with a deadline first.
