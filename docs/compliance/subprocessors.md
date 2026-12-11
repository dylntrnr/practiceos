# Subprocessors: every vendor in the data path

> **Template, not legal advice. Have a healthcare attorney review before use.**

Every outside company that creates, receives, stores or sends PHI for practiceOS needs a signed BAA before real
patient data reaches it. This page lists the kinds of vendor practiceOS uses, what each one sees, and where in
practiceOS it plugs in.

Who signs:

- **Self-hosted:** the practice signs a BAA with each vendor directly.
- **Hosted:** the host signs with each vendor and flows the same terms down. The practice signs one BAA with
  the host ([baa-template.md](baa-template.md)) and lists the host's vendors in its Exhibit A.

About the examples: they are vendors in each category, named so you know where to look. Naming a vendor here does
not mean it offers a BAA, offers one for your plan, or covers the product you will use. Many vendors offer a BAA
only on certain plans, only for certain products, or only after you ask. For every vendor: **check their current
terms**, get the BAA in writing, and file it before you set `"baa": true` or turn off demo mode.

## The data path

```
 fax service ──► inbox/fax/ ──► agent ──► AI model provider
                                  │
 front-desk browser (watcher) ──► records/observed/
                                  │
                                  ├──► EMR (FHIR)                 charts, referral notes, attached faxes
                                  ├──► clearinghouse / payer site  eligibility (270/271)
                                  └──► SMS / voice provider        texts and calls to patients
 all of the above at rest on: the server, its disk, its backups
```

## Vendors

| Category | Examples (check their current terms) | What PHI it sees | Where it plugs in | BAA needed |
|---|---|---|---|---|
| **AI model provider** | Anthropic API, AWS Bedrock, Google Vertex AI, an OpenAI-compatible server you run | Everything the agent reads during a task: fax pages, chart data, eligibility results, estimates, patient replies, staff questions in Ask, and watcher data when it studies a job | `config.json` `provider` and `model`; key stored with `pos secret` | Yes. practiceOS refuses real data until `"baa": true`. Also confirm the provider's data retention and that inputs are not used for training. |
| **Fax service** | Any internet fax service that can drop received faxes in a folder or a webhook | Whole referral faxes: names, DOB, insurance, reason for referral, clinical notes | Received faxes land in `inbox/fax/` | Yes |
| **SMS and voice** | Twilio (the built-in skill), other programmable SMS/voice providers | Patient phone numbers, message text, call audio or transcripts if used, patient replies including STOP | `skills/patient-outreach/`; keys `TWILIO_SID`, `TWILIO_TOKEN`, `TWILIO_FROM` | Yes. Texts carry no clinical detail, but a phone number tied to a practice is still PHI. |
| **Eligibility clearinghouse** | Stedi (the built-in skill uses its JSON API), other X12 270/271 clearinghouses | Patient name, DOB, member ID, payer, and the benefit details that come back | `skills/eligibility/`; key `STEDI_API_KEY` | Yes |
| **Payer portals** | Each payer's provider portal, reached through a browser MCP connector | The same as the clearinghouse, for payers with no 270/271 | `mcp.json` (browser connector) | Usually covered by the practice's existing provider agreement with the payer. Check. The browser connector itself is a vendor if it runs anywhere but your own server. |
| **EMR / practice management** | Any EMR with a FHIR R4 API, or the vendor's own MCP server | Full charts: demographics, coverage, appointments, documents | `skills/emr/`; `FHIR_BASE`, `FHIR_TOKEN`; or an entry in `mcp.json` | The practice almost always has one already. Confirm it covers API access by a third party (the host) and any MCP server the vendor runs. |
| **Hosting** | Cloud providers (AWS, Google Cloud, Azure and others), a colocation provider, or a managed server company | All PHI at rest: `records/`, `inbox/`, sessions, the audit log | Where `pos serve` or `pos host` runs | Yes, unless the practice runs the server on its own premises |
| **Backups** | The cloud provider's snapshots, a backup service | Copies of all PHI at rest | Whatever backs up the server | Yes, unless backups stay on hardware the practice or host owns and controls |
| **TLS / reverse proxy / CDN** | Caddy or nginx on your own server (no vendor); a hosted proxy or CDN | All web app traffic, including PHI, if it terminates TLS | In front of `pos serve` | Yes if a third party terminates TLS. None if you run the proxy yourself. |
| **Email / alerting** (if used) | Any email or paging service the host uses for alerts | Whatever the alert says. Keep PHI out of alerts. | Outside practiceOS | Yes if alerts could carry PHI. Better: send chart ids and no names. |
| **Browser** | Google Chrome on front-desk computers | Watcher steps sit in the extension's local storage until sent. The extension sends them only to your server. | `extension/` | No vendor BAA is usually needed, because Chrome does not send extension storage to Google. Check your Chrome sync and enterprise settings. |

## What never leaves your server

- `records/` and `inbox/` themselves. Vendors see only what a task sends them.
- Skills, specs, evals, memory (`BODY.md`) and git history. By design these hold no PHI.
- Watcher data, except what the agent sends to the model while it studies a job.

## Record of BAAs

Keep this table filled in. Review it each year and whenever a vendor changes.

| Vendor | Category | Plan / product covered | BAA signed | Signed by | Where the copy is kept | Next review |
|---|---|---|---|---|---|---|
| | AI model | | | | | |
| | Fax | | | | | |
| | SMS / voice | | | | | |
| | Clearinghouse | | | | | |
| | EMR | | | | | |
| | Hosting | | | | | |
| | Backups | | | | | |

## Before you add a new vendor or MCP connector

1. Write down what PHI it will see.
2. Check their current terms for a BAA, and get it signed.
3. For an MCP server, read what it does: which tools, where it sends data, what it logs.
4. Add a row above and to Exhibit A of the host BAA.
5. Update the risk assessment ([risk-assessment.md](risk-assessment.md)).
