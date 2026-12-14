import hashlib
import logging
import os
import re
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config, findings
from ..audit import log_action
from ..database import get_db
from ..deps import get_current_user
from ..models import EvidenceFile, User
from .cases import get_owned_case

logger = logging.getLogger("egf.evidence")
router = APIRouter(tags=["evidence"])

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ALLOWED = {
    ".pdf": ("text", "application/pdf"),
    ".docx": ("text", DOCX_MIME),
    ".txt": ("text", "text/plain"),
    ".wav": ("audio", "audio/wav"),
    ".mp3": ("audio", "audio/mpeg"),
    ".m4a": ("audio", "audio/mp4"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
}
CHUNK = 1024 * 1024
MAX_FILES_PER_REQUEST = 20


class UploadError(Exception):
    pass


def _clean_name(raw: str | None) -> str:
    name = Path((raw or "").replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:255]


def _check_signature(ext: str, path: Path) -> None:
    """Reject files whose content does not match their extension."""
    with open(path, "rb") as fh:
        head = fh.read(8192)
    ok = False
    if ext == ".pdf":
        ok = head.startswith(b"%PDF-")
    elif ext == ".docx":
        try:
            with zipfile.ZipFile(path) as z:
                ok = head.startswith(b"PK") and "word/document.xml" in z.namelist()
        except zipfile.BadZipFile:
            ok = False
    elif ext == ".txt":
        ok = b"\x00" not in head
    elif ext == ".png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".jpg", ".jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == ".wav":
        ok = head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    elif ext == ".mp3":
        ok = head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    elif ext == ".m4a":
        ok = head[4:8] == b"ftyp"
    if not ok:
        raise UploadError(f"The file content does not look like a valid {ext} file.")


def _ev_out(ev: EvidenceFile) -> dict:
    return {
        "id": ev.id,
        "case_id": ev.case_id,
        "category": ev.category,
        "original_filename": ev.original_filename,
        "mime_type": ev.mime_type,
        "size_bytes": ev.size_bytes,
        "sha256": ev.sha256,
        "processing_status": ev.processing_status,
        "processing_error": ev.processing_error,
        "uploaded_at": ev.uploaded_at.isoformat() if ev.uploaded_at else None,
    }


def _owned_evidence(db: Session, user: User, evidence_id: str) -> EvidenceFile:
    ev = db.get(EvidenceFile, evidence_id)
    if ev is None or ev.case.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evidence not found.")
    return ev


def _stored_file(ev: EvidenceFile) -> Path:
    root = config.UPLOAD_DIR.resolve()
    path = (root / ev.stored_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The stored file is missing.")
    return path


def _store_one(db: Session, case, user: User, upload: UploadFile, case_dir: Path) -> EvidenceFile:
    name = _clean_name(upload.filename)
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise UploadError("Unsupported file type. Allowed: " + ", ".join(sorted(ALLOWED)))
    category, mime = ALLOWED[ext]
    max_bytes = config.MAX_UPLOAD_MB * 1024 * 1024

    tmp = case_dir / f".{uuid.uuid4().hex}.part"
    final = case_dir / f"{uuid.uuid4().hex}{ext}"
    digest = hashlib.sha256()
    size = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = upload.file.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise UploadError(f"File exceeds the {config.MAX_UPLOAD_MB} MB limit.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadError("The file is empty.")
        _check_signature(ext, tmp)
        sha = digest.hexdigest()
        dup = db.scalar(select(EvidenceFile).where(EvidenceFile.case_id == case.id,
                                                   EvidenceFile.sha256 == sha))
        if dup is not None:
            raise UploadError(f'Identical to the already uploaded file "{dup.original_filename}".')
        os.replace(tmp, final)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    ev = EvidenceFile(case_id=case.id, uploaded_by=user.id, category=category,
                      original_filename=name, stored_path=f"{case.id}/{final.name}",
                      mime_type=mime, size_bytes=size, sha256=sha)
    try:
        db.add(ev)
        db.commit()
    except Exception:
        db.rollback()
        final.unlink(missing_ok=True)
        raise
    return ev


@router.get("/api/upload-config")
def upload_config(user: User = Depends(get_current_user)):
    return {
        "extensions": {ext: cat for ext, (cat, _) in ALLOWED.items()},
        "max_mb": config.MAX_UPLOAD_MB,
        "max_files": MAX_FILES_PER_REQUEST,
    }


@router.post("/api/cases/{case_id}/evidence")
def upload_evidence(case_id: str, request: Request, files: list[UploadFile] = File(...),
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    case = get_owned_case(db, user, case_id)
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Please upload at most {MAX_FILES_PER_REQUEST} files at a time.")
    case_dir = config.UPLOAD_DIR / case.id
    case_dir.mkdir(parents=True, exist_ok=True)

    uploaded, errors = [], []
    for f in files:
        try:
            ev = _store_one(db, case, user, f, case_dir)
            uploaded.append(_ev_out(ev))
            log_action(db, request, user.id, "evidence_upload", "evidence", ev.id,
                       detail=f"{ev.original_filename} sha256={ev.sha256}")
        except UploadError as e:
            errors.append({"filename": _clean_name(f.filename) or "(unnamed)", "error": str(e)})
        except Exception:
            logger.exception("Unexpected error while storing %s", f.filename)
            errors.append({"filename": _clean_name(f.filename) or "(unnamed)",
                           "error": "The file could not be saved."})
        finally:
            f.file.close()
    return {"uploaded": uploaded, "errors": errors}


@router.get("/api/cases/{case_id}/evidence")
def list_evidence(case_id: str, category: str | None = Query(None, pattern="^(text|audio|image)$"),
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_owned_case(db, user, case_id)
    stmt = select(EvidenceFile).where(EvidenceFile.case_id == case_id)
    if category:
        stmt = stmt.where(EvidenceFile.category == category)
    return [_ev_out(e) for e in db.scalars(stmt.order_by(EvidenceFile.uploaded_at.desc())).all()]


@router.get("/api/evidence/{evidence_id}")
def get_evidence(evidence_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    data = _ev_out(ev)
    data["case_title"] = ev.case.title
    return data


@router.get("/api/evidence/{evidence_id}/file")
def get_evidence_file(evidence_id: str, request: Request, download: bool = False,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    path = _stored_file(ev)
    inline_ok = ev.mime_type != DOCX_MIME and not download
    media = "text/plain; charset=utf-8" if ev.mime_type == "text/plain" else ev.mime_type
    if download:
        log_action(db, request, user.id, "evidence_download", "evidence", ev.id)
    return FileResponse(
        path, media_type=media, filename=ev.original_filename,
        content_disposition_type="inline" if inline_ok else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.delete("/api/evidence/{evidence_id}")
def delete_evidence(evidence_id: str, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    ev = _owned_evidence(db, user, evidence_id)
    stored = config.UPLOAD_DIR / ev.stored_path
    name, sha, case_id = ev.original_filename, ev.sha256, ev.case_id
    db.delete(ev)
    db.commit()
    findings.after_evidence_change(db, case_id)
    log_action(db, request, user.id, "evidence_delete", "evidence", evidence_id,
               detail=f"{name} sha256={sha}")
    try:
        stored.unlink(missing_ok=True)
    except OSError:
        logger.exception("Could not remove stored file %s", stored)
    return {"detail": "Evidence deleted."}
