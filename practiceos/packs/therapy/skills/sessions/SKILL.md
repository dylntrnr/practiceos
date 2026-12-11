---
name: sessions
description: Session billing for a therapy practice: the code a signed session earns, claims for in-network clients, superbills for out-of-network ones.
---

# Sessions and billing

`python3 skills/sessions/sessions.py` (see its docstring). It never reads session notes, and neither do you:
billing needs only the kind of session, its length, and where it happened.

- `sessions.py signed`: what's ready to bill.
- `sessions.py code --kind individual --minutes 55 --telehealth` gives the code; always use it, never work a code
  out in your head. The time bands are in the docstring and in specs/sessions/SessionCodes.md.
- In-network or out-of-network is on the client's coverage (`emr.py get <id>`: coverage.network). How the practice
  bills each is learned from watching; write it here when you know it.

## How this practice does it
(Filled in from watching and corrections.)
