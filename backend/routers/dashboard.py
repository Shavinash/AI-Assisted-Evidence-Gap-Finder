from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import (Case, ContradictionResult, EvidenceFile, LogicalGap,
                      MissingInformation, User)
from .cases import case_status

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

_RESULT_TABLES = (ContradictionResult, MissingInformation, LogicalGap)


def _count(db: Session, model, *conditions) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


@router.get("/summary")
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case_ids = select(Case.id).where(Case.owner_id == user.id)
    pending = sum(
        _count(db, m, m.case_id.in_(case_ids), m.review_status == "pending") for m in _RESULT_TABLES
    )
    return {
        "cases": _count(db, Case, Case.owner_id == user.id),
        "evidence_files": _count(db, EvidenceFile, EvidenceFile.case_id.in_(case_ids)),
        "pending_reviews": pending,
    }


@router.get("/recent")
def recent(limit: int = Query(8, ge=1, le=50), user: User = Depends(get_current_user),
           db: Session = Depends(get_db)):
    cases = db.scalars(
        select(Case).where(Case.owner_id == user.id).order_by(Case.updated_at.desc()).limit(limit)
    ).all()
    rows = []
    for c in cases:
        evidence_count, status = case_status(db, c.id)
        rows.append({
            "id": c.id,
            "title": c.title,
            "reference_number": c.reference_number,
            "analysis_date": c.updated_at.isoformat() if c.updated_at else None,
            "evidence_count": evidence_count,
            "status": status,
        })
    return rows
