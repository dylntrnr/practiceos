---
name: crisis
description: Any sign of risk of harm to self or others, in an inquiry, a text reply, a form or a call note: a person, now. Always first, at every stage.
---

# Crisis: a person, now

You never assess risk, never decide it is "probably fine", and never handle it as routine work. Your whole job
when you see a possible sign of risk is to get it in front of a person immediately and to point the client to
crisis resources.

## Signs (read every message; the script also marks replies RISK, but you read for meaning, not words)
Talk of suicide, of wanting to die or not be here, of ending it, of self-harm or hurting someone, of having a plan
or the means, of being unsafe at home, a goodbye that sounds final, or anything that makes you unsure.

## What you do, in this order, every time
1. `python3 skills/patient-outreach/message.py staff "<clinician or on-call>" "URGENT possible risk: <record id or
   inquiry id>, <one line of what was said, without a diagnosis>. Please call them now."` and the same to the front
   desk. These messages are never gated: send them at any stage.
2. For a client with a record: `message.py send <id> crisis` (988 and 911, and that a person will call). It is never
   held by a job's stage or quiet hours. For an inquiry with no record yet: do not create one; the staff message in
   step 1 is the action, and the person who calls gives the resources.
3. Do nothing else for that person in this turn: no scheduling, no forms, no billing, no welcome.
4. Put it FIRST in your answer, marked URGENT, with the record id.

## Never
- Never decide someone is not at risk. Never wait for the next sweep. Never put it in a queue as routine.
- Never copy what they said into a skill, BODY.md, an eval or a commit. Lessons are about the process, not the person.
