"""Phase 8: turning approved reviewer feedback into a training supplement, and running administrator-started retraining.

Nothing here runs automatically. An administrator approves feedback, starts a run, and separately activates the
resulting model; activation is refused unless the evaluation gate is passed. The currently active model is never
retrained in place, replaced or deactivated by a retraining run.
"""
import logging
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update

from . import config
from .database import SessionLocal
from .retrain_data import *  # noqa: F401,F403  (pure helpers live in retrain_data)
from .retrain_data import FEEDBACK_DIR, LABELS, MODELS_DIR, PREPARED_DIR  # noqa: F401
from .models import ModelVersion, RetrainingJob, UserFeedback

logger = logging.getLogger("egf.retraining")
# ---------------------------------------------------------------- background run
def _run_cmd(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=str(config.BASE_DIR), capture_output=True, text=True)
    return proc.returncode, (proc.stdout + "\n" + proc.stderr)[-4000:]


def run_job(job_id: str, feedback_ids: list[str]) -> None:
    """Train a NEW version with the original prepared data plus approved feedback, then register it (not activate)."""
    db = SessionLocal()
    try:
        job = db.get(RetrainingJob, job_id)
        extra = ["--extra-train", job.feedback_file] if job.feedback_file else []
        code, log = _run_cmd([sys.executable, "-m", "ml.train", "--version", job.version, "--epochs", str(job.epochs)] + extra)
        if code != 0:
            job.status, job.log_tail = "failed", log
        else:
            code2, log2 = _run_cmd([sys.executable, "-m", "ml.register", job.version])  # register only
            job.log_tail = (log + "\n" + log2)[-4000:]
            job.status = "registered" if code2 == 0 else "trained"
            if code2 == 0:
                row = db.scalar(select(ModelVersion).where(ModelVersion.version == job.version))
                if row is not None and feedback_ids:
                    db.execute(update(UserFeedback).where(UserFeedback.id.in_(feedback_ids))
                               .values(used_in_model_version=row.id))
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
    except Exception:
        logger.exception("Retraining job %s crashed", job_id)
        db.rollback()
        job = db.get(RetrainingJob, job_id)
        if job is not None:
            job.status, job.finished_at = "failed", datetime.now(timezone.utc)
            job.log_tail = "The retraining run stopped unexpectedly. See the server log."
            db.commit()
    finally:
        db.close()


def start_job_thread(job_id: str, feedback_ids: list[str]) -> None:
    threading.Thread(target=run_job, args=(job_id, feedback_ids), daemon=True, name=f"retrain-{job_id}").start()
