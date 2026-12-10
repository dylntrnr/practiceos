# Contributing to practiceOS

Thanks for helping independent practices survive. A few rules keep this project small and safe.

## Ground rules

- **No PHI, ever.** No real patient data in issues, pull requests, tests, specs, evals or fixtures. Make it up.
  The demo practice (`pos demo`) is synthetic, so use it.
- **Standard library only** for the Python, and plain JS with no build step for the extension and web app.
- **Small.** Read the code before adding to it. A new feature should be a skill, script or file in the home before
  it is code in the harness.
- **Tests pass:** `python3 -m unittest discover tests`. They make no network calls and run no model.

## The most useful contributions

1. **EMR connections.** Make `skills/emr/emr.py` work with a real EMR, and document its quirks in `skills/emr/SKILL.md`.
2. **Payer knowledge.** Add clearinghouse payer ids, portal paths, and coding rules to the skills. Cite sources.
3. **Specialty seeds.** Add visit types, fee-schedule shapes and specs for specialties other than ophthalmology.
4. **Eval cases** for judgement the agent gets wrong (`evals/<job>/<case>.json`).
5. **Fax and texting providers**, alongside the existing folder-drop and Twilio.

## How a change to the agent is judged

Run the evals before and after (`pos evals run`, then `pos evals report`). A change that makes any case worse
needs a reason in the pull request.
