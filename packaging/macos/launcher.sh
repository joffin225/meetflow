#!/bin/bash
# MeetFlow.app/Contents/MacOS/MeetFlow
# Creates (once) a private Python environment with the app window component, then hands over to desktop/main.py,
# which shows the setup assistant on first launch and the MeetFlow window afterwards.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
RES="$HERE/../Resources"
APP_SRC="$RES/app"
export MEETFLOW_UV="$RES/bin/uv"
export MEETFLOW_HOME="${MEETFLOW_HOME:-$HOME/Library/Application Support/MeetFlow}"
mkdir -p "$MEETFLOW_HOME/logs"
LOG="$MEETFLOW_HOME/logs/launcher.log"
exec >>"$LOG" 2>&1
echo "=== $(date '+%Y-%m-%d %H:%M:%S') launching MeetFlow from $HERE"

# Everything MeetFlow downloads stays inside its own folder, so deleting that folder removes it completely.
export UV_PYTHON_INSTALL_DIR="$MEETFLOW_HOME/python"
export UV_CACHE_DIR="$MEETFLOW_HOME/cache"
export UV_PYTHON_PREFERENCE=only-managed
export UV_NO_PROGRESS=1
# Apps opened from Finder get a minimal PATH; add the usual places for ollama / ffmpeg.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

VENV="$MEETFLOW_HOME/venv"
PY="$VENV/bin/python"

fail() {
  osascript -e "display alert \"MeetFlow couldn't start\" message \"$1\n\nDetails are in: $LOG\" as critical" >/dev/null
  exit 1
}

if ! "$PY" -c "import webview" >/dev/null 2>&1; then
  osascript -e 'display notification "Preparing MeetFlow for first use. This takes about a minute…" with title "MeetFlow"' >/dev/null
  if [ ! -x "$PY" ]; then
    "$MEETFLOW_UV" venv --python 3.12 "$VENV" \
      || fail "Couldn't download Python. Check your internet connection, then open MeetFlow again."
  fi
  "$MEETFLOW_UV" pip install --python "$PY" -c "$APP_SRC/requirements.lock" pywebview \
    || fail "Couldn't download the app window component. Check your internet connection, then open MeetFlow again."
fi

exec "$PY" "$APP_SRC/desktop/main.py"
