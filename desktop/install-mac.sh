#!/bin/bash
# Install practiceOS on this Mac, to run quietly in the background. No admin rights needed.
#
#   curl -fsSL https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-mac.sh | bash
#
# It puts practiceOS's code in ~/practiceos-app (PRACTICEOS_DIR to change it), keeps your practice's data in
# ~/.practiceos (POS_HOME to change it), starts it at every login, adds practiceOS to ~/Applications, and opens it.
set -euo pipefail

APP_DIR="${PRACTICEOS_DIR:-$HOME/practiceos-app}"
DATA_DIR="${POS_HOME:-$HOME/.practiceos}"
ARCHIVE="https://github.com/dylntrnr/practiceos/archive/refs/heads/main.tar.gz"

say() { printf '%s\n' "$*"; }
fail() { printf '\n%s\n' "$*" >&2; exit 1; }

# 1. Python 3.10 or newer. Apple's /usr/bin/python3 is tried only when the developer tools are installed:
#    without them it opens an "install developer tools" window instead of running.
PY=""
candidates=(
  /Library/Frameworks/Python.framework/Versions/Current/bin/python3
  /opt/homebrew/bin/python3 /usr/local/bin/python3
  python3.14 python3.13 python3.12 python3.11 python3.10
)
if /usr/bin/xcode-select -p >/dev/null 2>&1; then candidates+=(/usr/bin/python3); fi
for c in "${candidates[@]}"; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PY="$(command -v "$c")"
    break
  fi
done
if [ -z "$PY" ]; then
  fail "practiceOS needs Python 3.10 or newer, and this Mac does not have it yet.

  1. Go to https://www.python.org/downloads/macos/
  2. Download the latest \"macOS 64-bit universal2 installer\" and open it. Click Continue until it finishes.
  3. Run this installer again.

(No admin rights? Ask whoever manages this Mac to install Python 3.12 from python.org.)"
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
  /usr/bin/curl -fsSL --retry 3 "$ARCHIVE" -o "$TMP/practiceos.tar.gz" || fail "The download failed. Check the internet connection and try again."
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

# 4. Install: start-at-login for the server and the scheduler, the app in ~/Applications, then open it.
cd "$APP_DIR"
export PYTHONPATH="$APP_DIR"
"$PY" -m practiceos.desktop install
"$PY" -m practiceos.desktop open || say "Open practiceOS from your Applications folder."
say ""
say "Done. practiceOS is in your Applications folder and starts by itself when you log in."
