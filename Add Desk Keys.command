#!/bin/bash
# Double-click: saves the two things only George can give the VAL desk.
#   1. An Anthropic API key (the desk writes tweets with Claude).
#   2. A password for the VAL board login.
# Both go straight into Google Secret Manager (project valbot-desk), where the
# desk's deploy picks them up. Nothing is printed; the log holds status lines only.
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/google-cloud-sdk/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
PROJECT=valbot-desk
LOG="$HOME/val-desk/.add-keys.log"
: > "$LOG"
say() { echo "$(date '+%H:%M:%S') $*" >> "$LOG"; }

ask_hidden() { # $1 prompt -> stdout answer ("" on cancel)
  /usr/bin/osascript -e "text returned of (display dialog \"$1\" default answer \"\" with hidden answer with title \"VAL desk keys\" buttons {\"Cancel\", \"Save\"} default button \"Save\")" 2>/dev/null
}
note() { /usr/bin/osascript -e "display dialog \"$1\" with title \"VAL desk keys\" buttons {\"OK\"} default button \"OK\"" >/dev/null 2>&1; }

save_secret() { # $1 name, value on stdin
  if gcloud secrets describe "$1" --project "$PROJECT" >/dev/null 2>&1; then
    gcloud secrets versions add "$1" --data-file=- --project "$PROJECT" >/dev/null 2>&1
  else
    gcloud secrets create "$1" --replication-policy=automatic --data-file=- --project "$PROJECT" >/dev/null 2>&1
  fi
}

# 1. Anthropic key
KEY=""
for try in 1 2 3; do
  KEY="$(ask_hidden "Paste an Anthropic API key for the VAL desk (console.anthropic.com > API keys). It goes straight into Google Secret Manager; nobody sees it.")"
  KEY="$(printf %s "$KEY" | tr -d '[:space:]')"
  [ -z "$KEY" ] && { say "anthropic: cancelled"; break; }
  CODE="$(printf 'header = "x-api-key: %s"\nheader = "anthropic-version: 2023-06-01"\n' "$KEY" | curl -s -o /dev/null -w '%{http_code}' -K - https://api.anthropic.com/v1/models)"
  if [ "$CODE" = "200" ]; then
    printf %s "$KEY" | save_secret anthropic-api-key && say "anthropic: saved (key works)" && break
    say "anthropic: key works but saving failed"; note "The key works, but saving it to Google failed. Tell Claude."; break
  fi
  say "anthropic: Anthropic answered $CODE"
  note "Anthropic did not accept that key (answer $CODE). Try again."
  KEY=""
done
KEY=""

# 2. Board password
for try in 1 2 3; do
  P1="$(ask_hidden "Choose a password for the VAL board login (8+ characters).")"
  [ -z "$P1" ] && { say "password: cancelled"; break; }
  if [ "${#P1}" -lt 8 ]; then note "Use at least 8 characters."; continue; fi
  P2="$(ask_hidden "Type the board password again.")"
  if [ "$P1" != "$P2" ]; then note "The two passwords did not match. Try again."; continue; fi
  HASH="$(printf %s "$P1" | /usr/bin/python3 -c '
import base64, hashlib, os, sys
pw = sys.stdin.buffer.read()
salt = os.urandom(16)
n = 100000
dk = hashlib.pbkdf2_hmac("sha256", pw, salt, n, 32)
print("pbkdf2$sha256$%d$%s$%s" % (n, base64.b64encode(salt).decode(), base64.b64encode(dk).decode()))
')"
  P1=""; P2=""
  if [ -n "$HASH" ] && printf %s "$HASH" | save_secret val-board-password-hash; then
    say "password: saved (hash only)"
  else
    say "password: saving failed"
  fi
  HASH=""
  break
done

note "Done. Claude will finish setting up the desk. You can close this window."
say "finished"
