---
when: 0 19 * * 1-5
run: python3 -m practiceos observe --new
---
The watcher saw new staff activity (summary below). For jobs at the watch stage: update each job's skill with
the procedure staff follow (which systems, which steps, which fields), set `sites` for the job in jobs.json if
missing, and draft or extend its specs in specs/<job>/ with synthetic examples. For a job with `discovered_from`
and no skill yet, follow "## Discovering jobs" in the HARNESS file: skill, actions, replay evals. Never PHI in a skill or a spec.
Answer in a few lines what you learned, or [SILENT] if nothing new.
