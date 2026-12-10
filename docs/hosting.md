# Hosting practiceOS for many practices

`pos host` runs many practices on one server. Each practice is its own home directory, its own process and its own
port. The host routes `https://<your domain>/p/<slug>/` to it and runs each practice's calendar every minute.

```
export POS_TENANTS=/srv/practiceos/tenants      # on an encrypted volume
export POS_PUBLIC_URL=https://app.example.com
pos host create smith-eye "Smith Eye Care" "Dr. Smith"   # prints the physician's private login link
pos host serve 8700                                      # behind Caddy or nginx with TLS
```

## What makes a hosted practice "just work"

| Step | Self-hosted | Hosted |
|---|---|---|
| AI model BAA | The practice signs one | You hold it; your BAA with the practice covers it |
| Fax, texting, clearinghouse | The practice signs up for each | Your accounts, one sub-account per practice |
| Server, encryption, backups | The practice | You |
| Background work (cron) | `pos calendar run` in cron | The host runs it |
| Updates | `pipx upgrade` | You deploy |

## Your obligations as a business associate

When you host, you are a business associate of each practice. Talk to a healthcare attorney before the first
practice. At a minimum you need:

- a signed BAA with each practice, and with every vendor in the path (model provider, fax, texting, clearinghouse, hosting);
- a HIPAA risk assessment, written policies, staff training, and breach-notification procedures;
- encryption at rest (a volume per practice is simplest) and TLS everywhere;
- backups you have restored at least once;
- access logs. Each practice already keeps an audit log in `records/audit.jsonl`;
- later, SOC 2, when larger groups ask for it.

## Isolation, today and next

Today each practice runs as its own process with its own home and its own logins. Practices share one OS user.

Next steps, in order:
1. Run each practice's process as its own OS user, with its home readable only by that user.
2. Run the agent's shell commands as a second, less-privileged user. Then the agent cannot read the web app's
   login store, so it cannot approve its own specs or move its own jobs even if it tried.
3. Give each practice a container or VM.

## Not built yet

- Billing and signup (Stripe).
- A control panel for you to see every practice's health, ladder and costs.
- The opt-in network of billing lessons shared across practices ("Aetna denies 92134 without a glaucoma diagnosis"),
  with a PHI check before anything is shared.
