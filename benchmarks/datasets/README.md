# Benchmark dataset

Put one folder per meeting here. Recordings are git-ignored. Keep them private.

```
benchmarks/datasets/
  2026-11-25_weekly_review/
    audio.m4a
    reference.json
```

`reference.json` (human-verified; fields you don't have can be left out):

```json
{
  "meeting_date": "2026-11-25",
  "condition": "clean",          // clean | noisy | far-field | phone ...  (results are reported per condition)
  "language": "en",
  "transcript": "Good morning everyone. This is our weekly review ...",
  "turns": [{"start": 0.0, "end": 6.1, "speaker": "Anita"}, {"start": 6.8, "end": 14.0, "speaker": "Ravi"}],
  "actions": [
    {"description": "Finish data collection", "owner": "Ravi", "deadline": "2026-12-05", "commitment_status": "accepted"},
    {"description": "Prepare the validation report", "owner": "Priya", "deadline": "2026-12-18", "commitment_status": "accepted"}
  ]
}
```

Aim for 30–50 meetings covering project meetings, brainstorming, research meetings, progress reviews,
client meetings, many speakers, noisy audio and multilingual audio (spec 13.6). Have two people annotate
a subset independently.

Public corpora for additional testing: AMI Meeting Corpus, ICSI Meeting Corpus, QMSum (check each licence).

Run:

```bash
python scripts/evaluate.py --api http://127.0.0.1:8000
python scripts/evaluate.py --model qwen3-vl:8b-instruct     # compare another LLM
python scripts/evaluate.py --mlflow                          # also log to MLflow (pip install -r requirements-eval.txt)
```
