#!/usr/bin/env bash
# One-time MeetFlow setup on macOS (Apple silicon). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Checking system tools"
command -v ffmpeg >/dev/null || { echo "FFmpeg missing. Install with: brew install ffmpeg"; exit 1; }
command -v ollama >/dev/null || { echo "Ollama missing. Install it from https://ollama.com/download"; exit 1; }

# Pick a Python 3.10+. Prefer Anaconda (it may already have PyTorch/pyannote/faster-whisper, reused via
# --system-site-packages so nothing large downloads twice), then Homebrew Python, then python3.
py_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; }
PY=""
VENV_FLAGS=""
if [ -x /opt/anaconda3/bin/python ] && py_ok /opt/anaconda3/bin/python; then
  PY=/opt/anaconda3/bin/python
  VENV_FLAGS="--system-site-packages"
else
  for c in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null && py_ok "$(command -v "$c")"; then PY=$(command -v "$c"); break; fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.10 or newer is required. Install with: brew install python@3.12"; exit 1; }
echo "==> Using $PY ($($PY --version))"

if [ ! -d .venv ]; then
  echo "==> Creating virtual environment .venv"
  # shellcheck disable=SC2086
  "$PY" -m venv $VENV_FLAGS .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
echo "==> Installing Python packages (first time: several minutes, ~2 GB)"
pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "==> Created .env from .env.example (edit it to change models or add HF_TOKEN)"
fi
chmod +x scripts/*.sh scripts/MeetFlow.command 2>/dev/null || true

MODEL=$(grep -E '^MI_LLM_MODEL=' .env | cut -d= -f2 || true)
MODEL=${MODEL:-qwen3.5:4b}
if ! curl -s http://localhost:11434/api/version >/dev/null 2>&1; then
  (ollama serve >/tmp/ollama.log 2>&1 &)
  sleep 3
fi
if ! ollama list | grep -q "^${MODEL}"; then
  echo "==> Pulling the AI model ${MODEL} (one-time download)"
  ollama pull "${MODEL}"
fi

ASR_MODEL=$(grep -E '^MI_ASR_MODEL=' .env | cut -d= -f2 || true)
ASR_MODEL=${ASR_MODEL:-large-v3-turbo}
echo "==> Downloading the Whisper speech model '${ASR_MODEL}' (one-time, ~1.5 GB for large-v3-turbo)"
python -c "from faster_whisper import download_model; download_model('${ASR_MODEL}')" \
  || echo "    Download failed or stalled; it will be retried on the first transcription."

echo "==> Running the test suite"
python -m pytest -q

cat <<'MSG'

MeetFlow is set up.
  Start it:         scripts/run_local.sh        (or double-click scripts/MeetFlow.command in Finder)
  It opens:         http://localhost:8000

One more step for speaker detection (one-time):
  1. Accept the conditions at https://huggingface.co/pyannote/speaker-diarization-community-1
  2. Run `hf auth login` with a read token (or put HF_TOKEN=... in .env)
MSG
