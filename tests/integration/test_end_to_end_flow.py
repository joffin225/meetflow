"""End-to-end workflow with fake models (spec section 18): upload -> transcript -> correct -> minutes ->
approve actions -> roadmap -> modify tasks -> export. Also covers retries and the diarize-any-audio feature."""
from __future__ import annotations

import json

import pytest


def _upload(client, project_id, wav, **form):
    with open(wav, "rb") as fh:
        r = client.post("/meetings/upload", files={"file": ("standup.wav", fh, "audio/wav")},
                        data={"project_id": project_id, "meeting_date": "2026-11-23", **form})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def project(client):
    r = client.post("/projects", json={"name": "Survey Analysis", "description": "Test project"})
    assert r.status_code == 201, r.text
    return r.json()


def test_health(client):
    r = client.get("/system/health")
    assert r.status_code == 200
    assert r.json()["checks"]["ffmpeg"]["ok"]


def test_rejects_unsupported_file(client, project):
    r = client.post("/meetings/upload", files={"file": ("notes.txt", b"hello", "text/plain")},
                    data={"project_id": project["id"]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unsupported_format"


def test_rejects_corrupt_media(client, project):
    r = client.post("/meetings/upload", files={"file": ("broken.mp3", b"not really audio", "audio/mpeg")},
                    data={"project_id": project["id"]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_media"


def test_full_meeting_workflow(client, project, sample_wav):
    pid = project["id"]
    up = _upload(client, pid, sample_wav, title="Weekly sync")
    mid = up["meeting"]["id"]
    assert up["meeting"]["duration_s"] > 5

    # transcription halts at the human review gate
    status = client.get(f"/meetings/{mid}/status").json()
    assert status["meeting"]["status"] == "awaiting_transcript_review", status
    assert status["latest_job"]["status"] == "halted"

    t = client.get(f"/meetings/{mid}/transcript").json()
    assert t["version"]["kind"] == "original"
    assert {s["speaker_id"] for s in t["segments"]} == {"SPEAKER_01", "SPEAKER_02"}
    assert t["segments"][0]["segment_id"] == "SEG_001"

    # speaker mapping + a correction create new versions; the original is preserved
    r = client.put(f"/meetings/{mid}/speakers", json=[
        {"speaker_id": "SPEAKER_01", "participant_name": "Anita", "display_name": "Project Manager", "confirmed": True},
        {"speaker_id": "SPEAKER_02", "participant_name": "Joffin", "confirmed": True}])
    assert r.status_code == 200, r.text
    seg = t["segments"][1]
    r = client.put(f"/meetings/{mid}/transcript", json={"edits": [{"segment_id": seg["segment_id"],
                                                                   "text": seg["text"].replace("eighty", "80")}]})
    assert r.status_code == 200
    corrected = r.json()
    assert corrected["version"]["kind"] == "corrected"
    original = client.get(f"/meetings/{mid}/transcript", params={"version": "original"}).json()
    assert "eighty" in original["segments"][1]["text"]
    assert client.post(f"/meetings/{mid}/transcript/approve").json()["version"]["kind"] == "approved"

    # minutes + decisions + actions
    r = client.post(f"/meetings/{mid}/generate-minutes")
    assert r.status_code == 202, r.text
    job = client.get(f"/jobs/{r.json()['job_id']}").json()
    assert job["status"] == "halted", job
    minutes = client.get(f"/meetings/{mid}/minutes").json()
    assert minutes["content"]["executive_summary"]
    assert minutes["content"]["meeting_info"]["participants"] == ["Anita", "Joffin"]
    cats = {d["category"] for d in minutes["decisions"]}
    assert "decision" in cats and "proposal" in cats  # proposals are not promoted

    actions = client.get(f"/meetings/{mid}/actions").json()
    assert actions and all(a["status"] == "pending_approval" for a in actions)
    assert all(a["evidence"]["segment_ids"] for a in actions)  # 100% evidence traceability
    by_desc = {a["description"]: a for a in actions}
    cleaning = next(a for d, a in by_desc.items() if "data cleaning" in d)
    assert cleaning["owner_name"] == "Joffin" and cleaning["owner_status"] == "confirmed"
    assert cleaning["deadline_expression"] == "by next Wednesday"
    assert cleaning["deadline_status"] == "needs_confirmation"  # "next <weekday>" is ambiguous
    report = next(a for d, a in by_desc.items() if "validation report" in d)
    assert report["owner_name"] == "Priya" and report["owner_status"] == "proposed"  # asked, not accepted
    assert report["deadline_date"] == "2026-12-10"
    ev = client.get(f"/actions/{report['id']}/evidence").json()
    assert ev["segments"] and ev["segments"][0]["speaker_name"] == "Anita"

    # human approval: edit, approve, reject
    r = client.put(f"/actions/{cleaning['id']}", json={"deadline_date": "2026-12-02", "reason": "Confirmed in chat"})
    assert r.json()["deadline_status"] == "confirmed" and "ambiguous_deadline" not in r.json()["flags"]
    for a in actions:
        assert client.post(f"/actions/{a['id']}/approve").status_code == 200
    hist = client.get(f"/actions/{cleaning['id']}/history").json()
    assert [h["field"] for h in hist] == ["created", "deadline_date", "deadline_status", "status"]
    assert client.get(f"/meetings/{mid}").json()["status"] == "completed"

    # roadmap
    r = client.post("/roadmaps/generate", json={"project_id": pid})
    assert r.status_code == 202, r.text
    assert client.get(f"/jobs/{r.json()['job_id']}").json()["status"] == "succeeded"
    rm = client.get(f"/projects/{pid}/roadmap").json()
    ids = [t["task_id"] for ws in rm["content"]["workstreams"] for t in ws["tasks"]]
    assert sorted(ids) == sorted(a["id"] for a in actions)
    assert rm["content"]["recommended_tasks"][0]["category"] == "ai_recommended"
    kinds = {d["kind"] for d in rm["content"]["dependencies"]}
    assert "inferred" in kinds or "explicit" in kinds

    # human edit introducing a cycle is detected
    a1, a2 = ids[0], ids[1]
    r = client.put(f"/roadmaps/{rm['id']}", json={"dependencies": [
        {"task_id": a1, "depends_on": a2, "kind": "inferred"}, {"task_id": a2, "depends_on": a1, "kind": "inferred"}]})
    v = r.json()["validation"]
    assert not v["is_dag"] and any(i["type"] == "cycle" for i in v["issues"])
    assert r.json()["version"] == rm["version"] + 1

    # execution tracking
    assert client.put(f"/tasks/{a1}/status", json={"execution_status": "done"}).json()["execution_status"] == "done"
    prog = client.get(f"/projects/{pid}/progress").json()
    assert prog["by_execution_status"]["done"] == 1 and prog["approved_tasks"] == len(actions)

    # exports
    for artifact, fmt in [("minutes", "md"), ("minutes", "pdf"), ("minutes", "docx"), ("actions", "csv"),
                          ("transcript", "srt"), ("transcript", "vtt"), ("transcript", "txt"), ("transcript", "json")]:
        r = client.get(f"/meetings/{mid}/export", params={"artifact": artifact, "format": fmt})
        assert r.status_code == 200, (artifact, fmt, r.text)
        assert len(r.content) > 50
    assert "Anita" in client.get(f"/meetings/{mid}/export", params={"artifact": "transcript", "format": "txt"}).text
    for fmt in ("md", "csv", "pdf", "docx"):
        assert client.get(f"/projects/{pid}/export", params={"artifact": "roadmap", "format": fmt}).status_code == 200


def test_cross_meeting_update_links_existing_task(client, project, sample_wav, tmp_path, monkeypatch):
    """Meeting 2 revises a deadline from meeting 1: link + merge instead of duplicating (spec 7.3)."""
    script = [["A", "Data collection is delayed."],
              ["B", "I will complete the data cleaning by December 9."]]
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script))
    monkeypatch.setenv("MI_FAKE_SCRIPT", str(path))
    pid = project["id"]
    mid = _upload(client, pid, sample_wav, title="Follow-up", auto_continue="true")["meeting"]["id"]
    assert client.get(f"/meetings/{mid}").json()["status"] == "awaiting_action_approval"
    new = client.get(f"/meetings/{mid}/actions").json()[0]
    assert "possible_update_of_existing_task" in new["flags"]
    target = new["related_task_id"]
    assert new["proposed_changes"]["deadline_date"]["new"] == "2026-12-09"
    old_deadline = client.get(f"/actions/{target}").json()["deadline_date"]

    merged = client.post("/actions/merge", json={"target_id": target, "source_ids": [new["id"]]}).json()
    assert merged["deadline_date"] == "2026-12-09"
    hist = [h for h in client.get(f"/actions/{target}/history").json() if h["field"] == "deadline_date"]
    assert hist[-1]["old_value"] == old_deadline and hist[-1]["meeting_id"] == mid
    assert client.get(f"/actions/{new['id']}").json()["status"] == "merged"


def test_failed_stage_retry_skips_completed_stages(client, project, sample_wav, monkeypatch):
    from backend.services import summary_service

    mid = _upload(client, project["id"], sample_wav, title="Flaky")["meeting"]["id"]
    calls = {"n": 0}
    real = summary_service.generate_minutes

    def flaky(meeting_id, progress=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("LLM crashed")
        return real(meeting_id, progress)

    monkeypatch.setattr(summary_service, "generate_minutes", flaky)
    job_id = client.post(f"/meetings/{mid}/generate-minutes").json()["job_id"]
    job = client.get(f"/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["stages"]["summary_generation"]["status"] == "failed"
    assert job["stages"]["topic_segmentation"]["status"] == "done"

    retry = client.post(f"/jobs/{job_id}/retry").json()
    rjob = client.get(f"/jobs/{retry['job_id']}").json()
    assert rjob["status"] == "halted"
    assert rjob["stages"]["topic_segmentation"].get("skipped") == "checkpoint"
    assert rjob["stages"]["summary_generation"]["attempts"] >= 1
    # transcription stages were never re-run (only one original transcript version exists)
    versions = client.get(f"/meetings/{mid}/transcript").json()["versions"]
    assert [v["kind"] for v in versions].count("original") == 1


def test_diarize_any_audio(client, sample_wav):
    with open(sample_wav, "rb") as fh:
        r = client.post("/audio/transcribe", files={"file": ("podcast.wav", fh, "audio/wav")},
                        data={"title": "Podcast episode", "max_speakers": "4"})
    assert r.status_code == 201, r.text
    mid = r.json()["meeting"]["id"]
    m = client.get(f"/meetings/{mid}").json()
    assert m["kind"] == "audio" and m["status"] == "completed" and m["num_speakers"] == 2
    assert client.get("/audio").json()[0]["id"] == mid
    assert all(p["is_system"] is False for p in client.get("/projects").json())  # hidden from project lists
    client.put(f"/meetings/{mid}/speakers", json=[{"speaker_id": "SPEAKER_01", "participant_name": "Host"}])
    srt = client.get(f"/meetings/{mid}/export", params={"artifact": "transcript", "format": "srt"}).text
    assert "00:00:00,000 -->" in srt and "Host:" in srt


def test_external_llm_blocked_without_permission(client, project, sample_wav, monkeypatch):
    from backend.core.config import reload_settings

    mid = _upload(client, project["id"], sample_wav, title="Privacy")["meeting"]["id"]
    monkeypatch.setenv("MI_LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("MI_LLM_BASE_URL", "https://api.example.com/v1")
    reload_settings()
    try:
        job_id = client.post(f"/meetings/{mid}/generate-minutes").json()["job_id"]
        job = client.get(f"/jobs/{job_id}").json()
        assert job["status"] == "failed" and "not local" in job["error"]
    finally:
        monkeypatch.undo()
        reload_settings()


def test_confirming_a_speaker_names_their_tasks(client, sample_wav):
    project = client.post("/projects", json={"name": "Speaker naming"}).json()
    with open(sample_wav, "rb") as fh:
        r = client.post("/meetings/upload", files={"file": ("m.wav", fh, "audio/wav")},
                        data={"project_id": project["id"], "auto_continue": "true"})
    mid = r.json()["meeting"]["id"]
    actions = client.get(f"/meetings/{mid}/actions").json()
    labelled = [a for a in actions if a["owner_speaker_id"] and a["owner_name"] == a["owner_speaker_id"]]
    if not labelled:
        pytest.skip("fake LLM named every owner")
    spk = labelled[0]["owner_speaker_id"]
    client.put(f"/meetings/{mid}/speakers", json=[{"speaker_id": spk, "participant_name": "Asha", "confirmed": True}])
    after = {a["id"]: a for a in client.get(f"/meetings/{mid}/actions").json()}
    task = after[labelled[0]["id"]]
    assert task["owner_name"] == "Asha"
    assert "speaker_identity_unconfirmed" not in task["flags"]
    hist = client.get(f"/actions/{task['id']}/history").json()
    assert any(h["field"] == "owner_name" and h["new_value"] == "Asha" for h in hist)
