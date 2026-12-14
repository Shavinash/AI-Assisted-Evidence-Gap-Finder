"""Phase 6 and 7 endpoints: cross-referencing, missing information, logical gaps and their review."""
import logging
import threading

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import findings
from ..ai import contradiction
from ..ai.errors import ProcessingError
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import Case, ContradictionResult, LogicalGap, MissingInformation, ModelVersion, User
from .cases import get_owned_case

logger = logging.getLogger("egf.findings")
router = APIRouter(tags=["findings"])

_CACHE: dict = {"version": None, "classifier": None}
_CACHE_LOCK = threading.Lock()


class ReviewIn(BaseModel):
    status: str = Field(pattern="^(pending|confirmed|dismissed)$")
    note: str | None = Field(default=None, max_length=2000)


def get_classifier(db: Session):
    """The active registered model, loaded once and reloaded only when another version is activated."""
    row = findings.active_model_row(db)
    if row is None:
        raise contradiction.NoActiveModelError(
            "No contradiction model has been activated. Train and register one first "
            "(python -m ml.train, then python -m ml.register <version> --activate).")
    with _CACHE_LOCK:
        if _CACHE["version"] != row.version or _CACHE["classifier"] is None:
            _CACHE["classifier"] = contradiction.load_active(db)
            _CACHE["version"] = row.version
        return _CACHE["classifier"], row


def forget_classifier() -> None:
    with _CACHE_LOCK:
        _CACHE.update(version=None, classifier=None)


@router.post("/api/cases/{case_id}/cross-reference")
def cross_reference(case_id: str, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    try:
        classifier, model_row = get_classifier(db)
    except ProcessingError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    try:
        summary = findings.run_cross_reference(db, case, classifier, model_row)
    except findings.AnalysisBusy as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    log_action(db, request, user.id, "cross_reference", "case", case.id,
               detail=f"model={model_row.version} new={summary['new']} stale={summary['flagged_stale']}")
    return summary


@router.get("/api/cases/{case_id}/contradictions")
def list_contradictions(case_id: str, label: str | None = Query(None, pattern="^(contradiction|consistent|neutral)$"),
                        include_stale: bool = False, user: User = Depends(get_current_user),
                        db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    q = select(ContradictionResult).where(ContradictionResult.case_id == case.id)
    if label:
        q = q.where(ContradictionResult.predicted_label == label)
    if not include_stale:
        q = q.where(ContradictionResult.is_stale.is_(False))
    rows = db.scalars(q.order_by(ContradictionResult.confidence.desc())).all()
    versions = {v.id: v.version for v in db.scalars(select(ModelVersion))}
    order = {"contradiction": 0, "consistent": 1, "neutral": 2}
    rows.sort(key=lambda r: (order.get(r.predicted_label, 3), -(r.confidence or 0)))
    return [findings.contradiction_out(r, versions) for r in rows]


def _owned_row(db: Session, user: User, model, row_id: str):
    row = db.get(model, row_id)
    case = db.get(Case, row.case_id) if row else None
    if row is None or case is None or case.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found.")
    return row


def _review(model, name: str):
    def endpoint(item_id: str, data: ReviewIn, request: Request, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
        row = _owned_row(db, user, model, item_id)
        findings.mark_reviewed(db, row, user.id, data.status, data.note)
        log_action(db, request, user.id, f"{name}_review", name, row.id, detail=data.status)
        return {"id": row.id, "review_status": row.review_status}
    return endpoint


router.add_api_route("/api/contradictions/{item_id}/review", _review(ContradictionResult, "contradiction"),
                     methods=["PATCH"])
router.add_api_route("/api/missing-information/{item_id}/review", _review(MissingInformation, "missing_information"),
                     methods=["PATCH"])
router.add_api_route("/api/logical-gaps/{item_id}/review", _review(LogicalGap, "logical_gap"), methods=["PATCH"])


@router.post("/api/cases/{case_id}/gap-analysis")
def gap_analysis(case_id: str, request: Request, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    summary = findings.run_gap_analysis(db, case)
    log_action(db, request, user.id, "gap_analysis", "case", case.id,
               detail=f"missing={summary['missing']['total']} gaps={summary['gaps']['total']}")
    return summary


@router.get("/api/cases/{case_id}/missing-information")
def list_missing(case_id: str, include_stale: bool = False, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    q = select(MissingInformation).where(MissingInformation.case_id == case.id)
    if not include_stale:
        q = q.where(MissingInformation.is_stale.is_(False))
    return [{"id": r.id, "category": r.category, "explanation": r.explanation, "source_ref": r.source_ref,
             "suggested_question": r.suggested_question, "review_status": r.review_status,
             "is_stale": bool(r.is_stale), "reviewer_note": r.reviewer_note}
            for r in db.scalars(q.order_by(MissingInformation.created_at))]


@router.get("/api/cases/{case_id}/logical-gaps")
def list_gaps(case_id: str, include_stale: bool = False, user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    q = select(LogicalGap).where(LogicalGap.case_id == case.id)
    if not include_stale:
        q = q.where(LogicalGap.is_stale.is_(False))
    return [{"id": r.id, "gap_type": r.gap_type, "description": r.description, "related": r.related_statements,
             "reasoning": r.reasoning, "review_status": r.review_status, "is_stale": bool(r.is_stale),
             "reviewer_note": r.reviewer_note}
            for r in db.scalars(q.order_by(LogicalGap.created_at))]
