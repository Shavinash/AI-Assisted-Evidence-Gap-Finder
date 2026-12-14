"""Evidence processing pipeline. Runs one file at a time (models are large) in a background thread."""
import logging
import threading
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import config
from ..database import SessionLocal
from .. import findings
from ..models import AudioTranscription, EvidenceFile, ExtractedFact, ImageObservation
from . import audio, extraction, image, text_extract
from .errors import ProcessingError
from .loaders import get_nlp, ocr_text

logger = logging.getLogger("egf.pipeline")
_JOB_LOCK = threading.Lock()   # one evidence file is processed at a time
_NLP_LOCK = threading.Lock()   # spaCy is shared between jobs and transcript corrections


def _extract(units: list[dict]) -> list[dict]:
    nlp = get_nlp()
    with _NLP_LOCK:
        return extraction.extract_facts(units, nlp)


def _save_facts(db: Session, ev: EvidenceFile, facts: list[dict], visual: bool = False) -> None:
    for f in facts:
        db.add(ExtractedFact(case_id=ev.case_id, evidence_id=ev.id, fact_type=f["fact_type"],
                             value=f["value"], statement=f.get("statement"),
                             source_ref=f["source_ref"], is_visual_observation=visual,
                             confidence=f.get("confidence")))


def _clear_previous(db: Session, ev: EvidenceFile) -> None:
    db.execute(delete(ExtractedFact).where(ExtractedFact.evidence_id == ev.id))
    db.execute(delete(AudioTranscription).where(AudioTranscription.evidence_id == ev.id))
    db.execute(delete(ImageObservation).where(ImageObservation.evidence_id == ev.id))
    ev.extracted_text = None


def _process_text(db: Session, ev: EvidenceFile, path: Path) -> None:
    units, full_text = text_extract.read_units(path, ev.original_filename, ocr=ocr_text)
    if not units:
        raise ProcessingError("No readable text was found in this document.")
    ev.extracted_text = full_text
    _save_facts(db, ev, _extract(units))


def _process_audio(db: Session, ev: EvidenceFile, path: Path) -> None:
    segments, full_text, label = audio.transcribe(path)
    db.add(AudioTranscription(evidence_id=ev.id, segments=segments, full_text=full_text,
                              model_name=label))
    ev.extracted_text = full_text
    _save_facts(db, ev, _extract(audio.units_from_segments(ev.original_filename, segments)))


def _process_image(db: Session, ev: EvidenceFile, path: Path) -> str | None:
    name = ev.original_filename
    res = image.analyse(path)
    facts = []

    for i, det in enumerate(res["detections"], start=1):
        pct = round(det["confidence"] * 100)
        db.add(ImageObservation(evidence_id=ev.id, kind="detection", label=det["label"],
                                text=f"{det['label']} (model confidence {pct}%)",
                                confidence=det["confidence"], bbox=det["bbox"],
                                model_name=f"YOLO {config.YOLO_MODEL} (pretrained)"))
        facts.append({"fact_type": "object", "value": det["label"], "confidence": det["confidence"],
                      "statement": f"Automated detection suggests the photograph may show: {det['label']}",
                      "source_ref": f"{name}, detection {i}"})

    if res["caption"]:
        db.add(ImageObservation(evidence_id=ev.id, kind="description", label="caption",
                                text=res["caption"],
                                model_name=f"{config.CAPTION_MODEL} (pretrained)"))
        facts.append({"fact_type": "description", "value": res["caption"],
                      "statement": f"Automated image description: {res['caption']}",
                      "source_ref": f"{name}, description"})

    ocr_value, ocr_conf = res["ocr"]
    if ocr_value:
        db.add(ImageObservation(evidence_id=ev.id, kind="ocr", label="visible text", text=ocr_value,
                                confidence=ocr_conf, model_name="EasyOCR (pretrained)"))
        ev.extracted_text = ocr_value
        ocr_facts = _extract([{"ref": f"{name}, visible text", "text": ocr_value}])
        for f in ocr_facts:
            f["confidence"] = ocr_conf
        facts.extend(ocr_facts)

    if res["capture_time"]:
        db.add(ImageObservation(evidence_id=ev.id, kind="metadata", label="capture_time",
                                text=res["capture_time"], model_name="EXIF metadata"))

    _save_facts(db, ev, facts, visual=True)
    return "Partly completed. " + " ".join(res["errors"]) if res["errors"] else None


def run(evidence_id: str) -> None:
    """Entry point for the background task. Never raises."""
    with _JOB_LOCK:
        db = SessionLocal()
        try:
            _run(db, evidence_id)
        except Exception:
            logger.exception("Unexpected failure while processing %s", evidence_id)
            db.rollback()
            _mark(db, evidence_id, "failed", "Processing failed unexpectedly. See the server log.")
        finally:
            db.close()


def _mark(db: Session, evidence_id: str, status: str, note: str | None) -> None:
    ev = db.get(EvidenceFile, evidence_id)
    if ev is not None:
        ev.processing_status = status
        ev.processing_error = note
        db.commit()


def _run(db: Session, evidence_id: str) -> None:
    ev = db.get(EvidenceFile, evidence_id)
    if ev is None:
        return
    case_id = ev.case_id
    ev.processing_status = "processing"
    ev.processing_error = None
    db.commit()

    root = config.UPLOAD_DIR.resolve()
    path = (root / ev.stored_path).resolve()
    try:
        if not path.is_relative_to(root) or not path.is_file():
            raise ProcessingError("The stored file is missing.")
        _clear_previous(db, ev)
        note = None
        if ev.category == "text":
            _process_text(db, ev, path)
        elif ev.category == "audio":
            _process_audio(db, ev, path)
        else:
            note = _process_image(db, ev, path)
        ev.processing_status = "processed"
        ev.processing_error = note
        db.commit()
        findings.after_evidence_change(db, case_id)
    except ProcessingError as exc:
        db.rollback()
        logger.warning("Processing failed for %s: %s", evidence_id, exc)
        _mark(db, evidence_id, "failed", str(exc)[:900])
        findings.after_evidence_change(db, case_id)


def apply_transcript_corrections(db: Session, ev: EvidenceFile, tr: AudioTranscription,
                                 edits: dict[int, str]) -> None:
    """Apply per-segment corrections (keeping the original text and timestamps), then re-extract facts."""
    segments = [dict(s) for s in tr.segments]
    for index, text in edits.items():
        seg = segments[index]
        text = " ".join(text.split())
        seg["corrected"] = text if text and text != seg["text"].strip() else None
    units = audio.units_from_segments(ev.original_filename, segments)
    facts = _extract(units)  # extract first so a missing model leaves the stored data untouched

    tr.segments = segments
    tr.corrected_text = " ".join(audio.effective_text(s) for s in segments)
    ev.extracted_text = tr.corrected_text
    db.execute(delete(ExtractedFact).where(ExtractedFact.evidence_id == ev.id))
    _save_facts(db, ev, facts)
    db.commit()
    findings.after_evidence_change(db, ev.case_id)


def reset_interrupted_jobs() -> int:
    """Called at startup: jobs left 'queued' or 'processing' by a restart cannot continue."""
    db = SessionLocal()
    try:
        rows = db.scalars(select(EvidenceFile).where(
            EvidenceFile.processing_status.in_(("queued", "processing")))).all()
        for ev in rows:
            ev.processing_status = "failed"
            ev.processing_error = "Processing was interrupted by a server restart. Please process it again."
        db.commit()
        return len(rows)
    finally:
        db.close()
