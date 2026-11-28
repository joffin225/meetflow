#!/usr/bin/env bash
# MeetFlow installer for macOS (Apple silicon).
#
#   curl -fsSL {{SITE_URL}}install.sh | bash
#
# Downloads the latest release of https://github.com/{{REPO}} into ~/MeetFlow (override with MEETFLOW_HOME=...),
# then runs scripts/setup_mac.sh. Re-running updates the code and keeps your recordings, database and settings.
set -euo pipefail

REPO="{{REPO}}"
DEST="${MEETFLOW_HOME:-$HOME/MeetFlow}"
say() { printf '\033[1;35m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || fail "This installer is for macOS. On Linux or Windows, use Docker: https://github.com/$REPO/blob/main/docs/DEPLOYMENT_GUIDE.md"
[ "$(uname -m)" = "arm64" ] || echo "Warning: MeetFlow is tested on Apple silicon Macs; an Intel Mac will be much slower."

if ! command -v ffmpeg >/dev/null; then
  if command -v brew >/dev/null; then
    say "Installing FFmpeg with Homebrew"
    brew install ffmpeg
  else
    fail "FFmpeg is required. Install Homebrew from https://brew.sh, then run: brew install ffmpeg"
  fi
fi
command -v ollama >/dev/null || fail "Ollama is required. Install it from https://ollama.com/download, open it once, then run this installer again."

say "Finding the latest MeetFlow release"
TAG=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null \
  | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1 || true)
if [ -n "$TAG" ]; then
  URL="https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz"
else
  TAG="main"
  URL="https://github.com/$REPO/archive/refs/heads/main.tar.gz"
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
say "Downloading MeetFlow $TAG"
curl -fsSL "$URL" | tar -xz -C "$TMP"
SRC=$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)
mkdir -p "$DEST"
# Update the code; never touch the user's data (storage/), settings (.env) or Python environment (.venv/).
rsync -a --delete --exclude storage --exclude .env --exclude .venv "$SRC"/ "$DEST"/
say "Installed to $DEST"

cd "$DEST"
bash scripts/setup_mac.sh

say "All set. Start MeetFlow any time with:  $DEST/scripts/run_local.sh"
say "or double-click MeetFlow.command in $DEST/scripts (drag it to the Dock for one-click access)."
