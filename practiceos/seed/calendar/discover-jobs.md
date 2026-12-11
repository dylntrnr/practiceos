---
when: 30 18 * * 1-5
run: python3 -m practiceos discover --new
---
practiceOS found work that staff repeat (below). For each candidate, read a few of its occurrences
(`pos discover show <id> --n 5`) and decide what the job is. If it's one coherent job, name it with
`pos discover propose <id> <job-name> "<Title staff would use>" "<one line: what it does and why>"`. If it's noise
(moving between screens, a fragment of a job already named), say so in one line and propose nothing. Only the owner
accepts a job; you propose. Never copy names or other values from the occurrences into these files. Answer with one
line per candidate, or [SILENT] if there are none.
