# practiceOS compliance kit

> **Template, not legal advice. Have a healthcare attorney review before use.**

practiceOS helps a practice protect patient data. It does not make the practice HIPAA compliant. The practice is
the covered entity. When someone hosts practiceOS for the practice, the host is a business associate
(see [../hosting.md](../hosting.md)).

This kit gives you starting drafts for the paperwork that goes with running practiceOS. Each one is written for
what the software actually does today. Fill in the blanks, change what does not fit, and have an attorney read it.

## What's in the kit

| Document | Who uses it | What it is for |
|---|---|---|
| [baa-template.md](baa-template.md) | The practice and the host | A Business Associate Agreement between the practice and whoever hosts practiceOS |
| [subprocessors.md](subprocessors.md) | The practice, the host, the attorney | Every vendor that sees patient data, what each one sees, and the BAA each one needs |
| [risk-assessment.md](risk-assessment.md) | The privacy or security officer | A Security Rule risk-assessment worksheet with the practiceOS threats already listed |
| [watcher-notice.md](watcher-notice.md) | Every staff member at a watched computer | A plain-language notice about the watcher extension, and an acknowledgment to sign |
| [retention-and-incidents.md](retention-and-incidents.md) | The physician, the practice manager, the host | How long each kind of record is kept, and what to do when something goes wrong |

Related, outside this folder:

- [../pilot.md](../pilot.md): a 4-week pilot with one practice.
- [../quickstart-practice-manager.md](../quickstart-practice-manager.md): one page for the practice manager.
- [../hosting.md](../hosting.md): running many practices on one server, and the host's duties.

## What the software does for you

These are the controls the kit refers to. They exist in the code today.

- **The ladder.** Each job (referral intake, insurance checks, cost estimates, patient texts and calls) moves
  through four stages: watch, shadow, draft, do. At watch the scripts refuse to act. At shadow every action is
  recorded as a prediction and nothing happens. At draft every action waits for a person to approve it. Only at
  do does it act alone.
- **Only the physician moves a job.** The Jobs screen allows it for the physician role only. `pos jobs <job>
  <stage>` works only at a terminal. Every move is written to `records/server/ladder.jsonl` with who made it.
- **The server keeps the trust record.** Job stages, approvals, grades and staff logins live in
  `records/server/`. Only the server writes there. The agent's read and edit tools refuse that folder. With
  `agent_user` set in `config.json`, the agent's shell commands run as a separate OS user that cannot write it.
  An approved draft runs only if the approval is on record there.
- **Bars to move up.** 80% right over 20 graded predictions to leave shadow. 95% right over 30 approvals to leave
  draft. To reach do, the job's acceptance tests must be approved by the physician and passing.
- **Spot checks at do.** About 1 in 10 actions a job does alone (`spot_rate`, default 10%) also goes to staff on
  the Today screen to grade after the fact.
- **Automatic step down.** A job at do drops back to draft by itself if its approved tests stop passing, or if
  its spot checks fall under 90% right over at least 10 graded.
- **The audit log.** Every script that reads or writes a chart appends who, what, which patient and when to
  `records/audit.jsonl`. `pos audit [n]` shows the last entries.
- **PHI has two homes.** Patient data lives only in `records/` and `inbox/`. Both are mode 700, outside git, and
  the agent refuses to commit any file under them.
- **No real data without a BAA.** The agent will not start on real data unless `config.json` has `"baa": true`.
  Demo mode runs on synthetic patients only.
- **Minimum necessary.** Texts to patients never name a diagnosis or a test result. Skills, memory, commit
  messages and calendar files never hold patient data.
- **One login per person.** `pos staff add` makes a private link. Only a hash of the token is stored.
  `pos staff remove <id>` revokes it.

## What you still have to do

- Sign BAAs with every vendor in the data path ([subprocessors.md](subprocessors.md)).
- Do and write down a risk assessment ([risk-assessment.md](risk-assessment.md)), and repeat it each year and
  after any big change.
- Turn on full-disk encryption on every computer that holds `records/` or `inbox/`, and on watched front-desk
  computers.
- Put `pos serve` behind TLS.
- Make backups, and restore one at least once.
- Name a privacy officer and a security officer. In a small practice this can be one person.
- Train staff, and keep signed watcher acknowledgments ([watcher-notice.md](watcher-notice.md)).
- Write the practice's own HIPAA policies. This kit does not replace them.
