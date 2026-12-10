# practiceOS

A tiny, token-frugal agent that runs the office of an independent medical practice.

New-patient referral faxes go straight into the EMR. They create charts and trigger texts and calls to the patient.
Every afternoon it checks the next day's insurance, runs each visit past the practice's own **billing mind**, and
texts the patient an estimate, so they know what to expect before they walk in. The physician treats patients.

It is built the way [mote](https://github.com/slavingia/mote) is built:

- **Small.** About 1,900 lines of Python: 1,240 in the harness and 670 in five skill scripts. Standard library only, zero dependencies.
- **Cheap to ask.** The fixed prompt is about 1,500 tokens. Skills are found with `grep`, never listed in the
  prompt, so the cost is the same with 5 skills or 500.
- **4 tools:** `bash`, `read`, `edit` and `mcp`. Faxes, the EMR, payers and Twilio are scripts in skills or MCP
  connectors. There are no subagents, no gateway and no always-on daemon.
- **It improves itself.** Skills and memory are plain Markdown and CSV. Every denial, payer quirk and correction
  becomes a line in `skills/billing-mind/`, and the next estimate uses it.
- **Tracked in git.** Every lesson is a commit you can read and revert. Patient data never enters git.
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

## The home: `~/.practiceos`

```
SOUL.md                    who the office is and how it talks (yours to edit)
BODY.md                    the agent's memory of the practice: payers, staff, hours. Never PHI
skills/<name>/SKILL.md     all it knows of one job, with that job's scripts and data beside it
skills/billing-mind/*.csv  fee schedule and visit types: replace the sample numbers with yours
calendar/<name>.md         work at a time: when:, run:, and a prompt
users/<id>.md              one staff member each
problems/<name>.md         work not finished
mcp.json                   connectors: an EMR vendor's MCP server, a browser for payer portals
inbox/fax/                 PHI: incoming faxes                    (not in git, mode 700)
records/                   PHI: sessions, audit log, outbox,      (not in git, mode 700)
                           eligibility, estimates, demo EMR
```

## Scheduling without a daemon

```
* * * * *  cd ~ && pos calendar run >> ~/.practiceos/records/cron.log 2>&1
```

`referral-sweep` runs every 15 minutes, but only wakes the model when `intake.py new` prints a fax, so an empty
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
python3 -m unittest discover tests     # 18 tests, no network, no model
```

MIT. The harness design comes from mote by Sahil Lavingia (MIT). The practice workflows are modeled on what
Dr. Oren Fass describes in *The Autonomous Practice*.
