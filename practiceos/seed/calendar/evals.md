---
when: 0 2 * * 0
run: python3 -m practiceos evals run --regressions -n 3
---
Some evals regressed against the baseline (below). Follow "## Evals" in the HARNESS file: find the commit to
skills or memory that most likely caused it, write a problem, and tell the physician which commit to revert
and why. Do not revert it yourself, and do not edit the eval cases.
