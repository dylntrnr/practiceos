# practiceOS

A tiny, token-frugal agent that runs the office of an independent medical practice.

New-patient referral faxes go straight into the EMR. They create charts and trigger texts and calls to the patient.
Every afternoon it checks the next day's insurance, runs each visit past the practice's own **billing mind**, and
texts the patient an estimate, so they know what to expect before they walk in. The physician treats patients.

It is built the way [mote](https://github.com/slavingia/mote) is built:

- **Small.** About 2,300 lines of Python: 1,580 in the harness and 750 in the skills' scripts and fixtures. Standard library only, zero dependencies.
- **Cheap to ask.** The fixed prompt is about 1,500 tokens. Skills are found with `grep`, never listed in the
  prompt, so the cost is the same with 5 skills or 500.
- **4 tools:** `bash`, `read`, `edit` and `mcp`. Faxes, the EMR, payers and Twilio are scripts in skills or MCP
  connectors. There are no subagents, no gateway and no always-on daemon.
- **It improves itself.** Skills and memory are plain Markdown and CSV. Every denial, payer quirk and correction
  becomes a line in `skills/billing-mind/`, and the next estimate uses it.
- **Tracked in git.** Every lesson is a commit you can read and revert. Patient data never enters git.
- **It proves itself before it takes over a job.** Record how the office works today, turn the recordings into
  acceptance tests, and have the physician fix them until they look right. A job runs unattended only while its
  approved tests pass. See [Replacing the old way](#replacing-the-old-way).
- **No app, just a harness.** `pos --json` speaks JSON lines. `pos serve` speaks the OpenAI chat completions API,
  so a staff chat page, a phone tree or an EMR sidebar can sit in front of it.

## Try it in two minutes (synthetic patients, nothing leaves the machine)

```
pipx install ./practiceos            # or: uv tool install ./practiceos   (Python 3.10+)
pos demo                             # a fake eye practice: 3 patients tomorrow, 1 referral fax waiting
export ANTHROPIC_API_KEY=...
pos "process the new referral faxes"
pos "run tomorrow's eligibility and estimates"
pos                                  # chat
```

The scripts work without a model too:

```
cd ~/.practiceos
python3 skills/eligibility/eligibility.py day --date next
python3 skills/billing-mind/estimate.py P1002 --date next
```

## The jobs

| Job | Skill | How |
|---|---|---|
| Referral fax → chart | `referral-intake` | The fax service drops files in `inbox/fax/`. The model reads the page (PDF and images natively, so scans need no OCR) and extracts the patient and the referral. `intake.py file` finds or creates the chart, attaches the fax and writes the referral note. Urgent referrals go to the physician at once. |
| Texts and calls | `patient-outreach` | Twilio, under a BAA. Templates with no clinical detail, STOP honored, quiet hours enforced. No reply in 24 h means a call; no booking after that means a person takes over. |
| Tomorrow's insurance | `eligibility` | X12 270/271 through a clearinghouse (Stedi's JSON API), normalized to copay, coinsurance, deductible and out-of-pocket remaining. Portal-only payers go through a browser MCP connector, with the path through the site written into the skill. |
| AI billing mind | `billing-mind` | The practice's fee schedule, contracted rates, visit-type → CPT map, payer rules and denial lessons. `estimate.py` does the math deterministically. The model decides what to trust and what to hold for the biller. |
| Estimates in advance | `billing-mind` | The `tomorrow-estimates` calendar event runs at 3 pm on weekdays: eligibility, then an estimate, then a text, then five lines to the physician. |
| The EMR | `emr` | FHIR R4 (Patient, Coverage, Appointment, DocumentReference), or a local store in demo mode. |

## Replacing the old way

This follows Uncle Bob's approach to replacing a legacy system: record how it is used, have agents turn the
recordings into acceptance tests, then tune the tests by hand. The agents' first drafts are competent but not
insightful, so the person who knows the business fixes them until they look right.

1. **Observe.** Put a man-in-the-middle proxy on the front-desk machine for a week:
   `mitmdump --set hardump=~/.practiceos/inbox/observed/frontdesk-mon.har`. Or export a HAR from the browser's
   DevTools. Record the PM/EMR web app, the payer portals and the fax site.
   `pos observe import <file.har>` keeps the behavior and drops cookies, auth headers and password fields. What
   it keeps is PHI, so it goes to `records/observed/`. `pos observe` summarizes the flows: which pages, how often,
   on how many days, and which fields staff type in.
2. **Draft.** The agent writes `specs/<job>/<Page>.md`: examples as decision tables in
   [AgNesse](https://github.com/unclebob/agnesse)'s page format (a JSON object, then Markdown tables). Every row is
   synthetic: it keeps the shape of a case and invents the person. `skills/acceptance/SKILL.md` gives it a list
   of what first drafts miss: January deductible resets, secondary insurance, Medicare Advantage, guarantors,
   duplicate charts, holidays and more.
3. **Tune.** The physician reads the tables and tells the agent what's wrong. `pos specs` runs every page against
   fixtures that call the skills' real code (`skills/<job>/fixtures.py`).
4. **Approve.** `pos specs approve <page>` works only for a person at a terminal. The agent's shell has none.
   It records who approved and a hash of the page. If anyone, the agent included, edits an approved page, the
   page becomes "changed since approval" and no longer counts.
5. **Gate.** A calendar job with `gate: <job>` runs only while that job has approved pages and all of them pass.
   A new install runs nothing unattended until the physician has approved its specs.

```
| decision:Estimate | | | | | | | | |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| # case | payer | active | copay | coinsurance | deductible left | cpts | total? | held? |
| Medicare new patient: refraction is self-pay | Medicare | yes | 0 | 0.2 | 0 | 92004;92015 | 75.00 | no |
| A payer with no contracted rate is held, not guessed | Cigna | yes | 40 | 0.2 | 0 | 92014 | | yes |
```

The runner is about 200 lines of standard library Python and handles decision tables only. The pages are in
AgNesse's format, so AgNesse can render them, but running them under AgNesse's Slim would need a Python Slim server.

## The home: `~/.practiceos`

```
SOUL.md                    who the office is and how it talks (yours to edit)
BODY.md                    the agent's memory of the practice: payers, staff, hours. Never PHI
skills/<name>/SKILL.md     all it knows of one job, with that job's scripts and data beside it
skills/billing-mind/*.csv  fee schedule and visit types: replace the sample numbers with yours
calendar/<name>.md         work at a time: when:, gate:, run:, and a prompt
specs/<job>/<Page>.md      acceptance tests, approved by the physician (in git, synthetic only)
users/<id>.md              one staff member each
problems/<name>.md         work not finished
mcp.json                   connectors: an EMR vendor's MCP server, a browser for payer portals
inbox/fax/, inbox/observed/  PHI: incoming faxes, raw recordings  (not in git, mode 700)
records/                   PHI: sessions, audit log, outbox,      (not in git, mode 700)
                           eligibility, estimates, demo EMR
```

## Scheduling without a daemon

```
* * * * *  cd ~ && pos calendar run >> ~/.practiceos/records/cron.log 2>&1
```

Each job runs only while its gate is open (see above). `referral-sweep` runs every 15 minutes, but only wakes the model when `intake.py new` prints a fax, so an empty
inbox costs zero tokens. `tomorrow-estimates` runs at `0 15 * * 1-5`. `outreach-followup` runs every 2 hours.

## Commands

```
pos init | demo | home
pos ["prompt"] [-c] [--session id] [--user id] [-m model] [--tools bash,read]
pos --json                 {"prompt": "...", "user": "frontdesk"} in, events out
pos serve [port] [--host]  OpenAI-compatible; needs POS_SERVE_KEY
pos calendar [run]
pos recall <words>
pos git
pos mcp [server [tool [json]]]
pos secret <folder> <NAME> e.g. pos secret skills/eligibility STEDI_API_KEY
pos audit [n]
pos observe [import <file.har> [label]]
pos specs [run [job|page]] | approve <page> | gate <job>
```

## HIPAA: what this does and does not do

The software helps. It does not make you compliant. You are the covered entity.

- **It refuses to run on real data without a BAA.** The agent sends PHI to the model, so it will not start unless
  `config.json` has `"baa": true`, which you set after you sign a BAA with your model provider (Anthropic's API,
  AWS Bedrock or Google Vertex all offer them). Demo mode runs without one because its patients are synthetic.
- **Every vendor in the path needs a BAA:** the model, the fax service, Twilio, the clearinghouse and the EMR.
- **PHI has two homes, `records/` and `inbox/`.** Both are git-ignored and mode 700. The commit hook refuses to commit
  them even if someone edits `.gitignore`. Commit messages name files, never prompts.
- **An audit log.** Every script that touches a chart appends who, what, which chart and when to `records/audit.jsonl`.
- **Minimum necessary,** in the prompt and in the skills: no diagnosis in a text, and no patient in a skill, the memory or a commit.
- **Yours to do:** full-disk encryption, OS accounts and access control, backups, a risk assessment, staff
  training, and checking what a vendor's MCP server does before you add it. `pos serve` must sit behind TLS.

Clinical judgement stays with the physician. The agent runs the office and puts anything clinical in front of the
doctor. It does not decide.

## Config

`config.json`: `provider` (`anthropic`, or `openai` for any OpenAI-compatible server: set `OPENAI_BASE_URL`),
`model` (default `claude-sonnet-5-5`), `baa`, `demo`, `practice`, `owner`, `npi`, `learn_after` (tool calls before
the look back, default 8), `compact_at` (default 100,000 tokens), `extra` (merged into every request body).

## Development

```
python3 -m unittest discover tests     # 23 tests, no network, no model
```

MIT. The harness design comes from mote by Sahil Lavingia (MIT). The practice workflows are modeled on what
Dr. Oren Fass describes in *The Autonomous Practice*. The observe-specify-approve loop follows Robert C. Martin's
work on replacing a legacy system, and the spec pages use AgNesse's format.
