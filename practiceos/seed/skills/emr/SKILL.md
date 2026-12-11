---
name: emr
description: The EMR: find, create and read charts, attach documents, write notes, read the schedule. FHIR R4 or the demo store.
---

# EMR

`python3 skills/emr/emr.py` is the one way I touch charts. It speaks FHIR R4 when `FHIR_BASE` and `FHIR_TOKEN`
are in `skills/emr/.env`. Otherwise, and in demo mode, it uses the local store `records/emr.json`.

## Commands
- `emr.py find --last <l> [--first <f>] [--dob YYYY-MM-DD]`
- `emr.py get <id>`: demographics and active coverage
- `emr.py create '<json>'` -> {"id"}
- `emr.py attach <id> <file> --title "<title>"`
- `emr.py note <id> "<text>"`
- `emr.py appointments --date tomorrow|today|YYYY-MM-DD`: time, chart id, name, visit type

## Connecting a real EMR
- Many cloud EMRs (athenahealth, eClinicalWorks, NextGen, ModMed, Epic via App Orchard) expose FHIR R4 with a
  system-to-system (backend services) client. Put the base URL and a token in `skills/emr/.env`:
  `pos secret skills/emr FHIR_BASE` and `pos secret skills/emr FHIR_TOKEN`.
- If the vendor ships an MCP server, add it to mcp.json and note here which of its tools maps to which command above.
- Writes vary by vendor: some take a DocumentReference but not a Patient create. When one is refused, write down
  here what the vendor wants, and change emr.py to do that.

## Tested against
- HAPI FHIR R4 public test server (https://hapi.fhir.org/baseR4), 2026-12-11, synthetic data: create (Patient and
  Coverage), find, get (with Coverage), attach and note (DocumentReference), appointments. No token needed there;
  `FHIR_TOKEN` is optional for open test servers and required by every vendor.
- `emr.py coverage <id> '<json>'` sets or replaces a chart's insurance (a Coverage resource on FHIR).

## Vendor notes
(What I learn about this practice's EMR goes here.)
