"""Create a synthetic multi-speaker recording with macOS text-to-speech voices.

Useful for a quick end-to-end test of transcription, diarization and extraction without a real recording.

    python scripts/make_sample_meeting.py samples/weekly_review.m4a              # 3-person project meeting
    python scripts/make_sample_meeting.py samples/interview.m4a --interview      # 2-person interview (any-audio test)
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = [
    ("Samantha", "Good morning everyone. This is our weekly review of the maternal health survey project. "
                 "Let's start with data collection."),
    ("Daniel", "Data collection is about eighty percent complete. We have finished four districts, but the Pune "
               "district is delayed because the field vendor is short of staff."),
    ("Samantha", "Okay. So we agree that data collection must be finished by December fifth. Daniel, can you "
                 "confirm the vendor can do that?"),
    ("Daniel", "Yes. I will call the vendor today and I will finish data collection by December fifth."),
    ("Rishi", "Once the data is in, I will complete the data cleaning by December twelfth. I need the full dataset "
              "before I can start."),
    ("Samantha", "Good. Rishi, after cleaning, can you also prepare the validation report by December eighteenth?"),
    ("Rishi", "Sure, I can do the validation report by the eighteenth."),
    ("Daniel", "Maybe we should also build a dashboard for the district officers. I'm not sure we have the budget "
               "though."),
    ("Samantha", "Let's not decide on the dashboard today. We will discuss it with the funder next month. The main "
                 "risk is that the vendor delay pushes everything back."),
]

INTERVIEW = [
    ("Karen", "Welcome back to the show. Today I'm talking to a field researcher about running surveys in rural "
              "districts. Thanks for joining me."),
    ("Rishi", "Thank you for having me. It's a topic I care about a lot."),
    ("Karen", "What is the hardest part of collecting good data in the field?"),
    ("Rishi", "Honestly, it is people, not technology. You need enumerators who are trusted by the community, "
              "and you need to train them well before the first interview."),
    ("Karen", "And how do you check the quality once the data comes in?"),
    ("Rishi", "We run back checks on about ten percent of households, and we look at interview length. If an "
              "interview took four minutes, something went wrong."),
    ("Karen", "That's a great rule of thumb. Thank you so much for your time."),
]


def main(out: str, script: list[tuple[str, str]] = SCRIPT) -> None:
    out_path = Path(out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        silence = t / "silence.aiff"
        subprocess.run(["say", "-v", "Samantha", "-o", str(silence), "[[slnc 700]]"], check=True)
        lines = []
        for i, (voice, text) in enumerate(script):
            part = t / f"{i:02d}.aiff"
            subprocess.run(["say", "-v", voice, "-o", str(part), text], check=True)
            lines += [f"file '{part}'", f"file '{silence}'"]
        (t / "list.txt").write_text("\n".join(lines))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(t / "list.txt"),
                        "-ac", "1", "-ar", "16000", str(out_path)], check=True)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    interview = "--interview" in sys.argv
    main(args[0] if args else f"samples/{'interview' if interview else 'weekly_review'}.m4a",
         INTERVIEW if interview else SCRIPT)
