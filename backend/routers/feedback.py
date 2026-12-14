"""Phase 8: reviewer feedback, and administrator-controlled feedback approval, retraining and model activation."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import config, retraining
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user, require_admin
from ..models import (Case, ContradictionResult, LogicalGap, MissingInformation, ModelVersion, RetrainingJob,
                      User, UserFeedback)
from .cases import get_owned_case
from .findings import forget_classifier

logger = logging.getLogger("egf.feedback")
router = APIRouter(tags=["feedback"])

TARGETS = {"contradiction": ContradictionResult, "missing": MissingInformation, "gap": LogicalGap}


class FeedbackIn(BaseModel):
    target_type: str = Field(pattern="^(contradiction|missing|gap)$")
    target_id: str = Field(min_length=36, max_length=36)
    verdict: str = Field(pattern="^(correct|incorrect)$")
    corrected_value: str | None = Field(default=None, max_length=200)
    explanation: str | None = Field(default=None, max_length=2000)


class FeedbackDecisionIn(BaseModel):
    status: str = Field(pattern="^(approved|rejected|pending)$")


class RetrainIn(BaseModel):
    version: str = Field(min_length=3, max_length=40)
    epochs: float = Field(default=1.0, ge=0.5, le=10)


def _out(f: UserFeedback, extra: dict | None = None) -> dict:
    data = {"id": f.id, "case_id": f.case_id, "target_type": f.target_type, "target_id": f.target_id,
            "verdict": f.verdict, "original_prediction": f.original_prediction,
            "corrected_value": f.corrected_value, "explanation": f.explanation, "admin_status": f.admin_status,
            "used_in_model_version": f.used_in_model_version,
            "created_at": f.created_at.isoformat() if f.created_at else None}
    data.update(extra or {})
    return data


@router.post("/api/feedback", status_code=status.HTTP_201_CREATED)
def submit_feedback(data: FeedbackIn, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    model = TARGETS[data.target_type]
    target = db.get(model, data.target_id)
    case = db.get(Case, target.case_id) if target else None
    if target is None or case is None or case.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found.")
    original = target.predicted_label if data.target_type == "contradiction" else None
    corrected = (data.corrected_value or "").strip() or None
    if data.target_type == "contradiction":
        if retraining.feedback_label(data.verdict, original, corrected) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Choose the correct label (contradiction, consistent or neutral) that differs from the model's.")
        corrected = corrected if data.verdict == "incorrect" else original
    elif data.verdict == "incorrect" and not data.explanation:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Please explain what is wrong with this finding.")

    existing = db.scalar(select(UserFeedback).where(UserFeedback.user_id == user.id,
                                                    UserFeedback.target_type == data.target_type,
                                                    UserFeedback.target_id == data.target_id))
    if existing is not None:
        if existing.admin_status != "pending" or existing.used_in_model_version:
            raise HTTPException(status.HTTP_409_CONFLICT, "This feedback has already been reviewed by an administrator.")
        existing.verdict, existing.corrected_value = data.verdict, corrected
        existing.explanation, existing.original_prediction = data.explanation, original
        row = existing
    else:
        row = UserFeedback(case_id=case.id, user_id=user.id, target_type=data.target_type, target_id=data.target_id,
                           verdict=data.verdict, original_prediction=original, corrected_value=corrected,
                           explanation=data.explanation)
        db.add(row)
    db.commit()
    log_action(db, request, user.id, "feedback_submit", "feedback", row.id, detail=f"{data.target_type}:{data.verdict}")
    return _out(row)


@router.get("/api/cases/{case_id}/feedback")
def my_feedback(case_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    rows = db.scalars(select(UserFeedback).where(UserFeedback.case_id == case.id, UserFeedback.user_id == user.id))
    return [_out(r) for r in rows]


# ------------------------------------------------------------------ administrator
@router.get("/api/admin/feedback")
def admin_feedback(status_filter: str = Query("pending", alias="status", pattern="^(pending|approved|rejected|all)$"),
                   admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(UserFeedback).order_by(UserFeedback.created_at.desc()).limit(500)
    if status_filter != "all":
        q = q.where(UserFeedback.admin_status == status_filter)
    out = []
    for f in db.scalars(q):
        extra = {}
        if f.target_type == "contradiction":
            t = db.get(ContradictionResult, f.target_id)
            if t is not None:
                extra = {"statement_a": t.statement_a, "statement_b": t.statement_b,
                         "source_a": t.source_a, "source_b": t.source_b}
        out.append(_out(f, extra))
    return out


@router.patch("/api/admin/feedback/{feedback_id}")
def decide_feedback(feedback_id: str, data: FeedbackDecisionIn, request: Request,
                    admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = db.get(UserFeedback, feedback_id)
    if f is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Feedback not found.")
    if f.used_in_model_version:
        raise HTTPException(status.HTTP_409_CONFLICT, "This feedback was already used to train a model version.")
    f.admin_status = data.status
    db.commit()
    log_action(db, request, admin.id, "feedback_decide", "feedback", f.id, detail=data.status)
    return _out(f)


def _approved_items(db: Session) -> tuple[list[dict], list[str]]:
    items, ids = [], []
    q = select(UserFeedback).where(UserFeedback.admin_status == "approved", UserFeedback.target_type == "contradiction",
                                   UserFeedback.used_in_model_version.is_(None))
    for f in db.scalars(q):
        t = db.get(ContradictionResult, f.target_id)
        label = retraining.feedback_label(f.verdict, f.original_prediction, f.corrected_value)
        if t is not None and label:
            items.append({"statement_a": t.statement_a, "statement_b": t.statement_b, "label": label})
            ids.append(f.id)
    return items, ids


def _version_taken(db: Session, version: str) -> bool:
    return (db.scalar(select(ModelVersion.id).where(ModelVersion.version == version)) is not None
            or db.scalar(select(RetrainingJob.id).where(RetrainingJob.version == version)) is not None
            or (retraining.MODELS_DIR / version).exists())


@router.get("/api/admin/retraining")
def retraining_overview(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    items, _ = _approved_items(db)
    rows, report = retraining.build_training_rows(items, retraining.load_eval_pairs())
    counts = {}
    for r in rows:
        counts[r["label"]] = counts.get(r["label"], 0) + 1
    pending = db.scalar(select(func.count()).select_from(UserFeedback).where(UserFeedback.admin_status == "pending")) or 0
    jobs = db.scalars(select(RetrainingJob).order_by(RetrainingJob.started_at.desc()).limit(20)).all()
    return {"pending_feedback": pending, "usable_pairs": report["kept"], "by_label": counts, "report": report,
            "minimum_recommended": retraining.MIN_FEEDBACK_FOR_RETRAINING,
            "jobs": [{"id": j.id, "version": j.version, "status": j.status, "feedback_count": j.feedback_count,
                      "epochs": j.epochs, "started_at": j.started_at.isoformat() if j.started_at else None,
                      "finished_at": j.finished_at.isoformat() if j.finished_at else None,
                      "log_tail": j.log_tail} for j in jobs]}


@router.post("/api/admin/retraining", status_code=status.HTTP_202_ACCEPTED)
def start_retraining(data: RetrainIn, request: Request, admin: User = Depends(require_admin),
                     db: Session = Depends(get_db)):
    if not retraining.VERSION_RE.match(data.version):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Use 3 to 40 letters, digits, dashes or underscores for the new version name.")
    if _version_taken(db, data.version):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "That version name already exists. Retraining always creates a new version; "
                            "existing models are never overwritten.")
    running = db.scalar(select(RetrainingJob.id).where(RetrainingJob.status == "running"))
    if running:
        raise HTTPException(status.HTTP_409_CONFLICT, "A retraining run is already in progress.")
    items, ids = _approved_items(db)
    rows, report = retraining.build_training_rows(items, retraining.load_eval_pairs())
    if len(rows) < retraining.MIN_FEEDBACK_FOR_RETRAINING:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"At least {retraining.MIN_FEEDBACK_FOR_RETRAINING} usable approved feedback pairs are needed "
                            f"(there are {len(rows)}).")
    path = retraining.write_feedback_csv(rows, data.version)
    job = RetrainingJob(version=data.version, status="running", started_by=admin.id, feedback_count=len(rows),
                        feedback_file=str(path), epochs=data.epochs)
    db.add(job)
    db.commit()
    retraining.start_job_thread(job.id, ids)
    log_action(db, request, admin.id, "retraining_start", "retraining_job", job.id,
               detail=f"version={data.version} pairs={len(rows)}")
    return {"id": job.id, "version": job.version, "status": job.status, "feedback_pairs": len(rows), "report": report}


@router.get("/api/admin/models")
def list_models(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for m in db.scalars(select(ModelVersion).order_by(ModelVersion.created_at.desc())):
        info = m.metrics or {}
        res = info.get("results") or {}
        out.append({"version": m.version, "is_active": m.is_active, "base_model": m.base_model,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                    "smoke_test": bool(info.get("smoke_test")),
                    "training_pairs": info.get("training_pairs"),
                    "reviewer_feedback_pairs": info.get("reviewer_feedback_pairs", 0),
                    "domain_macro_f1": (res.get("domain_test") or {}).get("macro_f1"),
                    "nli_macro_f1": (res.get("nli_test") or {}).get("macro_f1"),
                    "gate_failures": retraining.gate_failures(info)})
    return out


@router.post("/api/admin/models/{version}/activate")
def activate_model(version: str, request: Request, admin: User = Depends(require_admin),
                   db: Session = Depends(get_db)):
    row = db.scalar(select(ModelVersion).where(ModelVersion.version == version))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Model version not found.")
    failures = retraining.gate_failures(row.metrics or {})
    if failures:
        raise HTTPException(status.HTTP_409_CONFLICT, "Not activated: " + " ".join(failures))
    if not row.is_active:
        db.execute(update(ModelVersion).where(ModelVersion.id != row.id).values(is_active=False))
        row.is_active = True
        db.commit()
        forget_classifier()
    log_action(db, request, admin.id, "model_activate", "model_version", row.id, detail=version)
    return {"version": row.version, "is_active": True}
