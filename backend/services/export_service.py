"""Exports: one neutral document model rendered to Markdown, DOCX, PDF and CSV; plus SRT/VTT/TXT/JSON transcripts."""
from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.core.errors import NotFound, ValidationFailed
from backend.repositories import transcripts as trepo
from backend.services.roadmap_service import latest as latest_roadmap
from backend.services.transcript_service import fmt_ts
from database.models import ActionItem, Meeting, MeetingDecision, MeetingSummary, Project

MEDIA_TYPES = {
    "md": "text/markdown", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf", "csv": "text/csv", "json": "application/json", "txt": "text/plain",
    "srt": "application/x-subrip", "vtt": "text/vtt",
}


@dataclass
class Doc:
    title: str
    blocks: list[tuple] = field(default_factory=list)
    table: tuple[list[str], list[list]] | None = None  # main table, used for CSV

    def h(self, level: int, text: str):
        self.blocks.append(("h", level, text))

    def p(self, text: str):
        if text:
            self.blocks.append(("p", text))

    def bullets(self, items: list[str]):
        items = [i for i in items if i]
        if items:
            self.blocks.append(("ul", items))

    def tbl(self, headers: list[str], rows: list[list], main: bool = False):
        if rows:
            self.blocks.append(("table", headers, rows))
            if main:
                self.table = (headers, rows)


# ---------------------------------------------------------------- builders
def _speaker_names(db: Session, meeting_id: str) -> dict[str, str | None]:
    return trepo.speaker_names(db, meeting_id)[0]


def _segs_label(ids: list[str]) -> str:
    return f" [{', '.join(ids)}]" if ids else ""


def minutes_doc(db: Session, meeting_id: str) -> Doc:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise NotFound(f"Meeting {meeting_id} not found")
    summary = db.scalars(select(MeetingSummary).where(MeetingSummary.meeting_id == meeting_id)
                         .order_by(MeetingSummary.version.desc())).first()
    if not summary:
        raise NotFound("No minutes generated yet", code="minutes_not_found")
    c = summary.content
    info = c.get("meeting_info", {})
    doc = Doc(title=f"Minutes: {meeting.title}")
    doc.h(1, f"Meeting minutes: {meeting.title}")
    doc.tbl(["Field", "Value"], [["Date", info.get("date")], ["Project", info.get("project")],
                                 ["Participants", ", ".join(info.get("participants", []))],
                                 ["Duration (min)", info.get("duration_minutes")],
                                 ["Minutes version", f"v{summary.version} ({'edited by a person' if summary.created_by == 'user' else 'AI-generated, review before sharing'})"]])
    doc.h(2, "Executive summary")
    doc.p(c.get("executive_summary", ""))
    if c.get("objectives"):
        doc.h(2, "Objectives")
        doc.bullets(c["objectives"])
    if c.get("discussion_topics"):
        doc.h(2, "Discussion points")
        for t in c["discussion_topics"]:
            doc.h(3, t.get("topic", ""))
            doc.p(t.get("summary", "") + _segs_label(t.get("source_segments", [])))
    decisions = list(db.scalars(select(MeetingDecision).where(MeetingDecision.meeting_id == meeting_id,
                                                              MeetingDecision.status != "rejected")))
    real = [d for d in decisions if d.category == "decision"]
    props = [d for d in decisions if d.category == "proposal"]
    doc.h(2, "Decisions")
    if real:
        doc.tbl(["Decision", "Decided by", "Status", "Evidence"],
                [[d.description, d.decided_by or "-", d.status, ", ".join(d.evidence.get("segment_ids", []))] for d in real])
    else:
        doc.p("No explicit decisions were recorded.")
    if props:
        doc.h(2, "Proposals (not agreed)")
        doc.bullets([f"{d.description}{_segs_label(d.evidence.get('segment_ids', []))}" for d in props])
    actions = list(db.scalars(select(ActionItem).where(ActionItem.meeting_id == meeting_id,
                                                       ActionItem.status.in_(["approved", "pending_approval"]))))
    doc.h(2, "Action items")
    if actions:
        doc.tbl(["Task", "Owner", "Deadline", "Priority", "Status"],
                [[a.description, a.owner_name, _deadline(a), a.priority,
                  "approved" if a.status == "approved" else "pending approval"] for a in actions], main=True)
    else:
        doc.p("No action items.")
    if c.get("key_outcomes"):
        doc.h(2, "Key outcomes")
        doc.bullets(c["key_outcomes"])
    if c.get("risks"):
        doc.h(2, "Risks and blockers")
        doc.tbl(["Issue", "Impact", "Mitigation"],
                [[r.get("issue"), r.get("impact") or "-", r.get("mitigation") or "Not discussed"] for r in c["risks"]])
    if c.get("open_questions") or c.get("unresolved_issues"):
        doc.h(2, "Open questions and unresolved issues")
        doc.bullets([f"{q.get('question')} (owner: {q.get('responsible') or 'unknown'})" for q in c.get("open_questions", [])]
                    + c.get("unresolved_issues", []))
    if c.get("important_observations"):
        doc.h(2, "Observations")
        doc.bullets(c["important_observations"])
    return doc


def _deadline(a: ActionItem) -> str:
    if a.deadline_date:
        s = a.deadline_date.isoformat()
        if a.deadline_expression:
            s += f' ("{a.deadline_expression}")'
        if a.deadline_status == "needs_confirmation":
            s += " - confirm"
        return s
    return a.deadline_expression or "-"


def actions_doc(db: Session, *, meeting_id: str | None = None, project_id: str | None = None) -> Doc:
    q = select(ActionItem)
    if meeting_id:
        q = q.where(ActionItem.meeting_id == meeting_id)
    if project_id:
        q = q.where(ActionItem.project_id == project_id)
    items = list(db.scalars(q.order_by(ActionItem.created_at)))
    doc = Doc(title="Action items")
    doc.h(1, "Action items")
    doc.tbl(["Task ID", "Description", "Owner", "Owner status", "Deadline", "Deadline status", "Priority",
             "Approval", "Progress", "Commitment", "Evidence segments", "Confidence", "Flags", "Meeting"],
            [[a.id, a.description, a.owner_name, a.owner_status, a.deadline_date.isoformat() if a.deadline_date else "",
              a.deadline_status, a.priority, a.status, a.execution_status, a.commitment_status,
              " ".join(a.evidence.get("segment_ids", [])), a.confidence if a.confidence is not None else "",
              "; ".join(a.flags or []), a.meeting_id] for a in items], main=True)
    if not items:
        doc.p("No action items.")
    return doc


def transcript_doc(db: Session, meeting_id: str, which: str = "working") -> Doc:
    meeting = db.get(Meeting, meeting_id)
    if not meeting:
        raise NotFound(f"Meeting {meeting_id} not found")
    version = trepo.get_version(db, meeting_id, which)
    names = _speaker_names(db, meeting_id)
    segs = trepo.segment_dicts(version)
    doc = Doc(title=f"Transcript: {meeting.title}")
    doc.h(1, f"Transcript: {meeting.title}")
    doc.p(f"Version {version.version} ({version.kind}). Language: {version.language or 'unknown'}. "
          f"Speech model: {version.asr_model or '-'}. Speaker model: {version.diarization_model or 'none'}.")
    doc.tbl(["Segment", "Start", "End", "Speaker", "Text"],
            [[s["segment_id"], fmt_ts(s["start_time"]), fmt_ts(s["end_time"]),
              names.get(s["speaker_id"]) or s["speaker_id"], s["text"]] for s in segs], main=True)
    return doc


def roadmap_doc(db: Session, project_id: str) -> Doc:
    project = db.get(Project, project_id)
    if not project:
        raise NotFound(f"Project {project_id} not found")
    rm = latest_roadmap(db, project_id)
    if not rm:
        raise NotFound("No roadmap generated yet", code="roadmap_not_found")
    c, v = rm.content, rm.validation
    doc = Doc(title=f"Roadmap: {project.name}")
    doc.h(1, f"Execution roadmap: {project.name}")
    doc.p(f"Version {rm.version}, status: {rm.validation_status}. {v.get('error_count', 0)} error(s), "
          f"{v.get('warning_count', 0)} warning(s).")
    rows = []
    for ws in c.get("workstreams", []):
        doc.h(2, f"Workstream: {ws['name']}")
        if ws.get("description"):
            doc.p(ws["description"])
        wrows = []
        for t in ws["tasks"]:
            deps = ", ".join(f"{d['task_id']} ({d['kind']})" for d in t.get("dependencies", []))
            row = [t["sequence"], t["task_id"], t["description"], t["owner"], t.get("start_date") or "",
                   t.get("end_date") or "", "estimated" if t.get("schedule_estimated") else "agreed deadline",
                   deps or "-", "yes" if t.get("milestone") else ""]
            wrows.append(row)
            rows.append([ws["name"], *row])
        doc.tbl(["Seq", "Task", "Description", "Owner", "Start", "End", "Dates", "Depends on", "Milestone"], wrows)
    doc.table = (["Workstream", "Seq", "Task", "Description", "Owner", "Start", "End", "Dates", "Depends on", "Milestone"], rows)
    if c.get("milestones"):
        doc.h(2, "Milestones (AI suggestion, not a meeting decision)")
        doc.bullets([f"{m['name']}: when {m['task_id']} is done. {m.get('rationale') or ''}" for m in c["milestones"]])
    if c.get("recommended_tasks"):
        doc.h(2, "Recommended additional tasks (AI suggestion, not a meeting decision)")
        doc.bullets([f"{r['description']} ({r.get('rationale') or ''})" for r in c["recommended_tasks"]])
    if v.get("issues"):
        doc.h(2, "Validation issues")
        doc.tbl(["Severity", "Type", "Message"], [[i["severity"], i["type"], i["message"]] for i in v["issues"]])
    return doc


# ---------------------------------------------------------------- renderers
def to_markdown(doc: Doc) -> str:
    out: list[str] = []
    for b in doc.blocks:
        if b[0] == "h":
            out.append(f"{'#' * b[1]} {b[2]}\n")
        elif b[0] == "p":
            out.append(f"{b[1]}\n")
        elif b[0] == "ul":
            out.append("\n".join(f"- {i}" for i in b[1]) + "\n")
        elif b[0] == "table":
            headers, rows = b[1], b[2]
            cell = lambda v: str("" if v is None else v).replace("|", "\\|").replace("\n", " ")  # noqa: E731
            out.append("| " + " | ".join(headers) + " |\n|" + "---|" * len(headers))
            out.extend("| " + " | ".join(cell(v) for v in r) + " |" for r in rows)
            out.append("")
    return "\n".join(out)


def to_csv(doc: Doc) -> str:
    if not doc.table:
        raise ValidationFailed("This export has no table to write as CSV")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(doc.table[0])
    w.writerows(doc.table[1])
    return buf.getvalue()


def to_docx(doc: Doc) -> bytes:
    try:
        from docx import Document
    except ImportError as exc:
        raise ValidationFailed("DOCX export needs python-docx: pip install python-docx", code="missing_dependency") from exc
    d = Document()
    for b in doc.blocks:
        if b[0] == "h":
            d.add_heading(b[2], level=min(b[1], 4))
        elif b[0] == "p":
            d.add_paragraph(b[1])
        elif b[0] == "ul":
            for i in b[1]:
                d.add_paragraph(str(i), style="List Bullet")
        elif b[0] == "table":
            headers, rows = b[1], b[2]
            t = d.add_table(rows=1, cols=len(headers))
            t.style = "Light Grid Accent 1"
            for i, h in enumerate(headers):
                t.rows[0].cells[i].text = str(h)
            for r in rows:
                cells = t.add_row().cells
                for i, v in enumerate(r):
                    cells[i].text = "" if v is None else str(v)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def to_pdf(doc: Doc) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    small = styles["BodyText"].clone("small", fontSize=8, leading=10)
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=landscape(A4), title=doc.title, leftMargin=36, rightMargin=36)
    flow = []
    for b in doc.blocks:
        if b[0] == "h":
            flow.append(Paragraph(escape(b[2]), styles[{1: "Title", 2: "Heading2"}.get(b[1], "Heading3")]))
        elif b[0] == "p":
            flow.append(Paragraph(escape(b[1]), styles["BodyText"]))
            flow.append(Spacer(1, 4))
        elif b[0] == "ul":
            flow.append(ListFlowable([ListItem(Paragraph(escape(str(i)), styles["BodyText"])) for i in b[1]],
                                     bulletType="bullet"))
        elif b[0] == "table":
            headers, rows = b[1], b[2]
            data = [[Paragraph(f"<b>{escape(str(h))}</b>", small) for h in headers]]
            data += [[Paragraph(escape("" if v is None else str(v)), small) for v in r] for r in rows]
            width = pdf.width / len(headers)
            col_widths = [width] * len(headers)
            if "Text" in headers or "Description" in headers or "Decision" in headers:
                key = next(h for h in ("Text", "Description", "Decision") if h in headers)
                idx = headers.index(key)
                rest = (pdf.width * 0.45) / max(len(headers) - 1, 1)
                col_widths = [rest] * len(headers)
                col_widths[idx] = pdf.width * 0.55
            t = Table(data, colWidths=col_widths, repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF7")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            flow.extend([t, Spacer(1, 8)])
    pdf.build(flow)
    return buf.getvalue()


def render(doc: Doc, fmt: str) -> bytes:
    if fmt == "md":
        return to_markdown(doc).encode()
    if fmt == "csv":
        return to_csv(doc).encode()
    if fmt == "docx":
        return to_docx(doc)
    if fmt == "pdf":
        return to_pdf(doc)
    raise ValidationFailed(f"Unsupported export format '{fmt}'")


# ---------------------------------------------------------------- transcript-specific formats
def _srt_ts(t: float, sep: str = ",") -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{(ms % 3600000) // 60000:02d}:{(ms % 60000) // 1000:02d}{sep}{ms % 1000:03d}"


def transcript_text_format(db: Session, meeting_id: str, fmt: str, which: str = "working") -> bytes:
    version = trepo.get_version(db, meeting_id, which)
    names = _speaker_names(db, meeting_id)
    segs = trepo.segment_dicts(version)
    label = lambda s: names.get(s["speaker_id"]) or s["speaker_id"]  # noqa: E731
    if fmt == "txt":
        lines, prev = [], None
        for s in segs:
            spk = label(s)
            if spk != prev:
                lines.append(f"\n[{fmt_ts(s['start_time'])}] {spk}:")
                prev = spk
            lines.append(s["text"])
        return "\n".join(lines).strip().encode()
    if fmt == "srt":
        return "\n".join(f"{i}\n{_srt_ts(s['start_time'])} --> {_srt_ts(s['end_time'])}\n{label(s)}: {s['text']}\n"
                         for i, s in enumerate(segs, 1)).encode()
    if fmt == "vtt":
        body = "\n".join(f"{_srt_ts(s['start_time'], '.')} --> {_srt_ts(s['end_time'], '.')}\n<v {label(s)}>{s['text']}\n"
                         for s in segs)
        return ("WEBVTT\n\n" + body).encode()
    if fmt == "json":
        return json.dumps({"meeting_id": meeting_id, "version": version.version, "kind": version.kind,
                           "language": version.language, "speakers": names, "segments": segs},
                          ensure_ascii=False, indent=2).encode()
    raise ValidationFailed(f"Unsupported transcript format '{fmt}'")
