import logging
import shutil

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import config
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import (Case, ContradictionResult, EvidenceFile, LogicalGap,
                      MissingInformation, User)
from ..schemas import CaseIn

logger = logging.getLogger("egf.cases")
router = APIRouter(prefix="/api/cases", tags=["cases"])

_RESULT_TABLES = (ContradictionResult, MissingInformation, LogicalGap)


def _count(db: Session, model, *conditions) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def get_owned_case(db: Session, user: User, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if case is None or case.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found.")
    return case


def case_status(db: Session, case_id: str) -> tuple[int, str]:
    """Return (evidence_count, derived status label) for a case."""
    evidence_count = _count(db, EvidenceFile, EvidenceFile.case_id == case_id)
    if evidence_count == 0:
        return 0, "Awaiting evidence"
    if any(_count(db, m, m.case_id == case_id) > 0 for m in _RESULT_TABLES):
        return evidence_count, "Analysed"
    if _count(db, EvidenceFile, EvidenceFile.case_id == case_id,
              EvidenceFile.processing_status.in_(("queued", "processing"))) > 0:
        return evidence_count, "Processing"
    return evidence_count, "Uploaded"


def _out(db: Session, case: Case, detail: bool = False) -> dict:
    evidence_count, label = case_status(db, case.id)
    data = {
        "id": case.id,
        "title": case.title,
        "reference_number": case.reference_number,
        "description": case.description,
        "incident_date": case.incident_date.isoformat() if case.incident_date else None,
        "created_at": case.created_at.isoformat() if case.created_at else None,
        "updated_at": case.updated_at.isoformat() if case.updated_at else None,
        "evidence_count": evidence_count,
        "status": label,
    }
    if detail:
        rows = db.execute(
            select(EvidenceFile.category, func.count()).where(EvidenceFile.case_id == case.id)
            .group_by(EvidenceFile.category)
        ).all()
        counts = {"text": 0, "audio": 0, "image": 0}
        counts.update({cat: n for cat, n in rows})
        data["category_counts"] = counts
    return data


def _reference_taken(db: Session, user: User, reference: str, exclude_id: str | None = None) -> bool:
    q = select(Case.id).where(Case.owner_id == user.id,
                              func.lower(Case.reference_number) == reference.lower())
    if exclude_id:
        q = q.where(Case.id != exclude_id)
    return db.scalar(q) is not None


@router.post("", status_code=status.HTTP_201_CREATED)
def create_case(data: CaseIn, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if _reference_taken(db, user, data.reference_number):
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have a case with this reference number.")
    case = Case(owner_id=user.id, title=data.title, reference_number=data.reference_number,
                description=data.description, incident_date=data.incident_date)
    db.add(case)
    db.commit()
    log_action(db, request, user.id, "case_create", "case", case.id)
    return _out(db, case, detail=True)


@router.get("")
def list_cases(q: str | None = Query(None, max_length=100), user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    stmt = select(Case).where(Case.owner_id == user.id)
    if q and q.strip():
        term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{term}%"
        stmt = stmt.where(Case.title.ilike(pattern, escape="\\") |
                          Case.reference_number.ilike(pattern, escape="\\"))
    cases = db.scalars(stmt.order_by(Case.updated_at.desc())).all()
    return [_out(db, c) for c in cases]


@router.get("/{case_id}")
def get_case(case_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _out(db, get_owned_case(db, user, case_id), detail=True)


@router.put("/{case_id}")
def update_case(case_id: str, data: CaseIn, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    if _reference_taken(db, user, data.reference_number, exclude_id=case.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have a case with this reference number.")
    case.title = data.title
    case.reference_number = data.reference_number
    case.description = data.description
    case.incident_date = data.incident_date
    db.commit()
    log_action(db, request, user.id, "case_update", "case", case.id)
    return _out(db, case, detail=True)


@router.delete("/{case_id}")
def delete_case(case_id: str, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    title = case.title
    db.delete(case)
    db.commit()
    log_action(db, request, user.id, "case_delete", "case", case_id, detail=title)
    for folder in (config.UPLOAD_DIR / case_id, config.REPORT_DIR / case_id):
        try:
            shutil.rmtree(folder, ignore_errors=False)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("Could not remove %s for deleted case %s", folder, case_id)
    return {"detail": "Case deleted."}
