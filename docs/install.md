# Installing practiceOS

There are three ways to run practiceOS on a server, and one on your own computer ([desktop.md](desktop.md)). Pick one.

| | For | You need |
|---|---|---|
| **Hosted** (we run it) | Practices that want it to just work | Nothing technical. We set it up and send the physician a login link |
| **One server with Docker** | A clinic manager or IT person comfortable copying a few commands | A small Linux server, a domain name, 30 minutes |
| **Developer** (pipx) | Someone who will read the code or change it | Python 3.10+, a terminal |
| **On your own computer** | One professional, on the Mac or PC they work on | Paste one line; see [desktop.md](desktop.md) |

Whichever you pick, practiceOS sends patient information to an AI model. It will not touch real patients until
a Business Associate Agreement (BAA) with the model provider is signed. Hosted includes ours.

## 1. Hosted

Ask us for a practice. You get a private login link for the physician; open it and follow the Setup checklist.
We run the server, encryption, backups and updates, and we sign a BAA with you. See [hosting.md](hosting.md)
for what that involves on our side.

## 2. One server with Docker

This is the usual self-hosted path. One script sets up practiceOS, its background work, nightly encrypted
backups and an HTTPS certificate.

### What you need

- **A Linux server that stays on.** 2 GB of memory and 20 GB of disk is plenty. A cloud server (DigitalOcean,
  AWS Lightsail, Linode, Hetzner) or a machine in the office. Use one whose disk is encrypted: most cloud
  providers do this by default; for an office machine, turn on full-disk encryption when installing Linux.
  If it is a cloud server, sign a BAA with the provider as well.
- **A domain name** for practiceOS, such as `pos.smitheyecare.com`. In your domain's DNS settings, add an
  **A record** for it pointing at the server's public IP address. Do this first: the certificate needs it.
- **Ports 80 and 443 open** to the internet (in the cloud provider's firewall, or forwarded by the office
  router). 80 is only used to get the certificate; everything else is HTTPS.
- **Docker.** On Ubuntu or Debian: `curl -fsSL https://get.docker.com | sh` (this also installs Docker Compose).

### Install

Log in to the server (your provider's web console works) and run:

```
git clone https://github.com/dylntrnr/practiceos.git
cd practiceos/deploy
sudo ./install.sh
```

It asks five questions:

```
Practice name (e.g. Smith Eye Care): Smith Eye Care
Physician who approves the work (e.g. Dr. Jane Smith): Dr. Jane Smith
Web address for practiceOS, without https:// (e.g. pos.smitheyecare.com): pos.smitheyecare.com
Email for certificate notices (e.g. it@smitheyecare.com): it@smitheyecare.com
The practice's time zone [America/Chicago]:
```

Then it builds practiceOS, starts it, and prints two things:

1. **The physician's login link.** Shown once. Send it to the physician privately (a text, or in person; not
   plain email). Anyone with the link can log in as the physician. Lost it? Run `sudo ./install.sh` again
   and press Enter at each question: you get a new link and the old one stops working.
2. **The backup passphrase.** Save it in your password manager now. Backups cannot be restored without it.
   It is also in `deploy/.env` on the server, which only root can read.

### First login

Open the link. The **Setup** checklist walks through the rest: your team's logins, the AI model key (and
confirming the BAA), your fee schedule, your EMR connection, the fax folder, texting, insurance checks, and the
watcher extension for the front-desk computers. Every job starts at **watch**: practiceOS only learns until the
physician moves a job up.

For work done in desktop programs rather than web apps, see the [desktop watcher](desktop-watcher.md).

### What is running

`docker compose ps` (run inside `practiceos/deploy`) shows three services:

| Service | What it does |
|---|---|
| `practiceos` | The web app that staff use. Not reachable from the internet directly |
| `scheduler` | Background work every minute: new faxes, tomorrow's insurance checks and estimates, follow-up texts. Also a nightly encrypted backup |
| `caddy` | HTTPS. Gets and renews the certificate by itself |

All the practice's data lives in a Docker volume named `practiceos_home`. Backups go to `practiceos_backups`.

### Checking health: `pos doctor`

```
cd practiceos/deploy
sudo docker compose exec scheduler pos doctor
```

Every line is either `ok` or `FIX` with what to do. For example:

```
ok   Python 3.12 (3.10 or newer)
ok   home at /data/home
ok   BAA signed, or demo mode
FIX  AI model key (ANTHROPIC_API_KEY)
     No ANTHROPIC_API_KEY found. Paste the key on the Setup screen (AI model), or run
     `pos secret connectors/model ANTHROPIC_API_KEY`. Use a key from the account your BAA covers.
ok   records/ is private (mode 700 or 770, now 770)
ok   server answers at https://pos.smitheyecare.com/
ok   scheduler ran in the last 10 minutes (last 32 seconds ago)
ok   disk space (17.2 GB free, need 1 GB)
ok   newest backup is 9 hours old (need under 26 hours)
```

What it checks, and what a `FIX` usually means:

| Check | If it fails |
|---|---|
| BAA signed, or demo mode | Sign the BAA with your AI provider, then confirm it on the Setup screen |
| AI model key | Paste the key on the Setup screen. The key itself is never shown |
| records/ and inbox/ private | Patient data folders must be readable only by practiceOS. The fix gives the exact `chmod` |
| .gitignore | Patient data and keys must never be committed. The fix names the missing lines |
| git installed | Already in the Docker image; only fails on hand-built installs |
| server answers | DNS not pointing at the server yet, ports 80/443 closed, or a stopped container: `docker compose ps` and `docker compose logs caddy` |
| scheduler ran in the last 10 minutes | `docker compose up -d scheduler`, then `docker compose logs scheduler` |
| disk space | Less than 1 GB free. Remove old files or grow the disk |
| backups exist, newest under 26 hours | Look for `backup FAILED` in the scheduler log (below) |
| agent user exists | The image creates it; only fails if `agent_user` in config.json was changed |
| records/server/ is the server's alone | The approvals, job stages and logins must not be writable by the agent's user. The fix gives the one command that resets the permissions |

The scheduler's own log is inside the practice's data:
`sudo docker compose exec scheduler tail -50 /data/home/records/scheduler.log`.

### Backups

The scheduler writes an encrypted backup of everything (settings, skills, and the patient records) every
24 hours and keeps the last 14. They sit on the same server, which does not protect you from losing the server.
Copy them somewhere else every day, for example:

```
sudo docker run --rm -v practiceos_backups:/b -v /mnt/offsite:/out alpine sh -c 'cp -n /b/*.enc /out/'
```

where `/mnt/offsite` is a mounted network drive or a synced folder. The files are encrypted, but treat them as
patient data anyway.

**Make one now:** `sudo docker compose exec scheduler pos backup`

**Restore** (try this once before you need it): restore only goes into an empty folder, so nothing is
overwritten by accident.

```
sudo docker compose exec scheduler ls /data/backups
sudo docker compose exec scheduler sh -c 'python3 -m practiceos.ops restore /data/backups/<file>.enc /tmp/restore-test && ls /tmp/restore-test; rm -rf /tmp/restore-test'
```

To put a backup back for real, stop practiceOS (`docker compose stop practiceos scheduler`), restore into an
empty volume, and point the services at it, or ask us.

### Updating

```
cd practiceos && git pull
cd deploy && sudo docker compose up -d --build
```

Your data stays in the volumes.

## 3. Developer (pipx)

```
pipx install ./practiceos      # or: uv tool install ./practiceos
pos demo                       # a synthetic practice to try; or `pos init` for a real one
pos staff add drsmith "Dr. Smith" --role physician
pos serve                      # http://localhost:8740/
```

Add background work to `crontab -e`:

```
* * * * *  pos calendar run >> ~/.practiceos/records/cron.log 2>&1
```

and backups (`POS_BACKUP_PASSPHRASE` set in the crontab or your shell):

```
0 2 * * *  pos backup
```

`pos doctor` checks the same things as above. You are responsible for TLS in front of `pos serve`, disk
encryption, and getting backups off the machine. See the [README](../README.md#hipaa-what-this-does-and-does-not-do).
