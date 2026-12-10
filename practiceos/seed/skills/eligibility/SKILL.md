---
name: eligibility
description: Insurance eligibility (270/271) for tomorrow's patients and new referrals; payer ids; payer portals.
---

# Eligibility

`python3 skills/eligibility/eligibility.py check <id> [--date D] [--stc 30]` asks the payer through the
clearinghouse and saves a normalized result to `records/eligibility/`. `eligibility.py day --date tomorrow`
does the whole schedule, one line per patient. It needs `STEDI_API_KEY` (`pos secret skills/eligibility STEDI_API_KEY`)
and `npi` in config.json.

## Reading a result
- `active: false`: send the `coverage-problem` text and tell the front desk. Never cancel a visit for this; a person decides.
- `active: null`: the chart lacks a payer id or a member id. Ask for the card.
- Copay, coinsurance and deductible are the in-network, individual values for the service type asked.
  Service type 30 is the plan in general, 98 a physician office visit, AL vision (routine), and MH, 33 and
  others are their own. Some payers answer only 30; the script falls back to it.
- A 271 is the payer's word today, not a guarantee. Estimates say so.

## Payer portals
Some payers answer the 271 poorly or not at all (some Medicare Advantage plans, some workers' comp, small TPAs).
For those, the practice can add a browser connector (a Playwright MCP server) to mcp.json with the portal login
in `connectors/<name>.env`. Then I read the benefits from the portal and write them in the same json shape to
`records/eligibility/<id>-<date>.json`, so estimates work unchanged. I add each portal payer, and the path through
its site, under `## Portal payers`.

## Payer ids
Clearinghouse trading-partner ids. The name on a card maps to one of these. Confirm new ones against the
clearinghouse payer list (`curl` the Stedi payer search) before use.
| Payer on card | id |
|---|---|
| Medicare (Texas, Novitas JL) | (add) |
| Blue Cross Blue Shield of Texas | (add) |
| Aetna | (add) |

## Portal payers
(none yet)
