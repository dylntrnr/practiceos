# Retention schedule and incident runbook

> **Template, not legal advice. Have a healthcare attorney review before use.**

All paths are inside the practiceOS home: `~/.practiceos` when self-hosted, or `$POS_TENANTS/<slug>` on a host.
Commands are run in a terminal on the server, as the user that runs practiceOS. Hosted practices: the host runs
them.

## Part 1. Retention schedule

How long to keep each kind of record. The periods below are suggestions. Set your own with your attorney.

Rules that drive them:

- HIPAA requires you to keep **documentation** of policies, procedures, risk assessments and required actions
  for **6 years** from creation or last effective date (45 C.F.R. 164.316(b)(2)). Many practices keep audit logs
  for the same 6 years.
- **Medical record** retention is set by state law, and is often longer for minors. The EMR is your medical
  record. practiceOS copies in `records/` are working copies, not the legal chart.
- Keep less where you can. Data you no longer hold cannot be breached.

| What | Where | Holds | Keep for | How to dispose |
|---|---|---|---|---|
| Audit log | `records/audit.jsonl` | Who touched which chart, when, and what they did | `[[BLANK: suggested 6 years]]` | Archive yearly to encrypted storage; securely delete after the period |
| Ladder log | `records/server/ladder.jsonl` | Every job stage change and who made it | `[[BLANK: suggested 6 years]]` | Same as audit |
| Shadow predictions, spot checks, draft queue, decisions, grades, corrections | `records/shadow.jsonl`, `records/queue.jsonl`, `records/corrections.jsonl`, `records/server/decisions.jsonl`, `records/server/grades.jsonl` | What the agent proposed, who approved or graded it, and notes | `[[BLANK: suggested 6 years]]`. They are the evidence that a job earned its stage. | Same as audit |
| Outbox | `records/outbox.jsonl` | Every text and call sent to a patient | `[[BLANK: suggested 6 years]]`. It is part of your accounting of disclosures. | Same as audit |
| Sessions | `records/sessions/*.jsonl` | Every conversation with the agent, including what it read and the tool output | `[[BLANK: suggested 1 year]]` | Securely delete files older than the period |
| Watcher data | `records/observed/watch-YYYY-MM-DD.jsonl` | Staff steps on watched sites, with patient data typed into forms | `[[BLANK: suggested 90 days]]`. The agent turns it into skills and specs, which hold no PHI. It needs only recent data. | Securely delete files older than the period |
| HAR recordings | `inbox/observed/`, and imported copies in `records/observed/` | Recorded web traffic from the old system | `[[BLANK: suggested 90 days]]` | Same as watcher data |
| Eligibility results | `records/eligibility/<chart>-<date>.json` | Coverage, copay, deductible for a visit | `[[BLANK: suggested 1 year]]` | Securely delete |
| Estimates | `records/estimates/<chart>-<date>.json` | The estimate given to the patient | `[[BLANK: suggested 6 years]]`, or as long as you keep billing records | Securely delete |
| Referral faxes | `inbox/fax/`, `inbox/fax/done/`, and `records/documents/` | Whole faxes | `[[BLANK: suggested 90 days after filed in the EMR]]`. The EMR keeps the legal copy. | Securely delete |
| Referrals list, opt-outs | `records/referrals.json`, `records/optout.json` | Referral status; who asked not to be texted | Referrals: `[[BLANK: 1 year]]`. Opt-outs: until the patient opts back in. | Securely delete |
| Calendar and cron logs | `records/calendar.log`, `records/cron.log` | Background job output; may name charts | `[[BLANK: suggested 90 days]]` | Truncate or delete |
| Staff logins | `records/server/staff.json` | Token hashes and roles | While the person works there | `pos staff remove <id>` on their last day |
| Backups | Wherever backups go | Copies of all of the above | `[[BLANK: suggested 14 to 35 days of daily backups]]`. practiceOS's own backup tool encrypts each backup and keeps the newest 14 by default. | Let them expire; confirm old ones are really deleted, including copies a cloud provider keeps |
| Skills, specs, evals, memory, git history | Rest of the home | No PHI by design | For the life of the practice | Not needed |
| Signed BAAs, risk assessments, watcher acknowledgments, incident reports | `[[BLANK: where you keep them]]` | Compliance documentation | 6 years after they stop being in effect | Shred or securely delete |

> Drafting note: practiceOS does not delete old records on its own today. Someone has to. A monthly cron line
> such as `find ~/.practiceos/records/observed -name 'watch-*.jsonl' -mtime +90 -delete` works for files that
> are one per day. The `.jsonl` logs that grow forever (audit, outbox, queue) need a yearly archive step. Test it
> on a copy first.

**Who does it:** `[[BLANK: name or role]]`, on `[[BLANK: e.g. the first business day of each month]]`.
They write the date in `[[BLANK: where]]`.

## Part 2. Incident-response runbook

### For any incident

1. **Contain.** Stop more harm. Usually: move the job back, revoke a login, rotate a key.
2. **Record.** Start an incident note: time found, who found it, what happened. Use chart ids, not names.
3. **Tell.** The privacy officer `[[BLANK: name, phone]]` the same day. Hosted: the host's contact
   `[[BLANK: name, phone]]`, who must notify you within the time set in the BAA.
4. **Investigate.** Use `pos audit`, the outbox, the ladder log and git to find what happened and to whom.
5. **Decide if it is a breach.** An impermissible use or disclosure of PHI is presumed a breach unless a
   documented four-factor risk assessment shows a low probability that the PHI was compromised (45 C.F.R.
   164.402). Write the assessment down either way.
6. **Notify if required.** Individuals: without unreasonable delay and within 60 days of discovery. HHS: within
   60 days if 500 or more people; otherwise in the yearly log, within 60 days of year end. Media: if more than
   500 residents of one state. State law may be shorter. Ask your attorney.
7. **Fix the cause.** Reject or grade the item with a note so it becomes a lesson and an eval case. Update the
   risk assessment.
8. **Keep the file** for 6 years.

Useful commands for step 4:

```
pos audit 200                                   # the last 200 audit entries
grep '"patient": "P1042"' ~/.practiceos/records/audit.jsonl     # every touch of one chart
grep P1042 ~/.practiceos/records/outbox.jsonl                    # every text or call to that chart
cat ~/.practiceos/records/server/ladder.jsonl                    # every stage change, and who made it
grep '"state": "approved"' ~/.practiceos/records/server/decisions.jsonl   # every approved draft, and by whom
pos jobs                                        # each job's stage now
pos corrections                                 # every correction staff have made
git -C ~/.practiceos log --stat --since="3 days ago"             # what the agent changed in skills and specs
```

### Runbook A. The agent sent a wrong text or made a wrong call

Examples: wrong patient, wrong appointment time, wrong amount, a text with clinical detail, a text during quiet
hours or after STOP.

1. **Move the job back to draft now** so nothing else goes out without approval. The physician does this on the
   Jobs screen, or at a terminal:

   ```
   pos jobs patient-outreach draft
   ```

   If the wrong amount came from an estimate, also move `billing-mind` back. If the job was only at draft, the
   person who approved it should say so; consider moving it to `shadow`.
2. **Find the message and everything near it.**

   ```
   grep P1042 ~/.practiceos/records/outbox.jsonl
   pos audit 100
   ```

   Check whether other patients got the same kind of message today.
3. **Contact the patient** by phone. Correct the information. If it went to the wrong person, ask them to delete
   it. Write down what they said.
4. **Decide if it is a breach** (step 5 above). A text with a name or appointment sent to the wrong number is
   usually a disclosure of PHI to the wrong person.
5. **Teach it.** On the Today screen, reject the next similar draft with a note, or add a correction, so the
   `learn-from-corrections` event writes a lesson and an eval case.
6. **Move the job up again** only after the bar is met again from scratch and the physician agrees.

### Runbook B. An API key or login leaked

Which key? Each one is rotated at its source, then stored again.

| What leaked | Revoke at | Store the new one |
|---|---|---|
| A staff login link or watcher token | practiceOS | `pos staff remove <id>`, then `pos staff add <id> "<Name>" --role staff` and give them the new link. For a watcher, put the new token in the extension's Settings or the Chrome policy. |
| AI model key | The model provider's console | `pos secret connectors/model ANTHROPIC_API_KEY` |
| Twilio | Twilio console | `pos secret skills/patient-outreach TWILIO_TOKEN` |
| Clearinghouse | Clearinghouse console | `pos secret skills/eligibility STEDI_API_KEY` |
| EMR | EMR vendor | `pos secret skills/emr FHIR_TOKEN` |
| `POS_SERVE_KEY` or `POS_HOST_KEY` | Change the environment variable | Restart `pos serve` or `pos host serve` |

1. **Revoke first, then investigate.** Revoking a staff token with `pos staff remove <id>` takes effect on the
   next request.
2. **Check the vendor's logs** for use you did not make: model calls, texts sent, eligibility checks, EMR
   reads. Ask the vendor if you cannot see them.
3. **Check practiceOS** for use by a stolen login: `pos audit 500`, and look for actions by that person's id
   at odd times. Check `records/server/ladder.jsonl` for stage changes, and `records/server/decisions.jsonl` for approvals and grades made with that login.
4. **Find how it leaked.** If it may be in git: `git -C ~/.practiceos log -p -S '<first 8 characters of the
   key>'`. `.env` files are git-ignored, so a key in git means someone pasted it into a tracked file.
5. **Decide if it is a breach.** A leaked EMR, clearinghouse or model key that was used by someone else may
   have exposed PHI.

### Runbook C. PHI landed in git

The home is a git repo (`pos git` makes it one). `records/` and `inbox/` are git-ignored, and the agent refuses
to commit any file under them. PHI can still get in if a person runs git by hand after `.gitignore` was changed,
or if a patient's name was written into a skill, a spec, `BODY.md` or a problem file.

1. **Stop any push.** If the home is pushed to a remote, disable the push job or remove the remote until this is
   fixed.
2. **Find it.**

   ```
   git -C ~/.practiceos log --stat -- records/ inbox/           # PHI files that were committed
   git -C ~/.practiceos log -p -S 'Rivera'                      # a patient's name anywhere in history
   git -C ~/.practiceos log -p -S '1958-04-12'                  # a DOB
   git -C ~/.practiceos grep -n 'Rivera' $(git -C ~/.practiceos rev-list --all)
   ```

3. **Restore the guard.** Make sure `.gitignore` still lists `records/` and `inbox/`.
4. **Fix the file** if PHI is in a skill, spec, memory or problem file. Rewrite the line about the case, not the
   patient ("Aetna denies 92134 without a glaucoma dx").
5. **Remove it from history.** If it was never pushed, rewrite the local commits (for example with `git rebase`
   or `git filter-repo`). If it was pushed, rewrite history, force-push, and ask the remote host to purge
   cached copies and forks. Have someone technical do this. Make a backup of the repo first, and keep that
   backup with the same protection as `records/`.
6. **Decide if it is a breach.** PHI that stayed on the same server under the same protection is usually low
   risk. PHI pushed to a remote that others can read is not.
7. **If the agent wrote it,** add a correction with a note so it becomes a lesson and an eval case. The `no_phi`
   eval check is meant to catch this.

### Runbook D. A vendor reports a breach

1. Get the vendor's notice in writing: dates, what data, which accounts.
2. Use the audit log and outbox to list which charts sent data to that vendor in those dates.
3. Follow steps 5 to 8 of "For any incident".
4. Decide whether to keep the vendor. Update [subprocessors.md](subprocessors.md).

### Contacts

| Role | Name | Phone | Email |
|---|---|---|---|
| Privacy officer | | | |
| Security officer | | | |
| Physician | | | |
| practiceOS host / support | | | |
| Healthcare attorney | | | |
| Cyber insurance | | | |
