"""Benchmark the pipeline against human reference outputs (spec section 13).

Dataset layout (see benchmarks/datasets/README.md):
    benchmarks/datasets/<meeting_name>/
        audio.(wav|mp3|m4a|mp4…)
        reference.json        {"meeting_date": "2026-11-25", "condition": "clean|noisy", "language": "en",
                               "transcript": "...full reference text...",
                               "turns": [{"start": 0.0, "end": 4.2, "speaker": "Anita"}, ...],
                               "actions": [{"description", "owner", "deadline", "commitment_status"}],
                               "dependencies": [["TASK_B", "TASK_A"], ...]}   (optional)

Runs every meeting through the API (so the exact production pipeline is measured), then writes
benchmarks/results/<timestamp>.json, a per-condition breakdown, and (optionally) logs to MLflow.

    python scripts/evaluate.py --api http://127.0.0.1:8000 [--mlflow] [--model qwen3-vl:8b-instruct]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ai.evaluation import metrics  # noqa: E402

MEDIA = {".wav", ".mp3", ".m4a", ".flac", ".aac", ".ogg", ".mp4", ".mov", ".mkv"}


def wait(api: str, job_id: str, timeout: float = 7200) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        job = requests.get(f"{api}/jobs/{job_id}").json()
        if job["status"] not in {"queued", "running"}:
            return job
        time.sleep(3)
    raise TimeoutError(job_id)


def run_one(api: str, project_id: str, folder: Path) -> dict:
    ref = json.loads((folder / "reference.json").read_text())
    audio = next(p for p in folder.iterdir() if p.suffix.lower() in MEDIA)
    t0 = time.time()
    with audio.open("rb") as fh:
        up = requests.post(f"{api}/meetings/upload", files={"file": (audio.name, fh)},
                           data={"project_id": project_id, "title": folder.name, "auto_continue": "true",
                                 "meeting_date": ref.get("meeting_date", ""), "language": ref.get("language", "auto")}).json()
    mid = up["meeting"]["id"]
    job = wait(api, up["job_id"])
    elapsed = time.time() - t0
    meeting = requests.get(f"{api}/meetings/{mid}").json()
    tr = requests.get(f"{api}/meetings/{mid}/transcript", params={"version": "original"}).json()
    hyp_text = " ".join(s["text"] for s in tr["segments"])
    hyp_turns = [{"start": s["start_time"], "end": s["end_time"], "speaker": s["speaker_id"]} for s in tr["segments"]]
    actions = requests.get(f"{api}/meetings/{mid}/actions").json()
    pred = [{"description": a["description"], "owner": None if a["owner_name"] == "Unassigned" else a["owner_name"],
             "deadline": a["deadline_date"], "evidence": a["evidence"].get("segment_ids", []),
             "commitment_status": a["commitment_status"]} for a in actions]
    result = {
        "meeting": folder.name, "condition": ref.get("condition", "unspecified"), "language": ref.get("language"),
        "job_status": job["status"], "duration_s": meeting["duration_s"],
        "processing_s": round(elapsed, 1),
        "processing_s_per_audio_hour": round(elapsed / (meeting["duration_s"] / 3600), 1) if meeting["duration_s"] else None,
        "stage_seconds": {k: v.get("duration_s") for k, v in job["stages"].items()},
    }
    if ref.get("transcript"):
        result["wer"] = round(metrics.wer(ref["transcript"], hyp_text), 4)
        result["cer"] = round(metrics.cer(ref["transcript"], hyp_text), 4)
    if ref.get("turns"):
        result["der"] = metrics.der(ref["turns"], hyp_turns)
    if "actions" in ref:
        result["actions"] = metrics.action_metrics(ref["actions"], pred)
    return result


def summarise(results: list[dict]) -> dict:
    def avg(rows, key, sub=None):
        vals = [(r.get(sub) or {}).get(key) if sub else r.get(key) for r in rows]
        vals = [v for v in vals if isinstance(v, (int, float))]
        return round(sum(vals) / len(vals), 4) if vals else None

    groups: dict[str, list[dict]] = {}
    for r in results:
        groups.setdefault(f"{r['condition']}/{r.get('language')}", []).append(r)
    out = {}
    for name, rows in {"overall": results, **groups}.items():
        out[name] = {"n": len(rows), "wer": avg(rows, "wer"), "cer": avg(rows, "cer"), "der": avg(rows, "der"),
                     "action_precision": avg(rows, "precision", "actions"), "action_recall": avg(rows, "recall", "actions"),
                     "owner_accuracy": avg(rows, "owner_accuracy", "actions"),
                     "deadline_accuracy": avg(rows, "deadline_accuracy", "actions"),
                     "unsupported_commitment_rate": avg(rows, "unsupported_commitment_rate", "actions"),
                     "processing_s_per_audio_hour": avg(rows, "processing_s_per_audio_hour"),
                     "failures": sum(1 for r in rows if r["job_status"] == "failed")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--datasets", default=str(ROOT / "benchmarks/datasets"))
    ap.add_argument("--model", help="Temporarily switch the LLM model for this run")
    ap.add_argument("--mlflow", action="store_true")
    args = ap.parse_args()

    if args.model:
        requests.put(f"{args.api}/system/config", json={"llm": {"model": args.model}}).raise_for_status()
    cfg = requests.get(f"{args.api}/system/config").json()
    folders = sorted(p for p in Path(args.datasets).iterdir() if (p / "reference.json").exists())
    if not folders:
        sys.exit(f"No benchmark meetings found in {args.datasets} (see benchmarks/datasets/README.md)")
    project = requests.post(f"{args.api}/projects", json={"name": f"Benchmark {time.strftime('%Y-%m-%d %H:%M:%S')}"}).json()
    results = []
    for f in folders:
        print(f"-> {f.name}", flush=True)
        results.append(run_one(args.api, project["id"], f))
        print(json.dumps(results[-1], indent=1))
    summary = summarise(results)
    report = {"llm": cfg["llm"]["model"], "asr": cfg["asr"]["model"], "diarization": cfg["diarization"],
              "summary": summary, "meetings": results}
    out = ROOT / "benchmarks/results" / f"{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=2))
    print("\nSUMMARY (report every subgroup, not only the overall average)")
    print(json.dumps(summary, indent=2))
    print(f"Saved {out}")
    if args.mlflow:
        import mlflow

        with mlflow.start_run(run_name=f"{cfg['llm']['model']}|{cfg['asr']['model']}"):
            mlflow.log_params({"llm": cfg["llm"]["model"], "asr": cfg["asr"]["model"]})
            for k, v in summary["overall"].items():
                if isinstance(v, (int, float)):
                    mlflow.log_metric(k, v)
            mlflow.log_artifact(str(out))


if __name__ == "__main__":
    main()
