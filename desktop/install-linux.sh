#!/bin/bash
# Install practiceOS on this Linux computer, to run quietly in the background. No admin rights needed.
#
#   curl -fsSL https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-linux.sh | bash
#
# It puts practiceOS's code in ~/practiceos-app (PRACTICEOS_DIR to change it), keeps your practice's data in
# ~/.practiceos (POS_HOME to change it), starts it at every login (systemd --user, or the desktop's autostart),
# adds practiceOS to the applications menu, and opens it.
set -euo pipefail

APP_DIR="${PRACTICEOS_DIR:-$HOME/practiceos-app}"
DATA_DIR="${POS_HOME:-$HOME/.practiceos}"
ARCHIVE="https://github.com/dylntrnr/practiceos/archive/refs/heads/main.tar.gz"

say() { printf '%s\n' "$*"; }
fail() { printf '\n%s\n' "$*" >&2; exit 1; }

# 1. Python 3.10 or newer.
PY=""
for c in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PY="$(command -v "$c")"
    break
  fi
done
if [ -z "$PY" ]; then
  fail "practiceOS needs Python 3.10 or newer, and this computer does not have it yet. Install it, then run this
installer again:

  Ubuntu, Debian, Mint, Pop!_OS:   sudo apt install python3
  Fedora:                          sudo dnf install python3
  openSUSE:                        sudo zypper install python3
  Arch, Manjaro:                   sudo pacman -S python

(Ubuntu 22.04 or newer and Debian 12 or newer come with a new enough Python. On an older system, ask whoever
manages this computer to install Python 3.10 or newer.)"
fi
say "Using Python: $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

# 2. The code: copied from this folder when the installer is run from a copy of practiceOS, else downloaded.
HERE=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
case "$APP_DIR" in ""|"/"|"$HOME"|"$HOME/") fail "PRACTICEOS_DIR must be a folder of its own, not $APP_DIR" ;; esac
if [ -e "$APP_DIR" ] && [ ! -f "$APP_DIR/practiceos/__init__.py" ]; then
  fail "$APP_DIR exists and is not a practiceOS folder. Move it away, or set PRACTICEOS_DIR to another folder."
fi
NEW="$APP_DIR.new.$$"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP" "$NEW"' EXIT
mkdir -p "$NEW"
if [ -n "$HERE" ] && [ -f "$HERE/practiceos/__init__.py" ] && [ "$HERE" != "$APP_DIR" ]; then
  say "Copying practiceOS from $HERE"
  (cd "$HERE" && tar --exclude ./.git -cf - .) | (cd "$NEW" && tar -xf -)
elif [ -n "$HERE" ] && [ "$HERE" = "$APP_DIR" ]; then
  say "practiceOS is already in $APP_DIR"
  rmdir "$NEW"
  NEW=""
else
  say "Downloading practiceOS from github.com/dylntrnr/practiceos"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 3 "$ARCHIVE" -o "$TMP/practiceos.tar.gz" || fail "The download failed. Check the internet connection and try again."
  elif command -v wget >/dev/null 2>&1; then
    wget -q -O "$TMP/practiceos.tar.gz" "$ARCHIVE" || fail "The download failed. Check the internet connection and try again."
  else
    "$PY" -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$ARCHIVE" "$TMP/practiceos.tar.gz" \
      || fail "The download failed. Check the internet connection and try again."
  fi
  mkdir -p "$TMP/x"
  tar -xzf "$TMP/practiceos.tar.gz" -C "$TMP/x"
  top="$(find "$TMP/x" -mindepth 1 -maxdepth 1 -type d | head -1)"
  [ -f "$top/practiceos/__init__.py" ] || fail "The download did not contain practiceOS. Try again later."
  (cd "$top" && tar -cf - .) | (cd "$NEW" && tar -xf -)
fi
if [ -n "$NEW" ]; then
  rm -rf "$APP_DIR"
  mv "$NEW" "$APP_DIR"
fi

# 3. The two names, asked only the first time (read from the keyboard even when this script came through a pipe).
if [ ! -f "$DATA_DIR/config.json" ]; then
  ask() {
    local answer=""
    while [ -z "$answer" ]; do
      printf '%s' "$1" > /dev/tty
      IFS= read -r answer < /dev/tty || fail "No answer given."
    done
    printf '%s' "$answer"
  }
  PRACTICEOS_PRACTICE="${PRACTICEOS_PRACTICE:-$(ask 'Practice name (e.g. Smith Eye Care): ')}"
  PRACTICEOS_OWNER="${PRACTICEOS_OWNER:-$(ask 'Your name (e.g. Dr. Jane Smith): ')}"
  PRACTICEOS_PACK="${PRACTICEOS_PACK:-$(ask 'Medical practice or therapy practice? (medical/therapy): ')}"
  case "$PRACTICEOS_PACK" in [Tt]*) PRACTICEOS_PACK=therapy ;; *) PRACTICEOS_PACK=clinic ;; esac
  export PRACTICEOS_PRACTICE PRACTICEOS_OWNER PRACTICEOS_PACK
fi

# 4. Install: start-at-login for the server and the scheduler, the menu entry, then open it.
cd "$APP_DIR"
export PYTHONPATH="$APP_DIR"
"$PY" -m practiceos.desktop install
"$PY" -m practiceos.desktop open || say "Open practiceOS from your applications menu."
say ""
say "Done. practiceOS is in your applications menu and starts by itself when you log in."
