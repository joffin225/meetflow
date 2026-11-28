"""Stage implementations + background job runner.

- One worker thread: only one heavy model runs at a time (16 GB machine; spec 8.4).
- Stage checkpoints live in meetings.stage_status (or processing_jobs.stages for project jobs). Intermediate
  results are saved to disk/DB, so a retry skips completed stages (e.g. roadmap failure never re-runs ASR).
- Every stage records status, attempts, duration and errors.
"""
from __future__ import annotations

import logging
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select

from ai.workflows.meeting_graph import GATE_STAGES, PIPELINES, MeetingState, run_pipeline
from backend.core.config import get_settings
from backend.core.errors import Conflict, ValidationFailed
from backend.repositories import jobs as jobs_repo
from backend.repositories import transcripts as trepo
from backend.services import (action_service, alignment_service, decision_service, diarization_service,
                              media_service, project_memory_service, roadmap_service, summary_service,
                              transcription_service)
from backend.services.transcript_service import chunk_segments
from database.connection import session_scope
from database.models import Meeting, ProcessingJob, Speaker

log = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mi-worker")


class Halt(Exception):
    """Raised by gate stages to stop the graph and wait for a human."""

    def __init__(self, status: str):
        self.status = status


@dataclass
class StageContext:
    job_id: str
    meeting_id: str | None
    project_id: str | None
    params: dict
    stages: list[str]
    index: int = 0
    _last: float = field(default=0.0)

    def progress(self, fraction: float, message: str | None = None) -> None:
        now = time.monotonic()
        if fraction < 1.0 and now - self._last < 1.0:
            return
        self._last = now
        overall = (self.index + max(0.0, min(fraction, 1.0))) / max(len(self.stages), 1)
        jobs_repo.update(self.job_id, progress=round(overall, 3), message=message)


def _meeting_update(meeting_id: str, **fields) -> None:
    with session_scope() as db:
        m = db.get(Meeting, meeting_id)
        for k, v in fields.items():
            setattr(m, k, v)


def _add_warning(meeting_id: str, warning: str) -> None:
    with session_scope() as db:
        m = db.get(Meeting, meeting_id)
        m.warnings = list(dict.fromkeys([*(m.warnings or []), warning]))


# ------------------------------------------------------------------ stages
def media_validation(ctx: StageContext) -> dict:
    with session_scope() as db:
        m = db.get(Meeting, ctx.meeting_id)
        path = Path(m.media_path or "")
    if not path.exists():
        raise ValidationFailed("The original media file is missing (deleted by retention policy?)", code="media_missing")
    info = media_service.media_info(path)
    _meeting_update(ctx.meeting_id, duration_s=info["duration_s"], media_type="video" if info["has_video"] else "audio",
                    size_bytes=path.stat().st_size)
    return {"duration_s": info["duration_s"], "has_video": info["has_video"]}


def audio_extraction(ctx: StageContext) -> dict:
    with session_scope() as db:
        m = db.get(Meeting, ctx.meeting_id)
        media, media_type = Path(m.media_path), m.media_type
    if media_type == "video":
        extracted = media_service.extract_audio(media, ctx.meeting_id)
        _meeting_update(ctx.meeting_id, audio_path=str(extracted))
        return {"extracted": True}
    _meeting_update(ctx.meeting_id, audio_path=str(media))
    return {"extracted": False}


def audio_preprocessing(ctx: StageContext) -> dict:
    with session_scope() as db:
        src = Path(db.get(Meeting, ctx.meeting_id).audio_path)
    wav, preview = media_service.preprocess_audio(src, ctx.meeting_id)
    _meeting_update(ctx.meeting_id, audio_path=str(wav), preview_path=str(preview) if preview else None)
    return {"wav": wav.name}


def transcription(ctx: StageContext) -> dict:
    with session_scope() as db:
        m = db.get(Meeting, ctx.meeting_id)
        wav, language = m.audio_path, m.language
    result = transcription_service.transcribe(ctx.meeting_id, wav, language, progress=ctx.progress)
    _meeting_update(ctx.meeting_id, detected_language=result.language)
    return {"segments": len(result.segments), "language": result.language, "model": result.model}


def diarization(ctx: StageContext) -> dict:
    with session_scope() as db:
        m = db.get(Meeting, ctx.meeting_id)
        wav, mn, mx = m.audio_path, m.min_speakers, m.max_speakers
    exact = mn if mn and mx and mn == mx else None
    try:
        turns, model = diarization_service.diarize(ctx.meeting_id, wav, num_speakers=exact,
                                                   min_speakers=None if exact else mn,
                                                   max_speakers=None if exact else mx, progress=ctx.progress)
    except Exception as exc:  # keep the transcript usable even when speaker separation fails
        log.exception("Diarization failed")
        diarization_service.diarization_path(ctx.meeting_id).write_text('{"model": null, "turns": []}')
        _add_warning(ctx.meeting_id, f"Speaker diarization failed, so all speech is under one speaker: {exc}. "
                                     "Fix the cause (e.g. HF_TOKEN) and re-process with 'force'.")
        return {"turns": 0, "warning": str(exc)[:300]}
    if model is None:
        _add_warning(ctx.meeting_id, "Speaker diarization is disabled in Settings; one speaker label is used.")
    return {"turns": len(turns), "speakers": len({t.speaker for t in turns}), "model": model}


def transcript_alignment(ctx: StageContext) -> dict:
    asr = transcription_service.load_asr(ctx.meeting_id)
    turns, dmodel = diarization_service.load_diarization(ctx.meeting_id)
    segments = alignment_service.align(asr, turns)
    stats = alignment_service.speaker_stats(segments)
    with session_scope() as db:
        trepo.create_version(db, ctx.meeting_id, "original", segments, created_by="asr", note="Original ASR output",
                             asr_model=asr.model, diarization_model=dmodel, language=asr.language)
        existing = {s.speaker_id: s for s in db.scalars(select(Speaker).where(Speaker.meeting_id == ctx.meeting_id))}
        for spk, secs in stats.items():
            sp = existing.get(spk) or Speaker(meeting_id=ctx.meeting_id, speaker_id=spk)
            sp.speech_seconds = round(secs, 1)
            db.add(sp)
        m = db.get(Meeting, ctx.meeting_id)
        m.num_speakers = len(stats)
        m.status = "transcribed"
    return {"segments": len(segments), "speakers": len(stats)}


def transcript_review(ctx: StageContext) -> dict:
    if ctx.params.get("auto_continue"):
        return {"auto_continue": True}
    raise Halt("awaiting_transcript_review")


def topic_segmentation(ctx: StageContext) -> dict:
    _meeting_update(ctx.meeting_id, status="analysing")
    with session_scope() as db:
        version = trepo.get_version(db, ctx.meeting_id, "working")
        segs = trepo.segment_dicts(version)
        names, _ = trepo.speaker_names(db, ctx.meeting_id)
    chunks = chunk_segments(segs, names, get_settings().llm.max_chunk_chars)
    return {"windows": len(chunks), "transcript_version": version.version,
            "ranges": [[c[0]["segment_id"], c[-1]["segment_id"]] for c in chunks]}


def summary_generation(ctx: StageContext) -> dict:
    return {"minutes_version": summary_service.generate_minutes(ctx.meeting_id, progress=ctx.progress)}


def decision_extraction(ctx: StageContext) -> dict:
    n = decision_service.extract_decisions(ctx.meeting_id, progress=ctx.progress)
    if ctx.params.get("pipeline") == "minutes":
        _meeting_update(ctx.meeting_id, status="minutes_ready")
    return {"decisions": n}


def action_extraction(ctx: StageContext) -> dict:
    return {"candidates": action_service.extract_actions(ctx.meeting_id, progress=ctx.progress)}


def evidence_validation(ctx: StageContext) -> dict:
    return action_service.validate_and_store(ctx.meeting_id)


def project_state_update(ctx: StageContext) -> dict:
    return {"linked_to_existing_tasks": project_memory_service.compare_with_project(ctx.meeting_id)}


def human_approval(ctx: StageContext) -> dict:
    raise Halt("awaiting_action_approval")


def roadmap_generation(ctx: StageContext) -> dict:
    roadmap_service.generate(ctx.project_id, ctx.params["artifact_key"], progress=ctx.progress)
    return {}


def dependency_validation(ctx: StageContext) -> dict:
    roadmap_id = roadmap_service.validate_and_store(ctx.project_id, ctx.params["artifact_key"])
    jobs_repo.update(ctx.job_id, message=f"Roadmap {roadmap_id} created")
    return {"roadmap_id": roadmap_id}


STAGE_FUNCS = {f.__name__: f for f in (
    media_validation, audio_extraction, audio_preprocessing, transcription, diarization, transcript_alignment,
    transcript_review, topic_segmentation, summary_generation, decision_extraction, action_extraction,
    evidence_validation, project_state_update, human_approval, roadmap_generation, dependency_validation)}


# ------------------------------------------------------------------ runner
def _is_done(ctx: StageContext, stage: str) -> bool:
    with session_scope() as db:
        if ctx.meeting_id:
            status = (db.get(Meeting, ctx.meeting_id).stage_status or {}).get(stage, {})
        else:
            status = (db.get(ProcessingJob, ctx.job_id).stages or {}).get(stage, {})
    return status.get("status") == "done"


def _node_factory(ctx: StageContext):
    def make(stage: str):
        def node(state: MeetingState) -> dict:
            ctx.index = ctx.stages.index(stage)
            completed = list(state.get("completed_stages", []))
            if stage not in GATE_STAGES and _is_done(ctx, stage):
                jobs_repo.set_stage(ctx.job_id, stage, sync_meeting=False, status="done", skipped="checkpoint")
                return {"completed_stages": completed + [stage]}
            attempts = 1
            with session_scope() as db:
                job = db.get(ProcessingJob, ctx.job_id)
                attempts = int((job.stages or {}).get(stage, {}).get("attempts", 0)) + 1
            started = time.perf_counter()
            jobs_repo.set_stage(ctx.job_id, stage, status="running", started_at=jobs_repo.now().isoformat(),
                                attempts=attempts, error=None)
            ctx.progress(0.0, stage.replace("_", " ").capitalize())
            try:
                result = STAGE_FUNCS[stage](ctx) or {}
            except Halt as h:
                jobs_repo.set_stage(ctx.job_id, stage, status="waiting", duration_s=0)
                if ctx.meeting_id:
                    _meeting_update(ctx.meeting_id, status=h.status)
                return {"halted": True, "processing_status": h.status, "completed_stages": completed}
            except Exception as exc:
                jobs_repo.set_stage(ctx.job_id, stage, status="failed", error=f"{type(exc).__name__}: {exc}",
                                    duration_s=round(time.perf_counter() - started, 2))
                raise
            jobs_repo.set_stage(ctx.job_id, stage, status="done", finished_at=jobs_repo.now().isoformat(),
                                duration_s=round(time.perf_counter() - started, 2), result=result)
            return {"completed_stages": completed + [stage], "processing_status": stage}
        return node
    return make


def execute_job(job_id: str) -> None:
    with session_scope() as db:
        job = db.get(ProcessingJob, job_id)
        params = dict(job.params or {})
        stages = PIPELINES[params["pipeline"]]
        job.status, job.started_at, job.error = "running", jobs_repo.now(), None
        meeting_id, project_id = job.meeting_id, job.project_id
        if meeting_id:
            m = db.get(Meeting, meeting_id)
            forced = set(params.get("force_stages", [])) if not job.retry_of else set()
            m.stage_status = {k: v for k, v in (m.stage_status or {}).items() if k not in forced}
            m.status = "processing" if stages[0] == "media_validation" else "analysing"
            m.error = None
    ctx = StageContext(job_id=job_id, meeting_id=meeting_id, project_id=project_id, params=params, stages=stages)
    try:
        final = run_pipeline(stages, _node_factory(ctx), {"job_id": job_id, "meeting_id": meeting_id,
                                                          "project_id": project_id, "completed_stages": []})
        halted = bool(final.get("halted"))
        jobs_repo.update(job_id, status="halted" if halted else "succeeded", progress=1.0,
                         finished_at=jobs_repo.now(), current_stage=None,
                         message=final.get("processing_status") if halted else "Completed")
        if meeting_id and not halted:
            with session_scope() as db:
                m = db.get(Meeting, meeting_id)
                if params["pipeline"] == "audio":
                    m.status = "completed"
                elif m.status in {"processing", "analysing"}:
                    m.status = "transcribed"
    except Exception as exc:  # noqa: BLE001
        log.error("Job %s failed: %s\n%s", job_id, exc, traceback.format_exc())
        msg = f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"
        jobs_repo.update(job_id, status="failed", error=msg, finished_at=jobs_repo.now())
        if meeting_id:
            _meeting_update(meeting_id, status="failed", error=msg)


def submit(job_id: str) -> None:
    if get_settings().app.sync_jobs:
        execute_job(job_id)
    else:
        _executor.submit(execute_job, job_id)


def start_meeting_job(db, meeting: Meeting, pipeline: str, *, force: bool = False, **params) -> ProcessingJob:
    if jobs_repo.active_for_meeting(db, meeting.id):
        raise Conflict("A job is already running for this meeting", code="job_in_progress")
    stages = PIPELINES[pipeline]
    job = jobs_repo.create(db, pipeline, meeting_id=meeting.id, project_id=meeting.project_id,
                           params={"pipeline": pipeline, "stage_list": stages,
                                   "force_stages": stages if force else [], **params})
    meeting.status = "queued"
    return job


def start_roadmap_job(db, project_id: str) -> ProcessingJob:
    if jobs_repo.active_for_project(db, project_id, "roadmap"):
        raise Conflict("A roadmap is already being generated for this project", code="job_in_progress")
    job = jobs_repo.create(db, "roadmap", project_id=project_id,
                           params={"pipeline": "roadmap", "stage_list": PIPELINES["roadmap"]})
    job.params = {**job.params, "artifact_key": job.id}
    return job


def retry_job(db, job_id: str) -> ProcessingJob:
    old = db.get(ProcessingJob, job_id)
    if not old:
        from backend.core.errors import NotFound

        raise NotFound(f"Job {job_id} not found")
    if old.status not in {"failed"}:
        raise Conflict(f"Only failed jobs can be retried (this one is {old.status})")
    if old.meeting_id and jobs_repo.active_for_meeting(db, old.meeting_id):
        raise Conflict("A job is already running for this meeting", code="job_in_progress")
    done = {k: v for k, v in (old.stages or {}).items() if v.get("status") == "done"}
    return jobs_repo.create(db, old.job_type, meeting_id=old.meeting_id, project_id=old.project_id,
                            params=dict(old.params), retry_of=old.id, stages=done)


def recover_interrupted_jobs() -> int:
    """On startup, jobs that were running when the server stopped are marked failed so they can be retried."""
    with session_scope() as db:
        stale = list(db.scalars(select(ProcessingJob).where(ProcessingJob.status.in_(["queued", "running"]))))
        for job in stale:
            job.status, job.error, job.finished_at = "failed", "Interrupted by a server restart. Retry to resume.", jobs_repo.now()
            if job.meeting_id:
                m = db.get(Meeting, job.meeting_id)
                if m and m.status in {"queued", "processing", "analysing"}:
                    m.status, m.error = "failed", job.error
        return len(stale)
