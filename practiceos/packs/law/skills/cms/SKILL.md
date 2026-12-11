---
name: cms
description: The firm's case-management system as one command: clients, conflict checks, matters, deadlines, time entries, letters.
---

# Case management

`python3 skills/cms/cms.py` is how I touch the firm's records. In demo mode, and until a real system is connected,
it is a local store (records/cms.json). Looking is always allowed; every change goes through the job that owns it
(`kit.act_for`), so it follows that job's stage, and only commands named in an approved job's `actions` run at all.

## Commands
Reading (any time):
- `cms.py clients --name <part>`: clients matching
- `cms.py conflicts --party "<name>" [--party ...]`: every client, adverse party and related party that matches,
  with the matter. An empty list means no conflict found.
- `cms.py matter <id>` and `cms.py deadlines [--matter <id>] [--due-before YYYY-MM-DD]`
- `cms.py nextbiz YYYY-MM-DD`: that date, or the next business day if it is a weekend or a firm holiday

Changing (each is an action a job must own):
- `cms.py client create '<json>'`: {"name","email","phone","address"} -> {"id"}
- `cms.py matter create '<json>'`: {"client","area","attorney","adverse": [..], "description"} -> {"id"}
- `cms.py deadline add <matter> '<json>'`: {"event","trigger_date","due_date","rule"}
- `cms.py time add '<json>'`: {"matter","date","hours","narrative"}
- `cms.py letter <engagement|decline> <client-or-inquiry-id> '<json>'`: {"to","summary"} queues a letter to send

## Connecting a real system
Clio, MyCase, PracticePanther and others have REST APIs. When one is connected, its credentials go in
skills/cms/.env and cms.py's backend changes; the commands above stay the same, so the jobs keep working.
