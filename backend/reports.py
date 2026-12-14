"""Evidence Gap Reports: an immutable snapshot of a case's evidence and extracted information.

The snapshot is stored as JSON under REPORT_DIR and recorded in the `analysis_reports` table. The HTML view
and download are rendered from that snapshot, so an old report always shows exactly what was true when it was
generated, even if the evidence is later re-processed or corrected.
"""
import html
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .models import (AnalysisReport, AudioTranscription, Case, ContradictionResult, EvidenceFile,
                     ExtractedFact, ImageObservation, LogicalGap, MissingInformation, ModelVersion, User)

SCHEMA_VERSION = 2
FINDINGS_AVAILABLE = True  # cross-referencing (Phase 6) and gap analysis (Phase 7) exist
FACT_ORDER = ["person", "date", "time", "location", "object", "event", "statement", "description"]
FACT_LABELS = {"person": "Person", "date": "Date", "time": "Time", "location": "Location", "object": "Object",
               "event": "Event", "statement": "Statement", "description": "Description"}
CATEGORY_LABELS = {"text": "Document", "audio": "Audio recording", "image": "Image"}
DISCLAIMER = ("This report contains AI-assisted observations. It does not establish what is true, and it does not "
              "decide which piece of evidence is correct. Every item must be verified against the original evidence "
              "by a qualified person before it is relied on.")


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _clock(seconds: float) -> str:
    s = int(max(seconds, 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def build_snapshot(db: Session, case: Case, user: User) -> dict:
    evidence = db.scalars(select(EvidenceFile).where(EvidenceFile.case_id == case.id)
                          .order_by(EvidenceFile.uploaded_at)).all()
    ids = [e.id for e in evidence]
    facts_by, trans_by, obs_by = {}, {}, {}
    if ids:
        for f in db.scalars(select(ExtractedFact).where(ExtractedFact.evidence_id.in_(ids))
                            .order_by(ExtractedFact.created_at)):
            facts_by.setdefault(f.evidence_id, []).append({
                "fact_type": f.fact_type, "value": f.value, "statement": f.statement,
                "source_ref": f.source_ref, "is_visual_observation": f.is_visual_observation,
                "confidence": f.confidence})
        for t in db.scalars(select(AudioTranscription).where(AudioTranscription.evidence_id.in_(ids))):
            trans_by[t.evidence_id] = {"model_name": t.model_name, "segments": t.segments}
        for o in db.scalars(select(ImageObservation).where(ImageObservation.evidence_id.in_(ids))
                            .order_by(ImageObservation.created_at)):
            obs_by.setdefault(o.evidence_id, []).append({
                "kind": o.kind, "label": o.label, "text": o.text, "confidence": o.confidence,
                "bbox": o.bbox, "model_name": o.model_name})

    items, counts, fact_counts = [], {"text": 0, "audio": 0, "image": 0}, {}
    for e in evidence:
        counts[e.category] += 1
        facts = facts_by.get(e.id, [])
        for f in facts:
            fact_counts[f["fact_type"]] = fact_counts.get(f["fact_type"], 0) + 1
        items.append({
            "id": e.id, "filename": e.original_filename, "category": e.category, "size_bytes": e.size_bytes,
            "sha256": e.sha256, "uploaded_at": _iso(e.uploaded_at), "status": e.processing_status,
            "note": e.processing_error, "facts": facts, "transcription": trans_by.get(e.id),
            "observations": obs_by.get(e.id, [])})

    findings = {"available": FINDINGS_AVAILABLE, "contradictions": [], "missing_information": [],
                "logical_gaps": [], "analysis_run": {"cross_reference": False, "gap_analysis": False},
                "model_versions": []}
    if FINDINGS_AVAILABLE:
        versions = {v.id: v.version for v in db.scalars(select(ModelVersion))}
        results = list(db.scalars(select(ContradictionResult).where(ContradictionResult.case_id == case.id)))
        missing = list(db.scalars(select(MissingInformation).where(MissingInformation.case_id == case.id)))
        gaps = list(db.scalars(select(LogicalGap).where(LogicalGap.case_id == case.id)))
        findings["analysis_run"] = {"cross_reference": bool(results),
                                    "gap_analysis": bool(missing or gaps)}
        live = [r for r in results if not r.is_stale]
        findings["contradictions"] = [
            {"category": r.category, "statement_a": r.statement_a, "statement_b": r.statement_b,
             "source_a": r.source_a, "source_b": r.source_b, "label": r.predicted_label,
             "confidence": r.confidence, "explanation": r.explanation, "review_status": r.review_status,
             "reviewer_note": r.reviewer_note, "model_version": versions.get(r.model_version_id)}
            for r in live]
        findings["model_versions"] = sorted({versions.get(r.model_version_id) for r in live
                                             if versions.get(r.model_version_id)})
        findings["missing_information"] = [
            {"category": r.category, "explanation": r.explanation, "source_ref": r.source_ref,
             "suggested_question": r.suggested_question, "review_status": r.review_status,
             "reviewer_note": r.reviewer_note} for r in missing if not r.is_stale]
        findings["logical_gaps"] = [
            {"gap_type": r.gap_type, "description": r.description, "related": r.related_statements,
             "reasoning": r.reasoning, "review_status": r.review_status, "reviewer_note": r.reviewer_note}
            for r in gaps if not r.is_stale]

    return {
        "schema": SCHEMA_VERSION,
        "title": "Evidence Gap Report",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": {"name": user.full_name, "email": user.email},
        "case": {"title": case.title, "reference_number": case.reference_number,
                 "description": case.description,
                 "incident_date": case.incident_date.isoformat() if case.incident_date else None},
        "summary": {"total_evidence": len(evidence), "documents": counts["text"], "audio": counts["audio"],
                    "images": counts["image"],
                    "processed": sum(1 for e in evidence if e.processing_status == "processed"),
                    "facts_total": sum(fact_counts.values()), "facts_by_type": fact_counts},
        "evidence": items,
        "findings": findings,
        "disclaimer": DISCLAIMER,
    }


def write_snapshot(report_id: str, case_id: str, snapshot: dict) -> str:
    """Save the snapshot atomically; returns the path relative to REPORT_DIR."""
    case_dir = config.REPORT_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    final = case_dir / f"{report_id}.json"
    tmp = case_dir / f".{uuid.uuid4().hex}.part"
    try:
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, final)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return f"{case_id}/{final.name}"


def snapshot_path(report: AnalysisReport) -> Path:
    root = config.REPORT_DIR.resolve()
    path = (root / report.file_path).resolve()
    if not path.is_relative_to(root):
        raise FileNotFoundError("Report path is outside the report folder.")
    return path


def read_snapshot(report: AnalysisReport) -> dict:
    return json.loads(snapshot_path(report).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- HTML rendering ----
_CSS = """
:root{--navy:#0f2747;--blue:#2f6fed;--muted:#64748b;--line:#e1e8f2;--soft:#f4f8fd}
*{box-sizing:border-box}
body{font-family:'Segoe UI',system-ui,-apple-system,sans-serif;color:#1c2b40;margin:0;padding:32px;background:#fff;line-height:1.5;font-size:14px}
.wrap{max-width:980px;margin:0 auto}
h1{font-size:24px;color:var(--navy);margin:0 0 4px}
h2{font-size:17px;color:var(--navy);margin:30px 0 10px;padding-bottom:6px;border-bottom:2px solid var(--line)}
h3{font-size:14.5px;color:var(--navy);margin:22px 0 8px}
.sub{color:var(--muted);margin:0 0 18px}
.notice{background:#fff7e6;border:1px solid #f2d79b;border-radius:8px;padding:12px 14px;margin:14px 0;color:#6b4b00}
table{width:100%;border-collapse:collapse;margin:8px 0 4px}
th{background:var(--soft);text-align:left;font-size:11.5px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);padding:8px 10px;border-bottom:1px solid var(--line)}
td{padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top;word-break:break-word}
.kv td:first-child{width:200px;color:var(--muted)}
.tiles{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.tile{flex:1 1 130px;border:1px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--soft)}
.tile b{display:block;font-size:20px;color:var(--navy)}
.tile span{font-size:12px;color:var(--muted)}
.tag{display:inline-block;padding:1px 8px;border-radius:6px;font-size:11.5px;font-weight:600;background:#eef3fb;color:var(--navy)}
.obs{font-size:11px;background:#fff4d6;color:#8a5a00;border-radius:6px;padding:1px 6px;margin-left:4px;white-space:nowrap}
.small{font-size:12px;color:var(--muted)}
.mono{font-family:Consolas,monospace;font-size:11.5px}
.evid{border:1px solid var(--line);border-radius:10px;padding:4px 16px 12px;margin:16px 0;break-inside:avoid-page}
.foot{margin-top:34px;padding-top:12px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
@media print{body{padding:0}.evid{break-inside:auto}}
"""


def _dt(value: str | None) -> str:
    if not value:
        return ""
    try:
        d = datetime.fromisoformat(value)
    except ValueError:
        return value
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 ** 2:.1f} MB"


def render_html(snap: dict, report_id: str) -> str:
    e = html.escape
    case, summ = snap["case"], snap["summary"]
    out = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
           f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>Evidence Gap Report - {e(case['title'])}</title><style>{_CSS}</style></head><body><div class='wrap'>"]
    out.append(f"<h1>{e(snap['title'])}</h1>")
    out.append(f"<p class='sub'>{e(case['title'])} &middot; Ref {e(case['reference_number'])}</p>")
    out.append(f"<div class='notice'><b>AI-assisted observations - human verification required.</b> "
               f"{e(snap['disclaimer'])}</div>")

    out.append("<h2>Case information</h2><table class='kv'>")
    rows = [("Case title", case["title"]), ("Reference number", case["reference_number"]),
            ("Incident date", case["incident_date"] or "Not recorded"),
            ("Description", case["description"] or "Not provided"),
            ("Report generated", _dt(snap["generated_at"])),
            ("Generated by", f"{snap['generated_by']['name']} ({snap['generated_by']['email']})"),
            ("Report ID", report_id)]
    for k, v in rows:
        out.append(f"<tr><td>{e(k)}</td><td>{e(str(v))}</td></tr>")
    out.append("</table>")

    out.append("<h2>Evidence summary</h2><div class='tiles'>")
    for label, value in (("Documents", summ["documents"]), ("Audio recordings", summ["audio"]),
                         ("Images", summ["images"]), ("Processed", f"{summ['processed']} of {summ['total_evidence']}"),
                         ("Extracted facts", summ["facts_total"])):
        out.append(f"<div class='tile'><b>{e(str(value))}</b><span>{e(label)}</span></div>")
    out.append("</div>")

    out.append("<h2>Evidence register</h2><table><tr><th>File</th><th>Type</th><th>Size</th><th>Uploaded</th>"
               "<th>Status</th><th>SHA-256</th></tr>")
    for ev in snap["evidence"]:
        out.append(f"<tr><td>{e(ev['filename'])}</td><td>{e(CATEGORY_LABELS.get(ev['category'], ev['category']))}</td>"
                   f"<td>{e(_size(ev['size_bytes']))}</td><td>{e(_dt(ev['uploaded_at']))}</td>"
                   f"<td>{e(ev['status'])}</td><td class='mono'>{e(ev['sha256'])}</td></tr>")
    out.append("</table>")

    out.append("<h2>Contradictions, missing information and logical gaps</h2>")
    findings = snap["findings"]
    if not findings["available"]:
        out.append("<p>This report was generated before cross-referencing and gap analysis existed, so it lists no "
                   "findings of those kinds. It records the evidence and the information extracted from it.</p>")
    else:
        out.append(_render_findings(findings))

    out.append("<h2>Extracted information by evidence file</h2>")
    for ev in snap["evidence"]:
        out.append(_render_evidence(ev))

    out.append(f"<div class='foot'>Evidence Gap Report &middot; {e(_dt(snap['generated_at']))} &middot; "
               f"Report ID {e(report_id)}<br>{e(snap['disclaimer'])}</div></div></body></html>")
    return "".join(out)


def _render_findings(f: dict) -> str:
    e = html.escape
    run = f.get("analysis_run", {"cross_reference": True, "gap_analysis": True})
    out = []
    contra = [c for c in f["contradictions"] if c["label"] == "contradiction"]
    other = [c for c in f["contradictions"] if c["label"] != "contradiction"]
    versions = ", ".join(f.get("model_versions") or [])
    out.append("<h3>Possible contradictions</h3>")
    if not run["cross_reference"]:
        out.append("<p>Cross-referencing has not been run for this case.</p>")
    else:
        out.append(f"<p class='small'>Classifier version: {e(versions or 'not recorded')}. Scores are model outputs, "
                   f"not calibrated probabilities. {len(other)} further pair(s) were labelled consistent or neutral.</p>")
        if contra:
            out.append("<table><tr><th>Category</th><th>Statement A</th><th>Statement B</th>"
                       "<th>Model output</th><th>Reviewer</th></tr>")
            for c in contra:
                conf = f" ({c['confidence']:.2f})" if c.get("confidence") is not None else ""
                note = f"<div class='small'>{e(c['reviewer_note'])}</div>" if c.get("reviewer_note") else ""
                out.append(f"<tr><td>{e(c['category'])}</td><td>{e(c['statement_a'])}<div class='small'>{e(c['source_a'])}</div></td>"
                           f"<td>{e(c['statement_b'])}<div class='small'>{e(c['source_b'])}</div></td>"
                           f"<td>{e(c['label'])}{e(conf)}</td><td>{e(c['review_status'])}{note}</td></tr>")
            out.append("</table>")
        else:
            out.append("<p>No pair was labelled as a possible contradiction.</p>")
    out.append("<h3>Missing information</h3>")
    if not run["gap_analysis"]:
        out.append("<p>Gap analysis has not been run for this case.</p>")
    elif f["missing_information"]:
        out.append("<table><tr><th>Category</th><th>Explanation</th><th>Suggested question</th><th>Reviewer</th></tr>")
        for m in f["missing_information"]:
            out.append(f"<tr><td>{e(m['category'])}</td><td>{e(m['explanation'])}<div class='small'>{e(m.get('source_ref') or '')}</div></td>"
                       f"<td>{e(m['suggested_question'])}</td><td>{e(m.get('review_status', ''))}</td></tr>")
        out.append("</table>")
    else:
        out.append("<p>No missing information was identified by the checks.</p>")
    out.append("<h3>Logical gaps</h3>")
    if not run["gap_analysis"]:
        out.append("<p>Gap analysis has not been run for this case.</p>")
    elif f["logical_gaps"]:
        out.append("<table><tr><th>Type</th><th>Description</th><th>Reasoning</th><th>Reviewer</th></tr>")
        for g in f["logical_gaps"]:
            rel = "".join(f"<div class='small'>{e(r.get('text', ''))} ({e(r.get('source', ''))})</div>" for r in g.get("related") or [])
            out.append(f"<tr><td>{e(g['gap_type'])}</td><td>{e(g['description'])}{rel}</td><td>{e(g['reasoning'])}</td>"
                       f"<td>{e(g.get('review_status', ''))}</td></tr>")
        out.append("</table>")
    else:
        out.append("<p>No logical gaps were identified by the checks.</p>")
    return "".join(out)


def _render_evidence(ev: dict) -> str:
    e = html.escape
    out = [f"<div class='evid'><h3>{e(ev['filename'])} <span class='tag'>"
           f"{e(CATEGORY_LABELS.get(ev['category'], ev['category']))}</span></h3>"]
    if ev["status"] != "processed":
        out.append(f"<p class='small'>Status: {e(ev['status'])}. Nothing was extracted from this file.</p>")
    if ev.get("note"):
        out.append(f"<p class='small'>Note: {e(ev['note'])}</p>")

    tr = ev.get("transcription")
    if tr:
        out.append(f"<p class='small'>Transcribed by {e(tr.get('model_name') or 'unknown model')}. "
                   f"Corrections made by reviewers are shown with the original underneath.</p>"
                   "<table><tr><th style='width:110px'>Time</th><th>Transcript</th></tr>")
        for s in tr["segments"]:
            text = s.get("corrected") or s["text"]
            orig = f"<div class='small'>Original: {e(s['text'])}</div>" if s.get("corrected") else ""
            out.append(f"<tr><td>{e(_clock(s['start']))} - {e(_clock(s['end']))}</td><td>{e(text)}{orig}</td></tr>")
        out.append("</table>")

    obs = ev.get("observations") or []
    if obs:
        out.append("<p class='small'>Automated image observations. These are not confirmed facts.</p>"
                   "<table><tr><th>Kind</th><th>Observation</th><th>Confidence</th><th>Model</th></tr>")
        for o in obs:
            conf = f"{round(o['confidence'] * 100)}%" if o.get("confidence") is not None else ""
            kind = {"detection": "Detected object", "description": "Description", "ocr": "Visible text (OCR)",
                    "metadata": "Metadata (unverified)"}.get(o["kind"], o["kind"])
            label = o["text"] if o["kind"] != "metadata" else f"{o.get('label') or ''}: {o['text']}"
            out.append(f"<tr><td>{e(kind)}</td><td>{e(label)}</td><td>{e(conf)}</td><td class='small'>{e(o.get('model_name') or '')}</td></tr>")
        out.append("</table>")

    facts = sorted(ev["facts"], key=lambda f: FACT_ORDER.index(f["fact_type"]) if f["fact_type"] in FACT_ORDER else 99)
    if facts:
        out.append("<table><tr><th>Type</th><th>Value</th><th>Source</th><th>Sentence</th></tr>")
        for f in facts:
            tag = "<span class='obs'>observation</span>" if f.get("is_visual_observation") else ""
            conf = f" <span class='small'>({round(f['confidence'] * 100)}%)</span>" if f.get("confidence") is not None else ""
            ctx = f["statement"] if f.get("statement") and f["statement"] != f["value"] else ""
            out.append(f"<tr><td><span class='tag'>{e(FACT_LABELS.get(f['fact_type'], f['fact_type']))}</span></td>"
                       f"<td>{e(f['value'])}{tag}{conf}</td><td class='small'>{e(f['source_ref'])}</td>"
                       f"<td class='small'>{e(ctx)}</td></tr>")
        out.append("</table>")
    elif ev["status"] == "processed":
        out.append("<p class='small'>No facts were extracted from this file.</p>")
    out.append("</div>")
    return "".join(out)
