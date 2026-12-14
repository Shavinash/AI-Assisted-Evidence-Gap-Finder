import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import pipeline
from ..ai.errors import ProcessingError
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import (AudioTranscription, EvidenceFile, ExtractedFact, ImageObservation, User)
from ..schemas import TranscriptionCorrectionIn
from .cases import get_owned_case
from .evidence import _ev_out, _owned_evidence

logger = logging.getLogger("egf.analysis")
router = APIRouter(tags=["analysis"])

BUSY = ("queued", "processing")


def _queue(db: Session, ev: EvidenceFile, background: BackgroundTasks) -> None:
    ev.processing_status = "queued"
    ev.processing_error = None
    db.commit()
    background.add_task(pipeline.run, ev.id)


@router.post("/api/evidence/{evidence_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_one(evidence_id: str, request: Request, background: BackgroundTasks,
                user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    if ev.processing_status in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "This file is already being processed.")
    _queue(db, ev, background)
    log_action(db, request, user.id, "evidence_process", "evidence", ev.id, detail=ev.original_filename)
    return _ev_out(ev)


@router.post("/api/cases/{case_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_case(case_id: str, request: Request, background: BackgroundTasks,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Queue every file that has not been processed yet (or whose last attempt failed)."""
    case = get_owned_case(db, user, case_id)
    pending = db.scalars(select(EvidenceFile).where(
        EvidenceFile.case_id == case.id,
        EvidenceFile.processing_status.in_(("uploaded", "failed")))).all()
    for ev in pending:
        _queue(db, ev, background)
    log_action(db, request, user.id, "case_process", "case", case.id, detail=f"{len(pending)} file(s)")
    return {"queued": len(pending)}


@router.get("/api/evidence/{evidence_id}/analysis")
def get_analysis(evidence_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    facts = db.scalars(select(ExtractedFact).where(ExtractedFact.evidence_id == ev.id)
                       .order_by(ExtractedFact.created_at)).all()
    tr = db.scalar(select(AudioTranscription).where(AudioTranscription.evidence_id == ev.id))
    obs = db.scalars(select(ImageObservation).where(ImageObservation.evidence_id == ev.id)
                     .order_by(ImageObservation.created_at)).all()
    return {
        "evidence": _ev_out(ev),
        "extracted_text": ev.extracted_text,
        "facts": [{
            "id": f.id, "fact_type": f.fact_type, "value": f.value, "statement": f.statement,
            "source_ref": f.source_ref, "is_visual_observation": f.is_visual_observation,
            "confidence": f.confidence,
        } for f in facts],
        "transcription": None if tr is None else {
            "segments": tr.segments, "full_text": tr.full_text, "corrected_text": tr.corrected_text,
            "model_name": tr.model_name,
        },
        "observations": [{
            "id": o.id, "kind": o.kind, "label": o.label, "text": o.text,
            "confidence": o.confidence, "bbox": o.bbox, "model_name": o.model_name,
        } for o in obs],
    }


@router.put("/api/evidence/{evidence_id}/transcription")
def correct_transcription(evidence_id: str, data: TranscriptionCorrectionIn, request: Request,
                          user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    if ev.category != "audio" or ev.processing_status in BUSY:
        raise HTTPException(status.HTTP_409_CONFLICT, "This transcription cannot be edited right now.")
    tr = db.scalar(select(AudioTranscription).where(AudioTranscription.evidence_id == ev.id))
    if tr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no transcription to correct yet.")
    count = len(tr.segments)
    edits: dict[int, str] = {}
    for e in data.segments:
        if e.index >= count:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "A segment index is out of range.")
        edits[e.index] = e.text
    try:
        pipeline.apply_transcript_corrections(db, ev, tr, edits)
    except ProcessingError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    log_action(db, request, user.id, "transcription_correct", "evidence", ev.id,
               detail=f"{len(edits)} segment(s)")
    return {"detail": "Transcription saved and facts re-extracted.", "segments": tr.segments}
