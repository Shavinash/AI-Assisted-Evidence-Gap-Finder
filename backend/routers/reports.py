import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import pdf_report, reports
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import AnalysisReport, Case, EvidenceFile, User, new_id
from .cases import get_owned_case

logger = logging.getLogger("egf.reports")
router = APIRouter(tags=["reports"])

PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-store",
}


def _out(report: AnalysisReport, author: str | None, case_title: str | None = None) -> dict:
    return {
        "id": report.id,
        "case_id": report.case_id,
        "case_title": case_title,
        "generated_by_name": author,
        "evidence_count": report.evidence_count,
        "status": report.status,
        "created_at": report.created_at.isoformat() if report.created_at else None,
    }


def _owned_report(db: Session, user: User, report_id: str) -> tuple[AnalysisReport, Case]:
    report = db.get(AnalysisReport, report_id)
    case = db.get(Case, report.case_id) if report else None
    if report is None or case is None or case.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found.")
    return report, case


@router.post("/api/cases/{case_id}/reports", status_code=status.HTTP_201_CREATED)
def create_report(case_id: str, request: Request, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    processed = db.scalar(select(func.count()).select_from(EvidenceFile).where(
        EvidenceFile.case_id == case.id, EvidenceFile.processing_status == "processed")) or 0
    if processed == 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Process at least one evidence file before generating a report.")
    snapshot = reports.build_snapshot(db, case, user)
    report_id = new_id()
    rel_path = reports.write_snapshot(report_id, case.id, snapshot)
    row = AnalysisReport(id=report_id, case_id=case.id, generated_by=user.id, file_path=rel_path,
                         evidence_count=snapshot["summary"]["total_evidence"], status="completed")
    try:
        db.add(row)
        db.commit()
    except Exception:
        db.rollback()
        (reports.snapshot_path(row)).unlink(missing_ok=True)
        logger.exception("Could not save report %s", report_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The report could not be saved.")
    log_action(db, request, user.id, "report_generate", "report", report_id, detail=case.title)
    return _out(row, user.full_name, case.title)


@router.get("/api/cases/{case_id}/reports")
def list_reports(case_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    rows = db.execute(
        select(AnalysisReport, User.full_name).join(User, User.id == AnalysisReport.generated_by)
        .where(AnalysisReport.case_id == case.id).order_by(AnalysisReport.created_at.desc())).all()
    return [_out(r, name, case.title) for r, name in rows]


@router.get("/api/reports/{report_id}")
def get_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report, case = _owned_report(db, user, report_id)
    author = db.scalar(select(User.full_name).where(User.id == report.generated_by))
    return _out(report, author, case.title)


@router.get("/api/reports/{report_id}/html")
def report_html(report_id: str, request: Request, download: bool = False,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report, case = _owned_report(db, user, report_id)
    try:
        snapshot = reports.read_snapshot(report)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored report file is missing or unreadable.")
    headers = dict(PAGE_HEADERS)
    if download:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", case.reference_number).strip("-") or "case"
        stamp = report.created_at.strftime("%Y%m%d") if report.created_at else "report"
        headers["Content-Disposition"] = f'attachment; filename="evidence-gap-report-{slug}-{stamp}.html"'
        log_action(db, request, user.id, "report_download", "report", report.id)
    return HTMLResponse(reports.render_html(snapshot, report.id), headers=headers)


@router.get("/api/reports/{report_id}/pdf")
def report_pdf(report_id: str, request: Request, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    report, case = _owned_report(db, user, report_id)
    try:
        snapshot = reports.read_snapshot(report)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored report file is missing or unreadable.")
    try:
        data = pdf_report.build_pdf(snapshot, report.id)
    except Exception:
        logger.exception("PDF generation failed for report %s", report.id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The PDF could not be generated.")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", case.reference_number).strip("-") or "case"
    stamp = report.created_at.strftime("%Y%m%d") if report.created_at else "report"
    log_action(db, request, user.id, "report_pdf_download", "report", report.id)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="evidence-gap-report-{slug}-{stamp}.pdf"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
