"""Database layer for Phases 6 and 7: store, refresh and review cross-reference and gap findings."""
import logging
import threading
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .ai import crossref, gaps
from .models import (Case, ContradictionResult, EvidenceFile, ExtractedFact, LogicalGap, MissingInformation,
                     ModelVersion, new_id)

logger = logging.getLogger("egf.findings")
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class AnalysisBusy(Exception):
    pass


def _case_lock(case_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(case_id, threading.Lock())


def fact_rows(db: Session, case_id: str, processed_only: bool = True) -> list[dict]:
    """Facts of the case as plain dicts. Facts of files that are not 'processed' are ignored."""
    q = select(ExtractedFact).where(ExtractedFact.case_id == case_id)
    rows = db.scalars(q).all()
    if processed_only:
        ok = set(db.scalars(select(EvidenceFile.id).where(
            EvidenceFile.case_id == case_id, EvidenceFile.processing_status == "processed")))
        rows = [r for r in rows if r.evidence_id in ok]
    return [{"id": r.id, "evidence_id": r.evidence_id, "fact_type": r.fact_type, "value": r.value,
             "statement": r.statement, "source_ref": r.source_ref,
             "is_visual_observation": r.is_visual_observation} for r in rows]


def _existing(db: Session, case_id: str) -> list[ContradictionResult]:
    return list(db.scalars(select(ContradictionResult).where(ContradictionResult.case_id == case_id)))


def _plan_rows(rows):
    return [{"id": r.id, "pair_key": r.pair_key, "review_status": r.review_status, "is_stale": r.is_stale,
             "model_version_id": r.model_version_id} for r in rows]


def _apply_stale_plan(db: Session, plan: dict) -> None:
    if plan["delete"] or plan["duplicates_removed"]:
        db.execute(delete(ContradictionResult).where(
            ContradictionResult.id.in_(plan["delete"] + plan["duplicates_removed"])))
    if plan["mark_stale"]:
        db.execute(update(ContradictionResult).where(ContradictionResult.id.in_(plan["mark_stale"]))
                   .values(is_stale=True))
    if plan["unstale"]:
        db.execute(update(ContradictionResult).where(ContradictionResult.id.in_(plan["unstale"]))
                   .values(is_stale=False))


def refresh_stale(db: Session, case_id: str) -> dict:
    """Bring stored cross-reference results in line with the current evidence, without running the model.

    Call after evidence is deleted, re-processed or corrected. Pending results whose statements no longer exist are
    removed; reviewed ones are kept and flagged stale so a reviewer's decision is never lost.
    """
    units = crossref.build_units(fact_rows(db, case_id))
    pairs = crossref.candidate_pairs(units)
    plan = crossref.plan_sync(_plan_rows(_existing(db, case_id)), pairs, "__unchanged__")
    plan["reclassify"] = []  # the model is not run here
    _apply_stale_plan(db, plan)
    db.commit()
    return {"removed": len(plan["delete"]), "marked_stale": len(plan["mark_stale"]),
            "restored": len(plan["unstale"])}


def active_model_row(db: Session) -> ModelVersion | None:
    return db.scalar(select(ModelVersion).where(ModelVersion.is_active.is_(True)))


def run_cross_reference(db: Session, case: Case, classifier, model_row: ModelVersion) -> dict:
    """Analyse the whole case. `classifier` needs .predict(list[(a, b)]) -> list[{label, score}]."""
    lock = _case_lock(case.id)
    if not lock.acquire(blocking=False):
        raise AnalysisBusy("Cross-referencing is already running for this case.")
    try:
        units = crossref.build_units(fact_rows(db, case.id))
        pairs = crossref.candidate_pairs(units)
        by_key = {p["key"]: p for p in pairs}
        rows = _existing(db, case.id)
        plan = crossref.plan_sync(_plan_rows(rows), pairs, model_row.id)
        _apply_stale_plan(db, plan)

        to_run = list(plan["insert"])
        row_by_id = {r.id: r for r in rows}
        reclass_rows = {row_by_id[i].pair_key: row_by_id[i] for i in plan["reclassify"]}
        to_run += list(reclass_rows)
        results = classifier.predict([(by_key[k]["a"]["statement"], by_key[k]["b"]["statement"]) for k in to_run]) \
            if to_run else []

        inserted = updated = 0
        for key, res in zip(to_run, results):
            pair = by_key[key]
            label, score = res["label"], res.get("score")
            if key in reclass_rows:
                row = reclass_rows[key]
                row.predicted_label, row.confidence = label, score
                row.explanation = crossref.explanation(label, score or 0.0)
                row.model_version_id = model_row.id
                updated += 1
            else:
                db.add(ContradictionResult(
                    id=new_id(), case_id=case.id, category=pair["category"],
                    statement_a=pair["a"]["statement"], statement_b=pair["b"]["statement"],
                    source_a=pair["a"]["source_ref"], source_b=pair["b"]["source_ref"],
                    predicted_label=label, confidence=score,
                    explanation=crossref.explanation(label, score or 0.0),
                    model_version_id=model_row.id, pair_key=key, is_stale=False))
                inserted += 1
        db.commit()
        counts: dict[str, int] = {}
        for r in _existing(db, case.id):
            if not r.is_stale:
                counts[r.predicted_label] = counts.get(r.predicted_label, 0) + 1
        return {"pairs_considered": len(pairs), "new": inserted, "reclassified": updated,
                "unchanged": len(plan["keep"]), "removed_stale": len(plan["delete"]) + len(plan["duplicates_removed"]),
                "flagged_stale": len(plan["mark_stale"]), "model_version": model_row.version, "by_label": counts}
    finally:
        lock.release()


def contradiction_out(r: ContradictionResult, model_versions: dict[str, str] | None = None) -> dict:
    return {"id": r.id, "category": r.category, "statement_a": r.statement_a, "statement_b": r.statement_b,
            "source_a": r.source_a, "source_b": r.source_b, "label": r.predicted_label,
            "confidence": r.confidence, "explanation": r.explanation, "review_status": r.review_status,
            "is_stale": bool(r.is_stale), "reviewer_note": r.reviewer_note,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            "model_version": (model_versions or {}).get(r.model_version_id)}


# ------------------------------------------------------------------------ Phase 7
def run_gap_analysis(db: Session, case: Case) -> dict:
    facts = fact_rows(db, case.id)
    evidence = [{"id": e.id, "filename": e.original_filename, "category": e.category,
                 "status": e.processing_status}
                for e in db.scalars(select(EvidenceFile).where(EvidenceFile.case_id == case.id))]
    missing = gaps.find_missing_information(facts, evidence, case.incident_date)
    logical = gaps.find_logical_gaps(facts)

    summary = {}
    for model, items, field in ((MissingInformation, missing, "missing"), (LogicalGap, logical, "gaps")):
        existing = list(db.scalars(select(model).where(model.case_id == case.id)))
        current = {i["item_key"]: i for i in items}
        seen: set[str] = set()
        added = removed = flagged = restored = 0
        for row in existing:
            key = row.item_key
            if key is None:
                continue
            if key in current and key not in seen:
                seen.add(key)
                if row.is_stale:
                    row.is_stale = False
                    restored += 1
            elif key in current:  # duplicate row for a key already kept
                if row.review_status == "pending":
                    db.delete(row)
                    removed += 1
            elif row.review_status == "pending":
                db.delete(row)
                removed += 1
            elif not row.is_stale:
                row.is_stale = True  # reviewed finding whose cause has gone: keep the decision, hide the finding
                flagged += 1
        for key, item in current.items():
            if key in seen:
                continue
            if model is MissingInformation:
                db.add(MissingInformation(case_id=case.id, category=item["category"], explanation=item["explanation"],
                                          source_ref=item["source_ref"], suggested_question=item["suggested_question"],
                                          item_key=key))
            else:
                db.add(LogicalGap(case_id=case.id, gap_type=item["gap_type"], description=item["description"],
                                  related_statements=item["related"], reasoning=item["reasoning"], item_key=key))
            added += 1
        summary[field] = {"total": len(current), "new": added, "removed": removed, "flagged_stale": flagged,
                          "restored": restored}
    db.commit()
    return summary


def mark_reviewed(db: Session, row, user_id: str, status: str, note: str | None) -> None:
    row.review_status = status
    row.reviewer_note = (note or "").strip() or None
    row.reviewed_by = user_id if status != "pending" else None
    row.reviewed_at = datetime.now(timezone.utc) if status != "pending" else None
    db.commit()


def after_evidence_change(db: Session, case_id: str) -> None:
    """Keep stored findings consistent after evidence is processed, corrected or deleted. Never raises.

    Cross-reference results are reconciled without running the model; gap findings are recomputed (cheap and
    rule-based) only for cases that already have them. Reviewed items are preserved by both steps.
    """
    try:
        refresh_stale(db, case_id)
        case = db.get(Case, case_id)
        if case is not None and (db.scalar(select(MissingInformation.id).where(MissingInformation.case_id == case_id).limit(1))
                                 or db.scalar(select(LogicalGap.id).where(LogicalGap.case_id == case_id).limit(1))):
            run_gap_analysis(db, case)
    except Exception:
        db.rollback()
        logger.exception("Could not refresh findings for case %s", case_id)
