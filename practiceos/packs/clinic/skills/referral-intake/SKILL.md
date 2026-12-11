---
name: referral-intake
description: New-patient referral faxes: from inbox/fax/ to a chart in the EMR, then a welcome text, then a call.
---

# Referral intake

The fax service drops each incoming fax into `inbox/fax/` (PDF, TIFF, image or text). Most fax services can
deliver to a folder: SFTP, an email-to-folder rule, or their API polled by a script. The calendar event
`referral-sweep` runs `intake.py new` every 15 minutes and wakes me only when a fax is waiting.

## Scripts
- `python3 skills/referral-intake/intake.py new`: paths of waiting faxes, or nothing.
- `intake.py text <fax>`: the text layer, if any. For a scan, I read the file itself with the read tool and see the page.
- `intake.py file <fax> '<json>'`: finds the chart by last name, first name and DOB, or makes one. Then it attaches the fax, writes the referral note, moves the fax to done/ and queues outreach. It prints the chart id.
- `intake.py open` and `intake.py mark <id> <status>`: the referral's status: new, contacted, called, scheduled, declined, unreachable.

## Procedure, per fax
1. Read it. Decide: is it a referral? A records request, a lab result or an ad is not. Leave those in the inbox and say what they are, in one line for staff.
2. Extract into the json of `file`: patient first, last, dob (YYYY-MM-DD), sex, phone, email, address and coverage (payer, member_id, group). Then the referral: from, practice, phone, fax, reason and urgency.
   - Urgent: the referrer says urgent, STAT or "within 1 week", or it is a sudden vision loss, flashes/floaters, a retinal detachment or a new neuro deficit. In other specialties, whatever their referral guide says is urgent. Urgent goes to the physician at once, in my answer, by chart id.
   - Payer id: the clearinghouse id, not the name. Look it up under `## Payer ids` in skills/eligibility/SKILL.md. If it is not there, leave it empty and say so.
3. `file` it. If a required field is missing or unreadable, do not guess: write a problem and leave the fax.
4. Send the welcome text: `python3 skills/patient-outreach/message.py send <id> welcome`.
5. If coverage is on the fax, run eligibility now (`eligibility.py check <id> --date today`), so a coverage problem surfaces before the call.

## Follow-up
`outreach-followup` runs every 2 hours. A referral texted 24 hours ago with no reply gets one call (`message.py call`). After a call with no booking in 3 days: mark it unreachable and tell staff, so a person can call and send a letter back to the referrer.

## Fax formats seen
(I add a line per referring practice whose fax has a quirk: where the DOB hides, cover sheets with no patient.)
