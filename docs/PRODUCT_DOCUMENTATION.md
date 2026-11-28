# MeetFlow: product documentation

**Version 1.0 · November 2026** · Website and live demo: https://git@github.com:joffin225.github.io/meetflow.git/

MeetFlow is the product name of the *Meeting Intelligence & Execution Planner* specification.

This document has two parts:

- **Part 1, in plain language**: what the product does and why it can be trusted. No technical background needed.
- **Part 2, technical**: architecture, pipeline, data model, guardrails, reliability, security, evaluation.

---

# Part 1: In plain language

## 1. The problem

Teams spend hours in meetings, but what was *agreed* is often lost. Minutes are written late or not at all.
People remember different deadlines. A suggestion gets treated as a decision. Two weeks later nobody is sure who
promised what.

## 2. What the product does

You give it a recording of a meeting. It gives you back:

1. **A transcript that knows who spoke**: every sentence, with a time stamp and a speaker label you can rename
   ("Speaker 2" → "Ravi").
2. **Meeting minutes**: a short summary, the topics discussed, what was **decided**, what was only **proposed**,
   the risks and the open questions.
3. **Action items**: who will do what, by when, each linked to the exact words spoken in the meeting.
4. **An execution roadmap**: the approved tasks grouped into streams of work, put in a sensible order (what must
   happen first), shown on a timeline.
5. **A task board** that carries over from meeting to meeting. If next week's meeting moves a deadline, the existing
   task is updated and the change is recorded. No duplicate is created.

**Getting it:** MeetFlow is a Mac app. Download it from the website, drag it to Applications and open it. The first
time, a setup assistant downloads the local AI (about 7 GB, once). After that it works offline.

You can also try it without installing anything: the **live demo** on the MeetFlow website shows a real sample
meeting that MeetFlow processed on a laptop: transcript, minutes, action items and roadmap. It's read-only.

### A short example

In a 1-minute recording, the project lead says *"We agree data collection must be finished by December fifth.
Daniel, can you confirm?"* and Daniel replies *"Yes, I will finish data collection by December fifth."*

The product produces:

| | |
|---|---|
| Decision | Data collection must be finished by 5 December (confirmed) |
| Action item | Finish data collection · **Owner: Daniel** (he accepted) · **Deadline: 5 Dec** (said: "by December fifth") |
| Evidence | The two sentences above, with their time stamps. One click shows them |
| Proposal (not a decision) | "Maybe we should build a dashboard", flagged as a suggestion only |

## 3. Why you can trust it

| Principle | What it means for you |
|---|---|
| **The AI suggests, you decide** | Nothing becomes an official task until a person approves it. You can edit, reassign, change dates, reject or merge. |
| **Every task shows its proof** | Each action item links to the exact sentences in the recording. If the AI cannot point to evidence, the item is flagged. |
| **No invented owners or deadlines** | If nobody was named, the task says *Unassigned*. If a date was never mentioned, there is no date. If the AI names someone who was never mentioned, that name is removed. |
| **Suggestions are not decisions** | "Maybe we could…" is labelled a *proposal*. Tasks someone was *asked* to do are marked differently from tasks they *agreed* to do. |
| **Unclear dates are flagged** | "Next Friday" could mean two different days, so the app asks you to confirm. The original words are always kept. |
| **Nothing is overwritten** | The original transcript, your corrections and the approved version are kept separately. Every change to a task is logged with who, when and why. |
| **Private by default** | Speech recognition and the AI model run **on your own computer**. Recordings are never sent to an outside service unless an administrator explicitly allows it. |
| **AI ideas are labelled** | In the roadmap, the AI's own suggestions (extra tasks, milestones, task order) are shown separately from what the meeting actually decided. |

## 4. Bonus tool: a speaker-labelled transcript of *any* audio

Not every recording is a meeting. The **Diarized transcript** tool takes any audio or video (an interview, a podcast,
a lecture, a focus group, a phone call) and returns a transcript showing **who said what and when**. You can
name the speakers, correct mistakes and download it as a Word document, PDF, plain text, subtitles (SRT/VTT) or data
files. It skips the minutes and tasks.

## 5. What it does not do (yet)

- It does not join live calls. You upload a recording afterwards.
- It does not send emails, book calendars or push tasks into other tools (Jira, Asana…).
- It does not know people's real names from their voices. You name each speaker once per meeting.
- Accuracy drops with poor audio, heavy cross-talk and less common languages. Always review before sharing.
- The shared-password protection for the cloud version is basic. Organisation-wide sign-in is a next step.

## 6. Glossary

| Term | Meaning |
|---|---|
| Transcript | The written text of everything said |
| Diarization | Working out *who* spoke *when* (speaker labels) |
| Speech recognition (ASR) | Turning speech into text |
| Language model (LLM) | The AI that reads the transcript and drafts minutes, tasks and plans |
| Local-first | Runs on your own machine instead of a company's cloud service |
| Action item | A specific piece of work someone needs to do |
| Commitment | An action item the owner explicitly accepted |
| Workstream | A group of related tasks (e.g. "Data preparation") |
| Dependency | Task B cannot start until task A is finished |
| Milestone | A meaningful checkpoint, e.g. "Dataset ready" |
| Gantt chart | A timeline showing each task as a bar between its start and end dates |

## 7. The 60-second explanation

> "You record your meeting. The app writes down everything that was said and who said it. It then drafts the
> minutes and pulls out the to-dos: who promised what, and by when. Every to-do points back to the exact
> sentence in the recording, so you can check it. You approve the ones that are right. The app turns the approved
> to-dos into a project plan with a timeline, and keeps tracking them across future meetings. It runs on your own
> laptop, so confidential conversations stay private."

---

# Part 2: Technical documentation

## 1. Architecture

A **modular monolith** (spec §8.2): one FastAPI service with independent modules and a single background worker.
The same service serves the web app (`web/`, plain HTML/CSS/ES modules, no build step) at `/`, and the web app talks
to the API only over HTTP, from the same origin.

```mermaid
flowchart TB
    UI["MeetFlow web app<br/>web/ (served at /)"] -- "REST + session cookie" --> API["FastAPI<br/>backend/api"]
    API --> SVC["Services<br/>backend/services"]
    API -- "job id (202)" --> Q["Job runner<br/>1 worker thread"]
    Q --> G["LangGraph pipeline<br/>ai/workflows/meeting_graph.py"]
    G --> MEDIA["FFmpeg<br/>validate · extract · 16 kHz mono"]
    G --> ASR["faster-whisper<br/>large-v3-turbo, word timestamps"]
    G --> DIA["pyannote.audio<br/>community-1 (MPS/CUDA/CPU)"]
    G --> LLM["LLM client<br/>Ollama · OpenAI-compatible · fake"]
    G --> VAL["Deterministic validators<br/>evidence · owners · dates · NetworkX DAG"]
    SVC & G --> DB[("SQLite → PostgreSQL<br/>SQLAlchemy")]
    SVC & G --> FS[("storage/<br/>uploads · audio · checkpoints")]
```

### Technology choices

| Layer | Technology | Why |
|---|---|---|
| UI | Vanilla HTML/CSS + ES modules, dark theme | No build step or Node toolchain; the same files run locally, in Docker and as the static demo on GitHub Pages; all assets self-hosted (no CDN calls) |
| API | FastAPI + Pydantic v2 | Typed request/response schemas, automatic OpenAPI docs at `/docs` |
| Orchestration | LangGraph `StateGraph` | One node per stage, conditional halts for human gates (falls back to an identical sequential runner if LangGraph is absent) |
| ASR | faster-whisper (CTranslate2) | Its authors report up to 4× the speed of reference Whisper at the same accuracy; word-level timestamps, VAD filter |
| Diarization | pyannote.audio 4, `speaker-diarization-community-1` | Open model; *exclusive* (non-overlapping) output aligns cleanly with ASR words |
| LLM | Ollama (default `qwen3.5:4b`) | Local, OpenAI-style API, JSON-schema-constrained decoding where the model supports it |
| Validation | Pydantic + rule-based validators | LLM output is never trusted unchecked |
| Graph | NetworkX | Cycle detection, topological ordering, scheduling |
| Storage | SQLAlchemy 2 (SQLite now, PostgreSQL-ready), files on disk | Zero-setup locally; `JSON` → `JSONB` on Postgres automatically |
| Exports | python-docx, ReportLab | DOCX/PDF without external services |

## 2. Processing pipeline

Every stage is a separate LangGraph node (spec §11.1). The node wrapper records status, attempts, duration and errors,
and skips stages already completed. That is the checkpoint.

| # | Stage | What it does | Persisted output (checkpoint) |
|---|---|---|---|
| 1 | `media_validation` | ffprobe: readable, has audio, duration > 0.5 s, detects video | meeting row |
| 2 | `audio_extraction` | video → WAV (first audio stream) | `storage/audio/<id>/extracted.wav` |
| 3 | `audio_preprocessing` | 16 kHz mono PCM for models + 48 kbps MP3 preview for playback | `audio_16k.wav`, `preview.mp3` |
| 4 | `transcription` | **unloads the LLM first**, Whisper with word timestamps + VAD, then frees the model | `asr_raw.json` |
| 5 | `diarization` | pyannote on an in-memory waveform; min/max/exact speaker hints; MPS→CPU fallback; on failure a warning and a single speaker | `diarization.json` |
| 6 | `transcript_alignment` | each *word* gets the speaker whose turn covers its midpoint (nearest within 1 s otherwise); words grouped into segments on speaker change / pause > 1.5 s / length > 30 s at sentence end; speakers renumbered by first appearance | transcript **v1 (original)**, speakers |
| 7 | `transcript_review` | **gate**: halts for human review unless *auto-continue* | – |
| 8 | `topic_segmentation` | splits the working transcript into context-sized windows at segment boundaries | window ranges |
| 9 | `summary_generation` | map: minutes per window → reduce: merge prompt; invalid segment refs removed | `meeting_summaries` vN |
| 10 | `decision_extraction` | decision vs proposal, confirmed vs uncertain, evidence | `meeting_decisions` |
| 11 | `action_extraction` | raw candidates per window (indexes for in-meeting dependencies) | `actions_raw.json` |
| 12 | `evidence_validation` | deterministic rules (§4) → `action_items` as `pending_approval` | `action_items`, `task_history` |
| 13 | `project_state_update` | links new items to existing project tasks; proposes deadline/owner changes | `related_task_id`, `proposed_changes` |
| 14 | `human_approval` | **gate**: halts until a person approves/rejects/merges | – |
| 15 | `roadmap_generation` | LLM groups approved tasks into workstreams, infers dependencies, suggests milestones/tasks | raw JSON per job |
| 16 | `dependency_validation` | NetworkX validation + scheduling → new roadmap version | `roadmaps`, `workstreams`, `task_dependencies` |

Pipelines (`ai/workflows/meeting_graph.py`): `transcribe` (1–7), `full` (1–14), `intelligence` (8–14),
`actions` (11–14), `roadmap` (15–16), and `audio` (1–6) for the diarized-transcript tool.

### Meeting lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: upload
    queued --> processing
    processing --> awaiting_transcript_review: stages 1-6 done
    awaiting_transcript_review --> transcript_approved: approve
    transcript_approved --> analysing: generate minutes
    awaiting_transcript_review --> analysing: generate minutes (unapproved)
    analysing --> awaiting_action_approval: stages 8-13 done
    awaiting_action_approval --> completed: no pending items left
    processing --> failed
    analysing --> failed
    failed --> queued: retry (resumes at failed stage)
```

## 3. Long recordings and memory (16 GB Apple-silicon target)

- **One heavy model at a time:** a single worker thread; the LLM is unloaded (`keep_alive: 0`) before Whisper loads;
  Whisper and pyannote release their memory after each stage.
- **Chunking:** transcripts above `max_chunk_chars` (40,000 characters by default, roughly 10k tokens) are processed in windows and
  merged, so recordings of any length fit the context window (`num_ctx` 32k).
- Sizing (from the machine spec): 4B model ≈ 4 GB, 8B ≈ 6 GB; Whisper large-v3-turbo int8 ≈ 1–2 GB; pyannote < 1 GB.

## 4. Guardrails: how AI output is checked

LLM prompts (versioned files in `ai/prompts/`) state the rules. Separately, **deterministic code enforces them**
(`backend/services/evidence_service.py`). Problems become visible *flags* on each item; they are never silently fixed.

| Rule (spec §5.3) | Enforcement | Flag shown |
|---|---|---|
| Every item links to evidence | segment IDs must exist; if not, re-link via the quoted words (fuzzy ≥ 0.6) | `no_evidence`, `invalid_segment_reference`, `evidence_relinked` |
| Quote must match evidence | quoted words compared with cited segments | `quote_not_found_in_evidence` |
| No owner without evidence | name must appear in the transcript or speaker mapping, else → *Unassigned* | `owner_not_supported_by_transcript`, `missing_owner` |
| "We/the team" is not an owner | collective owners → *Unassigned* | `collective_owner` |
| Owner ≠ person who mentioned it | `mentioned_by_speaker_id` stored separately | – |
| Accepted vs proposed | `commitment_status` accepted/proposed/unclear; owner status confirmed only if accepted | `proposed_not_accepted` |
| Unconfirmed speaker identity | owners resolved from an unconfirmed speaker mapping are flagged | `speaker_identity_unconfirmed` |
| Never invent deadlines | the deadline words must appear in the evidence/transcript, else dropped | `deadline_not_in_transcript` |
| Preserve original expression | `deadline_expression` kept verbatim next to `deadline_date` | – |
| Ambiguous deadlines | resolver returns `needs_confirmation` ("next Friday", "05/12", "next week", "December") | `ambiguous_deadline` |
| Duplicates | description similarity ≥ 0.85 → merged, evidence combined | – |
| Contradictions | similar tasks with different owners/deadlines | `contradictory_commitment:*` |
| Explicit vs inferred | `statement_type`; inferred tasks flagged | `inferred_task` |
| Confidence | model confidence reduced for each problem; capped at 0.3 without evidence | – |
| Proposal ≠ decision | separate `category`; only explicit agreement with valid evidence becomes `confirmed` | – |

**Deadline resolution** (`date_resolver.py`) is relative to the *meeting date* and handles: today/EOD, tomorrow,
weekdays (this/next), end of week/month/quarter/year, "in N days/weeks/months", explicit dates with or without year
(rolling into next year when needed), month-only and vague expressions.

**Roadmap separation (spec §6.4):** explicit dependencies come only from meeting-extracted task links; the LLM may
add only *inferred* ones; milestones and recommended tasks are tagged `ai_recommended` and shown on a separate tab.

**Dependency validation** (`dependency_service.py`): cycles (reported, then broken by removing inferred edges first so
a schedule still exists), invalid/self references, prerequisites that are not approved, a task due before its
prerequisite, infeasible deadlines after scheduling, unassigned owners, missing/overdue deadlines, and owners with more
than N open tasks. Start dates are derived from prerequisites; tasks without deadlines get an *estimated* 3-day bar.

## 5. Data model

```mermaid
erDiagram
    projects ||--o{ meetings : has
    projects ||--o{ participants : has
    projects ||--o{ roadmaps : has
    meetings ||--o{ speakers : has
    meetings ||--o{ transcript_versions : "original / corrected / approved"
    transcript_versions ||--o{ transcript_segments : contains
    meetings ||--o{ meeting_summaries : "versioned"
    meetings ||--o{ meeting_decisions : has
    meetings ||--o{ action_items : has
    action_items ||--o{ task_history : "audit log"
    roadmaps ||--o{ workstreams : has
    roadmaps ||--o{ task_dependencies : has
    meetings ||--o{ processing_jobs : runs
    meetings ||--o{ model_runs : "model + prompt version"
```

Principles enforced (spec §9.2): every meeting belongs to a project; segments belong to a transcript version; original
ASR output is never modified (corrections and approvals are new versions); every task keeps its evidence and every
change is written to `task_history` (field, old, new, who, meeting, reason); minutes and roadmaps are versioned;
every LLM call is logged to `model_runs` with provider, model, prompt name and prompt version, duration and success;
`origin`/`created_by`/`is_human_edited` distinguish human from AI content.

The diarized-transcript tool stores its items as `meetings.kind = 'audio'` in a hidden system project, so it reuses
the same transcript, speaker and export machinery.

## 6. API

Full interactive reference at `/docs`. When `MI_UI_PASSWORD` or `MI_API_KEY` is set, every endpoint except
`/system/health` and `/auth/*` requires either the web app's session cookie or an `X-API-Key` header. Errors are always
`{"error": {"code", "message", "details"}}`. Long operations return `202` with a `job_id`.

| Area | Endpoints |
|---|---|
| Projects | `POST/GET /projects`, `GET/DELETE /projects/{id}`, `POST /projects/{id}/participants`, `GET /projects/{id}/progress` |
| Meetings | `POST /meetings/upload`, `POST /meetings/import-path`, `GET /meetings`, `GET/PATCH/DELETE /meetings/{id}`, `POST /meetings/{id}/process`, `GET /meetings/{id}/status`, `GET /meetings/{id}/media` |
| Transcripts | `GET/PUT /meetings/{id}/transcript`, `POST /meetings/{id}/transcript/approve`, `GET/PUT /meetings/{id}/speakers` |
| Minutes | `GET/PUT /meetings/{id}/minutes`, `POST /meetings/{id}/generate-minutes`, `POST /meetings/{id}/minutes/approve`, `GET /meetings/{id}/decisions`, `PUT /decisions/{id}` |
| Actions | `GET /meetings/{id}/actions`, `POST /meetings/{id}/extract-actions`, `POST /meetings/{id}/actions`, `GET/PUT /actions/{id}`, `POST /actions/{id}/approve`, `POST /actions/{id}/reject`, `POST /actions/merge`, `GET /actions/{id}/history`, `GET /actions/{id}/evidence` |
| Execution | `GET /projects/{id}/tasks`, `PUT /tasks/{id}/status` |
| Roadmaps | `POST /roadmaps/generate`, `GET /projects/{id}/roadmap`, `GET /projects/{id}/roadmaps`, `GET/PUT /roadmaps/{id}`, `POST /roadmaps/{id}/validate`, `POST /roadmaps/{id}/approve` |
| Any audio | `POST /audio/transcribe`, `GET /audio` |
| Export | `GET /meetings/{id}/export?artifact=minutes|actions|transcript&format=md|docx|pdf|csv|txt|srt|vtt|json`, `GET /projects/{id}/export?artifact=roadmap|tasks` |
| Sign-in | `GET /auth/status`, `POST /auth/login`, `POST /auth/logout` |
| Jobs / system | `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/retry`, `GET /system/health`, `GET/PUT /system/config`, `POST /system/retention/run`, `GET /stats` |

## 7. Model abstraction and configuration

Business logic depends only on three interfaces: `LLMClient` (`ai/llm/base.py`), `ASREngine` and `Diarizer`
(`ai/asr/base.py`). Implementations are chosen by factories from configuration:

| Interface | Implementations |
|---|---|
| `LLMClient` | `ollama` (native API, JSON-schema `format`; automatic fallback to prompt-embedded schema for models without constrained decoding), `openai_compatible` (LM Studio, llama.cpp, vLLM, Groq, OpenAI…), `fake` |
| `ASREngine` | `faster_whisper`, `fake` |
| `Diarizer` | `pyannote`, `fake` |
| `EmbeddingModel` (optional) | Ollama embeddings, for semantic task matching across meetings |

All LLM output passes `generate_json` → Pydantic validation → automatic re-ask with the validation error (up to
`max_retries`).

Configuration precedence: `configs/*.yaml` → environment variables (`MI_*`, `.env`) → runtime overrides saved from
the Settings page.

## 8. Reliability

- **Checkpoints:** each stage's output is on disk or in the database; `meetings.stage_status` records completion.
  A retry starts a new job that skips completed stages. A failed roadmap never re-runs transcription.
- **Idempotent retries:** re-running extraction replaces only untouched AI suggestions; anything approved or edited by
  a person is kept and not duplicated.
- **Restart safety:** jobs interrupted by a server restart are marked failed on startup and can be retried.
- **Graceful degradation:** a diarization failure yields a usable single-speaker transcript with a visible warning.
- **Concurrency guard:** one active job per meeting and per project roadmap.

## 9. Security and privacy (spec §15)

- Local processing by default; a non-local LLM endpoint is **refused** unless `MI_ALLOW_EXTERNAL_LLM=true`.
- Recordings stored under `storage/` (or a Docker volume); never committed to Git.
- Retention: `MI_DELETE_MEDIA_AFTER_DAYS` deletes original media while keeping transcripts; per-meeting
  "delete recording only" and full delete of a meeting or project with all derived data.
- Transcripts are not written to logs.
- Sign-in: `MI_UI_PASSWORD` protects the web app. A successful sign-in sets a signed (HMAC-SHA256), expiring,
  `HttpOnly`, `SameSite=Lax` session cookie, marked `Secure` over HTTPS. Failed attempts are throttled (10 per 5 minutes
  per client). Scripts can use `X-API-Key` (constant-time compare). Anonymous health checks get no system details.
- The web app sends a strict Content-Security-Policy (`default-src 'self'`, no inline scripts, no third-party hosts),
  `X-Content-Type-Options: nosniff` and `frame-ancestors 'none'`. HTTPS via Caddy.
- Approvals and edits are recorded in `task_history`.
- Before multi-user use: add per-user accounts and project-level access control (not in v1).
- Recording consent: the upload screen reminds users; organisations must follow their own consent policy and local law.

## 10. Evaluation

`ai/evaluation/metrics.py` implements WER, CER, DER (pyannote.metrics), speaker attribution accuracy,
action precision/recall/F1, owner/deadline/evidence/commitment accuracy, unsupported-commitment rate, evidence
traceability, dependency precision/recall, deadline consistency, ROUGE-1/2/L. `scripts/evaluate.py` runs a benchmark
folder through the real API, reports **per audio condition and language** (not only the average), stores JSON in
`benchmarks/results/`, and optionally logs to MLflow. `--model` compares LLMs (Qwen, Gemma, Mistral…) on the same set.

MVP targets from the specification: WER ≤ 15 %, speaker attribution ≥ 90 %, action precision ≥ 90 % / recall ≥ 80 %,
owner accuracy ≥ 95 %, deadline accuracy ≥ 95 %, unsupported commitments ≤ 2 %, evidence traceability 100 %,
cycle detection 100 %, processing reliability ≥ 95 %. These can only be confirmed on your own 30–50 meeting benchmark.

### Measured on the development machine

A smoke test, **not** a benchmark: one 68-second, 3-speaker synthetic meeting made with macOS voices
(`scripts/make_sample_meeting.py`), on a MacBook Air M5 / 16 GB with `large-v3-turbo`, pyannote community-1 and
`qwen3.5:4b` (26 Nov 2026).

| Measure | Result |
|---|---|
| End-to-end time (upload → action items awaiting approval) | 111 s for 68 s of audio |
| Transcription / diarization / minutes / decisions / actions | 27 s / 29 s / 29 s / 4 s / 20 s |
| Roadmap generation + validation | 20 s |
| Word error rate | 5.7 % (mostly number formatting: "80%" vs "eighty percent") |
| Speakers | 3 detected, every sentence attributed to the right voice |
| Decisions | 1 of 1 found ("data collection by 5 December"); the dashboard idea was *not* turned into a decision |
| Action items | 3 of 3 real commitments found with correct deadlines and dependency chain; 1 extra item ("confirm the vendor") with no owner, correctly flagged for review |
| Roadmap | 2 workstreams, correct order (collect → clean → report), 0 validation errors, 2 AI suggestions kept separate |

Real meetings (noise, overlapping speech, accents, longer duration) will score lower. Use the benchmark to measure
your own conditions. Note: Ollama returns *"structured output is unavailable"* for `qwen3.5:4b`; the client
detects this and falls back to schema-in-prompt plus validation, which worked reliably in this run.
`qwen3-vl:8b-instruct` supports constrained decoding directly.

## 11. Testing

`python -m pytest`: 62 tests in about 2 seconds, using fake ASR/diarization/LLM providers so CI needs no models.
CI also syntax-checks the web app's JavaScript and builds the public website.

- **Unit:** date resolution (26 cases), word-speaker alignment, DAG validation (cycles, invalid references,
  contradictions, overload), evidence/owner/deadline rules, metrics, prompt loading, JSON repair and re-ask.
- **Integration / end-to-end:** upload → validation errors → transcript → speaker mapping → correction (original
  preserved) → approval → minutes (proposal ≠ decision) → actions (owner/deadline/evidence rules) → approval with
  history → roadmap → cycle detection on edit → task status → all export formats; cross-meeting deadline update
  with audit history; failed stage → retry from checkpoint; diarize-any-audio; external-LLM privacy block;
  confirming a speaker renames tasks still labelled with that voice; web app served with security headers; sign-in,
  cookie tampering and API-key access; media probing without ffprobe (desktop path).
- **Browser click-through (development):** the full flow was exercised in Chrome with Playwright against a live server:
  sign-in, upload, job progress, speaker naming, corrections, approvals, edits with history, downloads, drag-and-drop,
  roadmap edit/approve, any-audio, settings, sign-out, plus a phone-width layout check on every page.

## 12. Distribution: the Mac app

`MeetFlow-macOS-arm64.dmg` (about 20 MB) contains `MeetFlow.app`, a light native shell. Its parts are:

- **Launcher** (`Contents/MacOS/MeetFlow`, bash). Using a bundled, checksum-pinned `uv`, it creates a private
  Python 3.12 in `~/Library/Application Support/MeetFlow` with just the window component (pywebview). It then hands
  over to `desktop/main.py`.
- **Setup assistant** (`desktop/setup.html` + `desktop/main.py`, through a pywebview JS bridge). It:
  1. installs the AI engine from the **lock file resolved at build time** (`uv pip sync`, identical packages for
     every user);
  2. finds or optionally installs Ollama (the official app, from Ollama's GitHub releases) and pulls the model;
  3. downloads Whisper;
  4. connects Hugging Face for the gated speaker model, or detects an existing login.

  Progress is persisted in `setup_state.json`, so a quit resumes where it stopped. An app update only re-syncs the
  engine if the lock changed.
- **App window.** A native WKWebView window shows the same `web/` interface. FastAPI/uvicorn runs inside the same
  process on `127.0.0.1:47800`, falling back to a free port. Data is in `…/MeetFlow/data`, settings in
  `meetflow.env`.
- **Desktop-only behaviour:**
  - native Save dialogs for exports;
  - a menu with *Check for Updates…* (GitHub Releases API), *Open Data Folder*, *Show Logs* and *Run Setup
    Assistant…*;
  - idle sleep is prevented while jobs run (`caffeinate -i`);
  - a confirmation before quitting mid-job.
- **No Homebrew needed.** When FFmpeg isn't installed, conversion uses the static FFmpeg in `imageio-ffmpeg` and
  probing uses PyAV. The Whisper input is decoded from the preprocessed WAV directly, so PyAV API changes can't
  break transcription.
- **Build and release.** `packaging/macos/build_app.py` builds the app and the `.dmg`. The Release workflow
  (macOS arm64 runner) does a clean engine install, runs the test suite inside it and attaches the `.dmg`.
- **Signing.** Ad-hoc by default, so users confirm once with *Open Anyway*. Developer ID signing and notarization
  are supported through environment variables.

Measured on the development Mac:
- **Clean engine install:** about 1.1 GB downloaded and unpacked; the environment is 1.0 GB.
- **Interview inside the packaged app:** 46-second, 2-speaker interview transcribed and diarized in 31 seconds.
- **Meeting inside the packaged app:** 68-second meeting through to action items in about 4.5 minutes of
  processing (same 4 items and deadlines as the development run).

## 13. Optional server topology

```mermaid
flowchart LR
    U[Browser] -- HTTPS --> C[Caddy]
    C --> B["meetflow :8000<br/>web app + API + worker"]
    B --> O[ollama :11434]
    B --> V[(volumes: data, models)]
    B -.optional.-> P[(PostgreSQL)]
    GH[GitHub repository] -- "Actions: Website" --> GP["GitHub Pages<br/>landing page · live demo · install.sh"]
    GH -- "Actions: Release (tag v*)" --> R["GitHub Release + ghcr.io image"]
    R -.docker compose pull.-> B
```

The public website is static. Its demo is the same `web/` app with `window.MEETFLOW_DEMO` set, answering every
request from a snapshot of a real processed meeting (`scripts/build_site.py`). See
[DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).

## 14. Known limitations and next steps

| Area | Limitation | Next step |
|---|---|---|
| Access control | Shared UI password + API key | User accounts, SSO, per-project permissions |
| Scale | One worker thread (deliberate, for 16 GB machines) | Task queue (e.g. Redis-based) with GPU workers in the cloud |
| ASR | Whisper on CPU on Macs | MLX Whisper backend; NVIDIA Parakeet benchmark (spec §8.4) |
| Indic languages | Whisper quality varies | Plug the cached `indic-transcribe-core` / IndicTrans2 models in as `ASREngine` implementations |
| Topic segmentation | Windowing by size, not semantic topic | LLM/embedding-based topic boundaries |
| Project memory | Lexical matching (optional embeddings) | ChromaDB vector store across all meetings (P1) |
| Integrations | None (by design for v1) | Calendar, email, Jira/Asana export (P2) |
| Real time | Upload only | Live transcription (P2) |
| Platforms | Native app for macOS (Apple silicon); Windows/Linux via Docker | Windows/Linux desktop builds of the same launcher + pywebview shell |
| Code signing | Ad-hoc (users click *Open Anyway* once) | Developer ID signing + notarization (supported by the build script) |
| Migrations | `create_all` | Alembic once the schema stabilises |

## 15. Traceability to the MVP definition of done (spec §21)

| Requirement | Status |
|---|---|
| Create a project | ✅ Projects page, `POST /projects` |
| Upload audio/video; extract audio from video | ✅ FFmpeg stages 1–3 |
| Timestamped transcript; identify and map speakers | ✅ stages 4–6, speaker mapping with confirmation |
| Edit and approve transcript | ✅ corrected/approved versions, original preserved |
| Executive summary; structured minutes | ✅ stage 9, editable and versioned |
| Decisions and unresolved questions | ✅ stage 10 + minutes open questions |
| Action items with owners and deadlines | ✅ stages 11–12 with guardrails |
| View evidence for each action | ✅ evidence panel and `/actions/{id}/evidence` |
| Approve, reject or modify tasks | ✅ including reassign, deadline, priority, merge |
| Workstreams and roadmap; dependencies; cycle detection | ✅ stages 15–16, NetworkX |
| Visual roadmap | ✅ timeline (Gantt), dependency graph, workstream tables |
| Export minutes and plans | ✅ MD / DOCX / PDF / CSV (+ SRT/VTT/TXT/JSON transcripts) |
| Retrieve previous meetings within a project | ✅ meetings list, cross-meeting task linking and history |
| Recover from failures without restarting | ✅ stage checkpoints + retry |
| **Extra:** diarized transcript of any audio | ✅ Diarized transcript page, `POST /audio/transcribe` |
