---
name: patient-outreach
description: Texts and calls to patients: welcome after referral, estimates, coverage problems, reminders, replies, opt-outs.
---

# Patient outreach

`python3 skills/patient-outreach/message.py` sends through Twilio, using `TWILIO_SID`, `TWILIO_TOKEN` and
`TWILIO_FROM` in `skills/patient-outreach/.env`. Use a Twilio account under a signed BAA, with HIPAA-eligible
products only. In demo mode nothing leaves the machine: messages go to `records/outbox.jsonl`.

## Rules, every time
- Minimum necessary. A text never says why the patient was referred, a diagnosis, a test or a result. "Your doctor
  sent us a referral" is the most it says.
- Templates first (`templates.md`). A text I write myself (`message.py sms`) follows the same rules and says who it is from.
- STOP means stop: the script refuses opted-out patients. Never work around it.
- Quiet hours: 8:00 to 20:00 local only. The script refuses outside them.
- One message per purpose. A patient who got the welcome yesterday does not get it again.
- Settings (the practice phone, the scheduling link) are in `settings.json`. Fix them there, not in a template.

## Commands
- `message.py send <id> <template> [k=v ...]`: templates are welcome, estimate (date=, amount=), coverage-problem (date=) and reminder (date=, time=).
- `message.py sms <id> "<text>"` and `message.py call <id> "<text to read aloud>"`.
- `message.py replies`: new texts from patients. "C" confirms. A question gets an answer from what I know, or goes to staff when it is clinical or I am unsure. A photo of a card goes to the front desk.
- `message.py followups --hours 24`: referrals that went quiet.

## What patients ask
(Questions patients send, and the answer that worked, go here.)
