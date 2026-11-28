<p align="center">
  <img src="web/assets/img/logo.svg" width="72" alt="MeetFlow logo">
</p>

<h1 align="center">MeetFlow</h1>

<p align="center"><b>From meeting to execution, without your data leaving the room.</b><br>
Local AI turns recordings into speaker-labelled transcripts, minutes, accountable action items and a dependency-aware roadmap.</p>

<p align="center">
  🌐 <b>Website:</b> <a href="https://git@github.com:joffin225.github.io/meetflow.git/">your-github-username.github.io/meetflow</a> ·
  ▶️ <b>Live demo:</b> <a href="https://git@github.com:joffin225.github.io/meetflow.git/demo/">try it in your browser</a> ·
  ⬇️ <b>Download:</b> <a href="https://github.com/git@github.com:joffin225/meetflow.git/releases/latest/download/MeetFlow-macOS-arm64.dmg">MeetFlow for macOS (.dmg)</a>
</p>

<p align="center"><img src="site/assets/screens/actions.jpg" width="900" alt="MeetFlow: action items with owners, deadlines, warnings and transcript evidence"></p>

---

## What it does

```
Recording ─► Transcript with speakers ─► (you review) ─► Minutes · Decisions · Action items ─► (you approve) ─► Roadmap ─► Task board
```

- **Who said what, when.** A local speech-to-text model (faster-whisper) and speaker detection (pyannote) produce a timestamped transcript. Name the voices, fix any words, approve it.
- **Minutes that separate decisions from ideas.** Summary, decisions vs proposals, risks, open questions.
- **Accountable action items.** Each item has an owner, a deadline ("by Friday" becomes a real date) and a link to the exact transcript lines. Missing or vague owners and deadlines are flagged, never invented.
- **Execution roadmap.** Workstreams, dependency graph with cycle detection, milestones, timeline, overload and deadline checks.
- **Memory across meetings.** A later meeting that moves a deadline updates the existing task, with full history.
- **Extra: any audio → diarized transcript.** Interviews, podcasts, lectures: export as Word, PDF, SRT, VTT, TXT, JSON or CSV.
- **Private by default.** Everything runs on your machine. External AI APIs are blocked unless you explicitly allow them.

## Install

**Mac app (Apple silicon, macOS 13+, 16 GB RAM recommended):**

1. Download **[MeetFlow-macOS-arm64.dmg](https://github.com/git@github.com:joffin225/meetflow.git/releases/latest/download/MeetFlow-macOS-arm64.dmg)** from [Releases](https://github.com/git@github.com:joffin225/meetflow.git/releases).
2. Open it and drag **MeetFlow** to **Applications**.
3. Open MeetFlow. The first time, macOS asks you to confirm an app from the internet: click **Done**, then go to
   **System Settings → Privacy & Security** and click **Open Anyway**.
4. The **setup assistant** downloads the local AI once: the engine, the speech model and the language model via
   [Ollama](https://ollama.com), which it can install for you. That's about 7 GB, or 10–30 minutes.
   Speaker detection is optional and needs a free Hugging Face token; the assistant shows you how.

After that, MeetFlow works offline in its own window. Your data stays in `~/Library/Application Support/MeetFlow`.

<details><summary><b>Windows, Linux or a team server (optional)</b></summary>

Run the same app with Docker and open it in a browser:

```bash
cp .env.example .env      # set MI_UI_PASSWORD (and HF_TOKEN)
docker compose up -d --build
```

See [section 4 of the guide](docs/DEPLOYMENT_GUIDE.md#4-optional-run-on-windows-linux-or-a-server).
</details>

<details><summary><b>Developers: run from source</b></summary>

```bash
git clone https://github.com/git@github.com:joffin225/meetflow.git.git && cd meetflow
scripts/setup_mac.sh      # Python env, packages, AI models, tests (needs FFmpeg + Ollama)
scripts/run_local.sh      # opens http://localhost:8000
python3 packaging/macos/build_app.py --repo git@github.com:joffin225/meetflow.git   # builds dist/MeetFlow-macOS-arm64.dmg
```

No recording handy? `python scripts/make_sample_meeting.py samples/weekly_review.m4a` creates a 3-person test
meeting with macOS voices (`--interview` for a 2-person interview).
</details>

## Documentation

| Document | For |
|---|---|
| [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) | Install the Mac app, build the `.dmg`, publish on GitHub (website, demo, releases); optional Docker/server |
| [docs/PRODUCT_DOCUMENTATION.md](docs/PRODUCT_DOCUMENTATION.md) | What MeetFlow does: a plain-language part and a technical part |
| `http://localhost:8000/docs` | Interactive API reference (while MeetFlow is running) |

## Project layout

```
web/            The MeetFlow interface (plain HTML/CSS/JS modules, no build step), served by the API at /
desktop/        Mac app: native window (pywebview) + first-launch setup assistant
packaging/      macos/: app icon, launcher, build_app.py (MeetFlow.app + .dmg)
backend/        FastAPI: api/ (routes), services/ (business logic), repositories/, schemas/, core/ (config, auth)
ai/             llm/ (Ollama, OpenAI-compatible, fake), asr/ (faster-whisper, pyannote, fake),
                prompts/ (versioned), workflows/ (LangGraph pipeline), evaluation/ (metrics)
database/       SQLAlchemy models (SQLite by default, PostgreSQL-ready)
site/           Public website (GitHub Pages): landing page, installer, demo data
scripts/        setup, run, site build, evaluation, sample-audio generator
tests/          unit + integration tests with fake models (seconds, no GPU)
deploy/         optional server: Caddy (HTTPS) config;  Dockerfile + docker-compose*.yml at the root
```

## Development

```bash
python -m pytest -q                                     # 62 tests, ~2 s, no models needed
python scripts/build_site.py build --repo you/meetflow  # build the website + demo into _site/
python -m http.server -d _site 8080                     # preview it
```

Releases: bump `backend/version.py`, then `git tag v1.0.1 && git push origin v1.0.1`. GitHub Actions runs the
tests, builds and test-installs the Mac app on an Apple-silicon runner, attaches `MeetFlow-macOS-arm64.dmg` to the
GitHub Release, refreshes the website, and (optionally) publishes a Docker image.
