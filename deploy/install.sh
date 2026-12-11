#!/usr/bin/env bash
# practiceOS on one server, in one command:
#
#     cd practiceos/deploy && ./install.sh
#
# Asks for the practice name, the physician, the web address (domain), an email for the TLS certificate, and
# the practice's time zone (the server's, by default).
# Writes deploy/.env, builds and starts the containers, creates the physician's login, and prints the link.
# Safe to run again: it keeps the practice and its data, and prints a new physician login link (the old link
# stops working).
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }

# ---------- what this needs ----------
command -v docker >/dev/null 2>&1 || die "Docker is not installed. Install Docker Engine (https://docs.docker.com/engine/install/), then run this again."
docker compose version >/dev/null 2>&1 || die "Docker is installed but 'docker compose' is not. Install the Docker Compose plugin, then run this again."
docker info >/dev/null 2>&1 || die "Docker is not running, or this user may not use it. Try: sudo ./install.sh"

# ---------- questions ----------
get() { # get NAME from an existing .env, for defaults on a re-run
  [ -f .env ] && sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}$/\1/p" .env | tail -n1 || true
}
ask() { # ask "Question" default -> answer (no quotes, backslashes or $, which .env files cannot hold safely)
  local q="$1" def="${2:-}" a
  if [ -n "$def" ]; then read -r -p "$q [$def]: " a || true; else read -r -p "$q: " a || true; fi
  a="${a:-$def}"
  printf '%s' "$a" | tr -d '"$`\\'
}

say "practiceOS setup"
echo "You need: a server that stays on, a domain name (like pos.smitheyecare.com) whose DNS points at this"
echo "server's public IP address, and ports 80 and 443 open. Press Enter to accept a [default]."
echo

PRACTICE="$(ask 'Practice name (e.g. Smith Eye Care)' "$(get PRACTICE)")"
PHYSICIAN="$(ask 'Physician who approves the work (e.g. Dr. Jane Smith)' "$(get PHYSICIAN)")"
DOMAIN="$(ask 'Web address for practiceOS, without https:// (e.g. pos.smitheyecare.com)' "$(get DOMAIN)")"
DOMAIN="${DOMAIN#https://}"; DOMAIN="${DOMAIN#http://}"; DOMAIN="${DOMAIN%%/*}"
EMAIL="$(ask 'Email for certificate notices (e.g. it@smitheyecare.com)' "$(get EMAIL)")"
# The practice's time zone: background work (3 pm estimates, texting quiet hours) runs on its clock.
HOST_TZ="$(get TZ)"
[ -n "$HOST_TZ" ] || HOST_TZ="$(timedatectl show -p Timezone --value 2>/dev/null || true)"
[ -n "$HOST_TZ" ] || HOST_TZ="$(cat /etc/timezone 2>/dev/null || true)"
[ -n "$HOST_TZ" ] || HOST_TZ="$(readlink /etc/localtime 2>/dev/null | sed -n 's#.*zoneinfo/##p')"
TZ_ANSWER="$(ask "The practice's time zone" "${HOST_TZ:-America/New_York}")"

[ -n "$PRACTICE" ] || die "a practice name is needed"
[ -n "$PHYSICIAN" ] || die "a physician name is needed"
printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$' \
  || die "'$DOMAIN' does not look like a domain name (e.g. pos.smitheyecare.com)"
printf '%s' "$TZ_ANSWER" | grep -Eq '^(UTC|[A-Za-z_]+(/[A-Za-z0-9_+-]+)+)$' \
  || die "'$TZ_ANSWER' is not a time zone name like America/Chicago"
printf '%s' "$EMAIL" | grep -Eq '^[^@ ]+@[^@ ]+\.[^@ ]+$' || die "'$EMAIL' does not look like an email address"

# ---------- .env ----------
PASSPHRASE="$(get POS_BACKUP_PASSPHRASE)"
NEW_PASSPHRASE=no
if [ -z "$PASSPHRASE" ]; then
  PASSPHRASE="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  NEW_PASSPHRASE=yes
fi
KEY="$(get ANTHROPIC_API_KEY)"

umask 077
cat > .env <<EOF
# practiceOS settings for docker compose. Written by install.sh; keep this file private (mode 600).
PRACTICE="$PRACTICE"
PHYSICIAN="$PHYSICIAN"
DOMAIN="$DOMAIN"
EMAIL="$EMAIL"
TZ="$TZ_ANSWER"
# Encrypts the nightly backups. Without it, the backups cannot be restored: keep a copy in a password manager.
POS_BACKUP_PASSPHRASE="$PASSPHRASE"
# Optional. Usually left empty: paste the key on the Setup screen instead.
ANTHROPIC_API_KEY="$KEY"
EOF
chmod 600 .env
echo "Wrote $(pwd)/.env"

# ---------- build, set up the practice, start ----------
say "Building practiceOS (a few minutes the first time)"
docker compose build

say "Setting up the practice"
export PRACTICE PHYSICIAN
docker compose run --rm --no-deps -T -e PRACTICE -e PHYSICIAN practiceos python3 -c '
import os
from practiceos import home
cfg = home.load_cfg() or home.init(os.environ["PRACTICE"], os.environ["PHYSICIAN"])
print("practice:", cfg["practice"], "| physician:", cfg["owner"])
' </dev/null
docker compose run --rm --no-deps -T practiceos pos git </dev/null >/dev/null
# The agent's commands run as pos-agent, which cannot touch records/server/ (approvals, stages, logins).
# This one step runs as root inside the container, to set the owners and modes.
docker compose run --rm --no-deps -T --user root --cap-add CHOWN --cap-add FOWNER --cap-add FSETID --cap-add DAC_OVERRIDE \
  practiceos pos isolate pos-agent </dev/null

OUT="$(docker compose run --rm --no-deps -T practiceos pos staff add physician "$PHYSICIAN" --role physician </dev/null)"
LINK="$(printf '%s\n' "$OUT" | grep -Eo 'https://[^ ]+' | tail -n1)"
[ -n "$LINK" ] || die "could not create the physician's login: $OUT"

say "Starting"
docker compose up -d

printf 'Waiting for https://%s to answer (the certificate can take a minute)' "$DOMAIN"
UP=no
for _ in $(seq 1 40); do
  if docker compose exec -T scheduler python3 -c "import urllib.request,sys; urllib.request.urlopen(sys.argv[1], timeout=5)" \
       "https://$DOMAIN/healthz" >/dev/null 2>&1; then UP=yes; break; fi
  printf '.'; sleep 3
done
echo

# ---------- done ----------
say "practiceOS is installed"
if [ "$UP" = yes ]; then
  echo "It answers at https://$DOMAIN/"
else
  echo "It is running, but https://$DOMAIN/ did not answer yet. Check that the domain's DNS points at this"
  echo "server and that ports 80 and 443 are open, then: docker compose logs caddy"
fi
echo
echo "The physician's private login link (shown once; send it privately, e.g. not by plain email):"
echo
echo "    $LINK"
echo
if [ "$NEW_PASSPHRASE" = yes ]; then
  echo "Backup passphrase (save it in your password manager now; it is also in $(pwd)/.env):"
  echo
  echo "    $PASSPHRASE"
  echo
fi
echo "Next: open the link, then follow the Setup checklist (AI model under a BAA, fee schedule, EMR, ...)."
echo "Check health any time:   cd $(pwd) && docker compose exec scheduler pos doctor"
