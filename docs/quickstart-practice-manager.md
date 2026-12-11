# practiceOS: quickstart for the practice manager

practiceOS is an AI assistant for the front office. It learns your jobs by watching how your staff do them.
Then it takes them over one at a time, only as fast as it proves itself. The physician decides each step.

Setting it up is a technical job. See [install.md](install.md). This page is for you.

## What it will do

- Turn referral faxes into charts, with the fax attached and a referral note. Urgent ones go to the physician
  at once.
- Check tomorrow's patients' insurance.
- Estimate what each patient will owe, from your own fee schedule.
- Text and call patients: welcomes, reminders, estimates. It honors STOP and quiet hours.
- Answer staff questions about the office's work, in the Ask screen.

## What it won't do

- Act on any job before the physician moves that job up. Every job starts by only watching.
- Decide anything clinical. That goes to the physician.
- Put a diagnosis or a test result in a text.
- Record video, screenshots, keystrokes or passwords.
- Keep patient data anywhere but two locked folders on the server.
- Make you HIPAA compliant by itself. You still need BAAs, a risk assessment and staff training. The
  [compliance kit](compliance/README.md) has templates.

## How a job earns trust

| Stage | On screen | What it does | What staff do |
|---|---|---|---|
| watch | Learning | Nothing. It learns. | Work as usual. |
| shadow | Practicing | Guesses what it would do. Nothing happens. | Still do the work. Grade each guess right or wrong. |
| draft | Needs approval | Prepares each action and waits. | Approve or reject each one. |
| do | Doing it | Acts alone. About 1 in 10 actions comes back for staff to check. | Grade those checks. |

A job moves up only when the numbers are good and the physician agrees. If it slips, it drops back by itself.

## Your first week, day by day

**Monday.** Get your login link from whoever set it up. Open it. Look at each screen. Every job should say
"Learning". Hand out the [watcher notice](compliance/watcher-notice.md) and collect signatures.

**Tuesday.** Check the watcher is on at each front-desk computer: a red **REC** on the extension icon, and a
small pill in the corner of the EMR page. Show staff how to pause it (click the pill). Make sure it is watching
only the sites on your list.

**Wednesday.** Start the daily 5-minute check-in (see [pilot.md](pilot.md)). Open Jobs and look at "observed"
counts going up. Ask a question in Ask, like "What have you learned about how we check insurance?"

**Thursday.** Time 10 insurance checks done the usual way. Write down the minutes. This is your baseline for
measuring time saved later.

**Friday.** With the physician, open Tests and look at any draft tests it has written. Write down four numbers
for the week: minutes saved (zero this week), accuracy (none yet), approvals (none yet), incidents. Remind staff
who to call if anything looks wrong.

## The screens

| Screen | What it is for | Who uses it |
|---|---|---|
| **Today** | Your daily to-do list with practiceOS. "Needs your OK": actions waiting for approval. "Was I right?": guesses and spot checks to grade. "What I did": what it did and what it reported. | Everyone, every day |
| **Jobs** | Each job's stage, its accuracy, how much it has observed, and what it still needs to move up. The physician moves jobs here. | You weekly; the physician to move a job |
| **Ask** | Chat with it about the office's work: "Which referrals are still waiting?" Answers can take a minute or two. | Anyone |
| **Tests** | The acceptance tests that describe how your office does each job. The physician reads, corrects and approves them. A job cannot act alone until its tests are approved and passing. | The physician |
| **Setup** | A checklist to connect practiceOS: your team, the AI model, the fee schedule, the EMR, fax, texting, insurance checks, the watcher, background work. | The physician and the technical person; only the physician sees it |

## Good habits

- Clear "Needs your OK" and "Was I right?" every day. They pile up fast.
- When you mark something wrong or reject it, add a short note saying why. That note is how it learns.
- If a staff member leaves, ask for their login to be removed on their last day.
- Keep patient names out of Ask when a chart number will do.

## Who to call

| For | Who | Phone |
|---|---|---|
| Something practiceOS did looks wrong (a text, a chart) | The physician, then the technical contact | `[[BLANK]]` |
| A possible privacy problem | Your privacy officer | `[[BLANK]]` |
| It is down, a login does not work, the watcher shows a problem | Your practiceOS host or IT | `[[BLANK]]` |
| A question about the pilot | The pilot lead | `[[BLANK]]` |

If something is wrong and you cannot reach anyone, the physician can stop a job at once: open Jobs and move it
back to "Needs approval" or "Learning".
