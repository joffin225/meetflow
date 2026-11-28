#!/usr/bin/env bash
# Start MeetFlow on this computer and open it in the browser. Ctrl+C stops it.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -d .venv ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PORT="${MEETFLOW_PORT:-8000}"
URL="http://localhost:${PORT}"

if [ "${MI_LLM_PROVIDER:-ollama}" = "ollama" ] && ! curl -s http://localhost:11434/api/version >/dev/null 2>&1; then
  echo "Ollama is not running; starting it in the background"
  (ollama serve >/tmp/ollama.log 2>&1 &)
  sleep 3
fi

mkdir -p storage
echo "Starting MeetFlow on ${URL}"
python -m uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}" &
SERVER_PID=$!
trap 'kill $SERVER_PID 2>/dev/null' EXIT INT TERM

for _ in $(seq 1 60); do
  curl -s "${URL}/system/health" >/dev/null 2>&1 && break
  sleep 1
done
if command -v open >/dev/null 2>&1 && [ -z "${MEETFLOW_NO_BROWSER:-}" ]; then
  open "${URL}"
fi
echo "MeetFlow is running at ${URL}  (API docs: ${URL}/docs). Press Ctrl+C to stop."
wait $SERVER_PID
