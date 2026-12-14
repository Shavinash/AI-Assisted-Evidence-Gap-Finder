"""Phase 9: PDF rendering of an Evidence Gap Report snapshot (ReportLab).

The PDF is rendered from the same immutable JSON snapshot as the HTML report, so it always shows exactly what was true
when the report was generated. Text is escaped before layout, so evidence content cannot inject markup.
"""
import io
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

NAVY = colors.HexColor("#0f2747")
LINE = colors.HexColor("#d5deec")
SOFT = colors.HexColor("#f4f8fd")
MUTED = colors.HexColor("#64748b")
_FONT_CANDIDATES = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
]
_FONTS: tuple[str, str] | None = None
MAX_FACTS_PER_EVIDENCE = 40
MAX_TEXT = 700


def _fonts() -> tuple[str, str]:
    """A Unicode font when one is installed, otherwise the built-in Helvetica (non-Latin letters become '?')."""
    global _FONTS
    if _FONTS is None:
        _FONTS = ("Helvetica", "Helvetica-Bold")
        for regular, bold in _FONT_CANDIDATES:
            if Path(regular).is_file() and Path(bold).is_file():
                try:
                    pdfmetrics.registerFont(TTFont("EGF", regular))
                    pdfmetrics.registerFont(TTFont("EGF-Bold", bold))
                    pdfmetrics.registerFontFamily("EGF", normal="EGF", bold="EGF-Bold", italic="EGF", boldItalic="EGF-Bold")
                    _FONTS = ("EGF", "EGF-Bold")
                    break
                except Exception:
                    continue
    return _FONTS


def _t(value, limit: int = MAX_TEXT) -> str:
    text = " ".join(str(value if value is not None else "").split())
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    if _fonts()[0] == "Helvetica":
        text = text.encode("latin-1", "replace").decode("latin-1")
    return escape(text)


def _dt(value) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M UTC")
    except (TypeError, ValueError):
        return str(value or "")


def _size(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _styles() -> dict:
    reg, bold = _fonts()
    base = ParagraphStyle("base", fontName=reg, fontSize=9, leading=12, alignment=TA_LEFT, textColor=colors.HexColor("#1c2b40"))
    return {
        "base": base,
        "small": ParagraphStyle("small", parent=base, fontSize=7.5, leading=9.5, textColor=MUTED),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8, leading=10),
        "head": ParagraphStyle("head", parent=base, fontName=bold, fontSize=7.5, leading=9, textColor=MUTED),
        "title": ParagraphStyle("title", parent=base, fontName=bold, fontSize=20, leading=24, textColor=NAVY, spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=base, fontName=bold, fontSize=13, leading=16, textColor=NAVY, spaceBefore=14, spaceAfter=6),
        "h3": ParagraphStyle("h3", parent=base, fontName=bold, fontSize=10.5, leading=13, textColor=NAVY, spaceBefore=8, spaceAfter=4),
        "notice": ParagraphStyle("notice", parent=base, fontSize=8.5, leading=11.5, textColor=colors.HexColor("#6b4b00")),
    }


def _table(rows, widths, st, header=True, repeat=True):
    data = []
    for i, row in enumerate(rows):
        style = st["head"] if (header and i == 0) else st["cell"]
        data.append([c if not isinstance(c, str) else Paragraph(c, style) for c in row])
    t = Table(data, colWidths=widths, repeatRows=1 if (header and repeat) else 0)
    cmds = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.4, LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        cmds.append(("BACKGROUND", (0, 0), (-1, 0), SOFT))
    t.setStyle(TableStyle(cmds))
    return t


def _kv(rows, st, width):
    t = Table([[Paragraph(_t(k), st["head"]), Paragraph(_t(v), st["cell"])] for k, v in rows],
              colWidths=[width * 0.28, width * 0.72])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (0, -1), SOFT), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def build_pdf(snap: dict, report_id: str) -> bytes:
    st = _styles()
    reg, bold = _fonts()
    buf = io.BytesIO()
    margin = 18 * mm
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=f"Evidence Gap Report - {snap['case']['title']}"[:200],
                            author="AI-Assisted Evidence Gap Finder", subject="AI-assisted evidence analysis")
    width = A4[0] - 2 * margin
    case, summ, findings = snap["case"], snap["summary"], snap["findings"]
    story = [Paragraph(_t(snap["title"]), st["title"]),
             Paragraph(f"{_t(case['title'])} &middot; Ref {_t(case['reference_number'])}", st["small"]), Spacer(1, 6)]

    notice = Table([[Paragraph("<b>AI-assisted observations. Human verification required.</b> " + _t(snap["disclaimer"], 1200),
                               st["notice"])]], colWidths=[width])
    notice.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fff7e6")),
                                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#f2d79b")),
                                ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                                ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [notice, Paragraph("Case information", st["h2"]),
              _kv([("Case title", case["title"]), ("Reference number", case["reference_number"]),
                   ("Incident date", case.get("incident_date") or "Not recorded"),
                   ("Description", case.get("description") or "Not provided"),
                   ("Report generated", _dt(snap["generated_at"])),
                   ("Generated by", f"{snap['generated_by']['name']} ({snap['generated_by']['email']})"),
                   ("Report ID", report_id)], st, width)]

    story.append(Paragraph("Evidence summary", st["h2"]))
    tiles = [("Documents", summ["documents"]), ("Audio recordings", summ["audio"]), ("Images", summ["images"]),
             ("Processed", f"{summ['processed']} of {summ['total_evidence']}"), ("Extracted facts", summ["facts_total"])]
    t = Table([[Paragraph(f"<font name='{bold}' size='14' color='#0f2747'>{_t(v)}</font><br/><font size='7.5' color='#64748b'>{_t(k)}</font>", st["base"])
                for k, v in tiles]], colWidths=[width / len(tiles)] * len(tiles))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.4, LINE),
                           ("BACKGROUND", (0, 0), (-1, -1), SOFT), ("TOPPADDING", (0, 0), (-1, -1), 6),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story.append(t)

    story.append(Paragraph("Evidence register", st["h2"]))
    rows = [["File", "Type", "Size", "Status", "SHA-256"]]
    labels = {"text": "Document", "audio": "Audio", "image": "Image"}
    for ev in snap["evidence"]:
        rows.append([_t(ev["filename"], 80), labels.get(ev["category"], ev["category"]), _size(ev["size_bytes"]),
                     _t(ev["status"]), f"<font size='6.5'>{_t(ev['sha256'])}</font>"])
    story.append(_table(rows, [width * .28, width * .11, width * .09, width * .11, width * .41], st))

    story.append(Paragraph("Contradictions, missing information and logical gaps", st["h2"]))
    if not findings.get("available"):
        story.append(Paragraph("This report was generated before cross-referencing and gap analysis existed, so it lists "
                               "no findings of those kinds.", st["base"]))
    else:
        run = findings.get("analysis_run", {"cross_reference": True, "gap_analysis": True})
        contra = [c for c in findings["contradictions"] if c["label"] == "contradiction"]
        others = len(findings["contradictions"]) - len(contra)
        story.append(Paragraph("Possible contradictions", st["h3"]))
        if not run["cross_reference"]:
            story.append(Paragraph("Cross-referencing has not been run for this case.", st["base"]))
        else:
            versions = ", ".join(findings.get("model_versions") or []) or "not recorded"
            story.append(Paragraph(f"Classifier version: {_t(versions)}. Scores are model outputs, not calibrated probabilities. "
                                   f"{others} further pair(s) were labelled consistent or neutral.", st["small"]))
            if contra:
                rows = [["Category", "Statement A", "Statement B", "Model output", "Reviewer"]]
                for c in contra:
                    conf = f" ({c['confidence']:.2f})" if c.get("confidence") is not None else ""
                    note = f"<br/><font size='7' color='#64748b'>{_t(c['reviewer_note'], 200)}</font>" if c.get("reviewer_note") else ""
                    rows.append([_t(c["category"]),
                                 f"{_t(c['statement_a'])}<br/><font size='7' color='#64748b'>{_t(c['source_a'], 120)}</font>",
                                 f"{_t(c['statement_b'])}<br/><font size='7' color='#64748b'>{_t(c['source_b'], 120)}</font>",
                                 _t(c["label"] + conf), _t(c["review_status"]) + note])
                story.append(_table(rows, [width * .10, width * .31, width * .31, width * .14, width * .14], st))
            else:
                story.append(Paragraph("No pair was labelled as a possible contradiction.", st["base"]))
        story.append(Paragraph("Missing information", st["h3"]))
        if not run["gap_analysis"]:
            story.append(Paragraph("Gap analysis has not been run for this case.", st["base"]))
        elif findings["missing_information"]:
            rows = [["Category", "Explanation", "Suggested question", "Reviewer"]]
            for m in findings["missing_information"]:
                rows.append([_t(m["category"]), _t(m["explanation"]) + (f"<br/><font size='7' color='#64748b'>{_t(m.get('source_ref'), 120)}</font>" if m.get("source_ref") else ""),
                             _t(m["suggested_question"]), _t(m.get("review_status", ""))])
            story.append(_table(rows, [width * .19, width * .35, width * .32, width * .14], st))
        else:
            story.append(Paragraph("No missing information was identified by the checks.", st["base"]))
        story.append(Paragraph("Logical gaps", st["h3"]))
        if not run["gap_analysis"]:
            story.append(Paragraph("Gap analysis has not been run for this case.", st["base"]))
        elif findings["logical_gaps"]:
            rows = [["Type", "Description", "Reasoning", "Reviewer"]]
            for g in findings["logical_gaps"]:
                rel = "".join(f"<br/><font size='7' color='#64748b'>{_t(r.get('text'), 200)} ({_t(r.get('source'), 80)})</font>"
                              for r in g.get("related") or [])
                rows.append([_t(g["gap_type"]), _t(g["description"]) + rel, _t(g["reasoning"]), _t(g.get("review_status", ""))])
            story.append(_table(rows, [width * .19, width * .33, width * .34, width * .14], st))
        else:
            story.append(Paragraph("No logical gaps were identified by the checks.", st["base"]))

    story += [PageBreak(), Paragraph("Extracted information by evidence file", st["h2"])]
    for ev in snap["evidence"]:
        block = [Paragraph(f"{_t(ev['filename'], 100)}", st["h3"]),
                 Paragraph(f"{labels.get(ev['category'], ev['category'])} &middot; {_t(ev['status'])}"
                           + (f" &middot; {_t(ev['note'], 200)}" if ev.get("note") else ""), st["small"])]
        facts = ev.get("facts") or []
        if not facts:
            block.append(Paragraph("No information was extracted.", st["base"]))
        else:
            rows = [["Type", "Value", "Source"]]
            for f in facts[:MAX_FACTS_PER_EVIDENCE]:
                tag = " <font size='6.5' color='#8a5a00'>[observation]</font>" if f.get("is_visual_observation") else ""
                rows.append([_t(f["fact_type"]), _t(f["value"], 200) + tag, _t(f["source_ref"], 100)])
            block.append(_table(rows, [width * .14, width * .58, width * .28], st))
            if len(facts) > MAX_FACTS_PER_EVIDENCE:
                block.append(Paragraph(f"{len(facts) - MAX_FACTS_PER_EVIDENCE} further item(s) are in the HTML report.", st["small"]))
        story += block[:2] + [KeepTogether(block[2:3])] + block[3:]

    story += [Paragraph("Reviewer sign-off", st["h2"]),
              Paragraph("This report was produced by an AI-assisted decision-support tool. It does not establish what is true. "
                        "Findings must be checked against the original evidence by a qualified person.", st["base"]),
              Spacer(1, 14), _kv([("Reviewed by", " "), ("Date", " "), ("Signature", " ")], st, width)]

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont(reg, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(margin, 10 * mm, f"Evidence Gap Report · Report ID {report_id}")
        canvas.drawRightString(A4[0] - margin, 10 * mm, f"Page {d.page}")
        canvas.drawString(margin, 14 * mm, "AI-assisted observations - human verification required")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
