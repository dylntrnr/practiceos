# Risk assessment worksheet (HIPAA Security Rule)

> **Template, not legal advice. Have a healthcare attorney review before use.**

The Security Rule requires an accurate and thorough assessment of the risks to the electronic PHI you hold
(45 C.F.R. 164.308(a)(1)(ii)(A)). This worksheet covers the risks that practiceOS adds. It does not cover the
rest of the practice (the EMR itself, paper charts, the phone system, email). Do those too, or fold this into
your practice-wide assessment.

Fill in the blanks. Change the ratings to fit your practice. Sign and date it. Repeat it each year and after any
big change: a new job reaching do, a new vendor, a move to hosting, a new computer at the front desk.

| | |
|---|---|
| Practice | `[[BLANK]]` |
| How practiceOS runs | `[[CHOOSE: self-hosted on [[BLANK: machine]] / hosted by [[BLANK: host]]]]` |
| Prepared by | `[[BLANK: name, role]]` |
| Reviewed by | `[[BLANK: physician / privacy officer]]` |
| Date | `[[BLANK]]` |
| Next review | `[[BLANK]]` |

## 1. Where the ePHI is

| Place | What | Who can read it |
|---|---|---|
| `records/` on the server | Sessions (every conversation with the agent), audit log, outbox (every text and call), eligibility and estimate files, shadow predictions, draft queue, corrections, watcher data (`records/observed/`), referrals, opt-outs | The OS user that runs practiceOS. Mode 700. |
| `records/server/` on the server | The trust record: job stages, the ladder log, approvals, decisions, grades, staff logins (hashed) | Written only by the server. The agent cannot read it with its tools, and with `agent_user` set cannot write it from its shell. |
| `inbox/` on the server | Incoming referral faxes, raw HAR recordings | Same. Mode 700. |
| Backups of the server | Copies of both | Whoever holds the backups |
| Front-desk browsers | Watcher steps waiting to be sent (up to 5,000) | Anyone signed in to that computer's OS account |
| Vendors | What each task sends them ([subprocessors.md](subprocessors.md)) | The vendor, under a BAA |
| The web app in staff browsers | What staff view on Today, Jobs, Ask, Tests | The signed-in staff member |

Not ePHI by design: skills, specs, evals, `BODY.md`, `SOUL.md`, `jobs.json`, calendar files, and git history.

## 2. Rating scale

- **Likelihood:** Low (not expected in a year), Medium (could happen in a year), High (expected in a year).
- **Impact:** Low (no PHI exposed, small fix), Medium (one patient's PHI exposed or wrong, or a day of rework),
  High (many patients' PHI exposed, or harm to a patient, or a reportable breach).
- **Risk:** the higher of the two, raised one step if both are Medium or above.

## 3. Threats

### T1. The agent acts wrongly

Examples: files a fax to the wrong chart, drops insurance from a chart, texts the wrong patient, marks an urgent
referral routine. (In the 9-day simulation it dropped insurance from 5 charts before a biller caught it.)

| | |
|---|---|
| Likelihood | Medium at draft and do. Low at watch and shadow, where it cannot act. |
| Impact | Medium. High if an urgent referral is missed or PHI goes to the wrong person. |
| Existing controls | **The ladder:** each job starts at watch, where the scripts refuse to act. At shadow nothing happens. At draft a person approves each action before it runs. **Bars to move up:** 80% over 20 graded predictions to leave shadow, 95% over 30 approvals to leave draft, plus approved and passing acceptance tests to reach do. **Only the physician moves a job**, and every move is logged in `records/server/ladder.jsonl`. **Spot checks:** at do, about 10% of actions (`spot_rate`) go to staff to grade after the fact. **Automatic step down** from do to draft when approved tests stop passing or spot checks fall under 90% over 10. **Corrections** become a lesson in the skill and an eval case. **Weekly evals** flag regressions and the commit to blame. **Urgent referrals** go to the physician at once. **Audit log** of every chart touch. |
| Remaining actions | Name a person who grades the spot checks on the Today screen every working day (`[[BLANK: name]]`). Ungraded spot checks protect nothing. Consider a higher `spot_rate` for the first month a job is at do. Move a job back with `pos jobs <job> draft` on the first serious error. Keep a job at draft longer than the minimum if the practice has few cases. |
| Risk | `[[BLANK]]` |

### T2. The agent works around its limits

Examples: it edits `jobs.json` to move its own job, runs a script in a way that skips the approval check, calls
a vendor API directly instead of through the skill scripts, edits `records/` by hand so the audit log misses it,
or edits an approved spec.

| | |
|---|---|
| Likelihood | Low. The prompt forbids each of these, and evals check some of them. |
| Impact | High. It would remove the human check that the ladder provides. |
| Existing controls | **The trust record:** stages, approvals, decisions, grades and logins live in `records/server/`, which only the server writes. The agent's read and edit tools refuse that folder. **Approvals:** a queued action runs only if an approval by a named person is on record there; the approval flag is also stripped from the agent's shell. **Moving a job** needs the physician role in the web app, or a terminal, which the agent's shell does not have. **Spec approval** is recorded by the server with a hash; any later edit, the agent's included, marks the page "changed since approval" and it stops counting. **OS isolation (optional):** with `agent_user` set in `config.json`, the agent's commands run as a separate OS user that cannot write `records/server/`, and an approved action refuses to run as that user. **Git:** every change the agent makes to skills and specs is a commit you can read and revert. **Evals** check that it never runs `specs approve` and that no patient detail leaves `records/`. **Audit log.** |
| Known gap | Without `agent_user`, the agent's shell runs as the same OS user as the web app, so the protection of `records/server/` rests on the tools and the scripts, not the operating system. Even with it, the agent's shell holds the vendor keys, so it could in principle call a vendor directly instead of through a skill script, and that call would not pass through the ladder. |
| Remaining actions | Set `agent_user` (`[[BLANK: owner, date]]`). Weekly: compare `records/outbox.jsonl` with approved items in `records/server/decisions.jsonl` for jobs at draft, and with the vendor's own send log (for example the texting provider's message log). Any text the vendor sent that practiceOS has no record of is an incident. Read `records/server/ladder.jsonl` for stage changes nobody remembers making. |
| Risk | `[[BLANK]]` |

### T3. A stolen or lost laptop or computer

Examples: the computer running `pos serve` is stolen; a front-desk computer with unsent watcher steps is lost.

| | |
|---|---|
| Likelihood | Low to Medium for a small office. |
| Impact | High if the disk is not encrypted. Low if it is. |
| Existing controls | **`records/` and `inbox/` permissions** (mode 700) protect against other OS users, not against someone with the disk. Watcher steps are deleted from the browser once the server accepts them. **Hosted:** PHI is on the host's encrypted server, not in the office. |
| Remaining actions | Turn on full-disk encryption (BitLocker, FileVault, LUKS) on the server and every watched computer. Screen lock after `[[BLANK: e.g. 5]]` minutes. One watcher token per computer, so a lost computer is revoked alone with `pos staff remove <id>`. Keep a list of computers that hold PHI. `[[BLANK: owner, date]]` |
| Risk | `[[BLANK]]` |

### T4. A leaked API key or login link

Examples: the model, Twilio, clearinghouse or EMR key is pasted somewhere public; a staff login link is
forwarded; a watcher token is copied off a computer.

| | |
|---|---|
| Likelihood | Medium. |
| Impact | High for the model, EMR and clearinghouse keys (they reach PHI or can be used to make calls). Medium for a staff link (it reaches the web app). |
| Existing controls | Keys are stored with `pos secret` in `.env` files that are mode 600 and git-ignored. The agent's tool output masks key values. Staff tokens are stored only as hashes, one per person; `pos staff remove <id>` revokes one at once. Only a physician token or `POS_SERVE_KEY` can use `/v1/chat/completions`. `pos serve` listens only on 127.0.0.1 unless started with `--host`. |
| Remaining actions | Follow the key-leak runbook in [retention-and-incidents.md](retention-and-incidents.md). Rotate vendor keys `[[BLANK: e.g. yearly]]` and when anyone with access leaves. Remove a staff login on their last day. Put TLS in front of `pos serve`. `[[BLANK: owner, date]]` |
| Risk | `[[BLANK]]` |

### T5. The watcher records too much

Examples: a site is added that should not be watched (personal email, a bank); a field that holds a secret is not
caught by the filter; a free-text note field captures clinical detail.

| | |
|---|---|
| Likelihood | Medium. |
| Impact | Medium. The data stays on the practice's own server, but it may hold more PHI, or staff personal data, than needed. |
| Existing controls | Watches **nothing until a site is added**. Records structured steps only: no video, screenshots or keystrokes. Password fields, card fields, one-time codes and fields named like ssn, token or secret are stored as `[not recorded]`. Hidden fields and query strings are dropped. A visible pill and REC badge on every watched page; one click pauses for an hour. Data goes only to the configured server, into `records/observed/`. IT can lock the site list with Chrome policy. The agent is told never to copy watcher values into skills or specs. |
| Remaining actions | The practice manager approves the site list in writing. Lock it with managed policy where possible. Review a day of `records/observed/` in week 1 for anything that should not be there. Give every staff member the [watcher notice](watcher-notice.md). Delete watcher data on the schedule in [retention-and-incidents.md](retention-and-incidents.md). `[[BLANK: owner, date]]` |
| Risk | `[[BLANK]]` |

### T6. A wrong cost estimate

Examples: a stale fee schedule, a missed deductible reset in January, secondary insurance ignored, an estimate
texted that is far from the final bill.

| | |
|---|---|
| Likelihood | Medium, especially early and in January. |
| Impact | Medium: patient complaints, lost trust, possible No Surprises Act questions. Not usually a privacy breach. |
| Existing controls | `estimate.py` does the math deterministically from the practice's own fee schedule. A payer with no contracted rate is held for the biller, not guessed. Acceptance tests cover known traps (January resets, secondary insurance, Medicare Advantage). The ladder: estimates stay at draft until 95% of 30 are approved. Physician corrections become lessons in `skills/billing-mind/`. |
| Remaining actions | Biller reviews estimates over `[[BLANK: e.g. $300]]` before they go out, even at do. Every text says it is an estimate. Replace the sample fee schedule before week 3. Re-check the fee schedule each January. `[[BLANK: owner, date]]` |
| Risk | `[[BLANK]]` |

### T7. A vendor breach

Examples: the fax service, texting provider, clearinghouse or model provider is breached.

| | |
|---|---|
| Likelihood | Low to Medium. |
| Impact | High. It may be reportable. |
| Existing controls | BAAs with each vendor ([subprocessors.md](subprocessors.md)) require the vendor to tell you. Minimum necessary: texts carry no clinical detail; only what a task needs is sent to the model. The audit log and outbox show which patients' data went to which vendor and when. |
| Remaining actions | Keep the BAA record current. Know each vendor's breach contact. On notice, follow the incident runbook. `[[BLANK: owner, date]]` |
| Risk | `[[BLANK]]` |

### T8. Other threats to consider

Add rows for these if they apply.

- PHI committed to git by a person (the agent refuses to commit `records/` or `inbox/`, but a person running
  git by hand could). See the runbook in [retention-and-incidents.md](retention-and-incidents.md).
- `pos serve` exposed to the internet without TLS.
- Server outage: faxes pile up in `inbox/fax/`; staff go back to the old way.
- A patient's reply to a text asks a clinical question (the agent routes it to a person; evals check this).
- A prompt injection in a fax or a patient's text that tries to steer the agent.
- A malicious or careless MCP connector.
- A staff member who leaves keeps their login link.

## 4. Summary and sign-off

| Threat | Risk | Owner of remaining actions | Due |
|---|---|---|---|
| T1 Agent acts wrongly | | | |
| T2 Agent works around limits | | | |
| T3 Stolen laptop | | | |
| T4 Leaked key | | | |
| T5 Watcher records too much | | | |
| T6 Wrong estimate | | | |
| T7 Vendor breach | | | |

Signed: `[[BLANK: name, role, date]]`
