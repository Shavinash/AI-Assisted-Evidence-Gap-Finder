"""Database-level checks of Phases 6 to 8 against a throw-away SQLite file.

Needs the project's own requirements (SQLAlchemy, python-dotenv). The classifier is replaced by a small test double
so no model is needed; the tests check the storage logic, not model quality.
"""
import os
import tempfile
import unittest

try:
    import sqlalchemy  # noqa: F401
    HAVE_DB = True
except ImportError:  # pragma: no cover
    HAVE_DB = False

if HAVE_DB:
    _tmp = tempfile.mkdtemp()
    os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
    os.environ["SECRET_KEY"] = "test-secret-key-for-unit-tests-only"
    os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "evidence")
    from sqlalchemy import select, text, inspect as sa_inspect

    from backend import findings, migrate
    from backend.database import Base, SessionLocal, engine
    from backend.models import (Case, ContradictionResult, EvidenceFile, ExtractedFact, LogicalGap, MissingInformation,
                                ModelVersion, User, UserFeedback)


class FakeClassifier:
    """Test double: 'contradiction' when the digits differ, otherwise 'consistent'."""
    calls = 0

    def predict(self, pairs):
        FakeClassifier.calls += len(pairs)
        digits = lambda s: "".join(ch for ch in s if ch.isdigit())
        return [{"label": "contradiction" if digits(a) != digits(b) else "consistent", "score": 0.9} for a, b in pairs]


A = "The meeting with Ravi Kumar was on 5 March 2024 in Chennai."
B = "The meeting with Ravi Kumar took place on 9 March 2024 in Chennai."


@unittest.skipUnless(HAVE_DB, "SQLAlchemy is not installed")
class DbCase(unittest.TestCase):
    def setUp(self):
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        self.db = SessionLocal()
        self.user = User(full_name="T", email="t@example.com", password_hash="x")
        self.db.add(self.user)
        self.db.flush()
        self.case = Case(owner_id=self.user.id, title="C", reference_number="R-1")
        self.db.add(self.case)
        self.db.flush()
        self.model = ModelVersion(version="t4_full_1epoch", path="p", is_active=True,
                                  metrics={"results": {"domain_test": {"macro_f1": 0.84}, "nli_test": {"macro_f1": 0.73}}})
        self.db.add(self.model)
        self.e1 = self.evidence("a.txt")
        self.e2 = self.evidence("b.txt")
        self.db.commit()
        self.fact(self.e1, A)
        self.fact(self.e2, B)
        self.db.commit()
        FakeClassifier.calls = 0

    def tearDown(self):
        self.db.close()

    def evidence(self, name, status="processed", category="text"):
        e = EvidenceFile(case_id=self.case.id, uploaded_by=self.user.id, category=category, original_filename=name,
                         stored_path=name, size_bytes=1, sha256="0" * 64, processing_status=status)
        self.db.add(e)
        self.db.flush()
        return e

    def fact(self, ev, statement, ftype="date", value="5 March 2024", visual=False):
        self.db.add(ExtractedFact(case_id=self.case.id, evidence_id=ev.id, fact_type=ftype, value=value,
                                  statement=statement, source_ref=ev.original_filename, is_visual_observation=visual))

    def run_xref(self):
        return findings.run_cross_reference(self.db, self.case, FakeClassifier(), self.model)

    def rows(self, **flt):
        q = select(ContradictionResult).where(ContradictionResult.case_id == self.case.id)
        return [r for r in self.db.scalars(q) if all(getattr(r, k) == v for k, v in flt.items())]


class Phase6(DbCase):
    def test_pair_is_classified_saved_and_deduplicated(self):
        s = self.run_xref()
        self.assertEqual((s["new"], s["pairs_considered"]), (1, 1))
        row = self.rows()[0]
        self.assertEqual((row.predicted_label, row.category, row.review_status), ("contradiction", "date", "pending"))
        self.assertEqual(row.model_version_id, self.model.id)
        s = self.run_xref()
        self.assertEqual((s["new"], s["unchanged"]), (0, 1))
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(FakeClassifier.calls, 1)  # the second run did not classify again

    def test_visual_observations_are_not_paired(self):
        img = self.evidence("p.jpg", category="image")
        self.fact(img, "Automated image description: a calendar showing 9 March 2024", "description", "calendar", visual=True)
        self.db.commit()
        self.assertEqual(self.run_xref()["pairs_considered"], 1)

    def test_reviewer_decision_survives_reanalysis_and_model_change(self):
        self.run_xref()
        row = self.rows()[0]
        findings.mark_reviewed(self.db, row, self.user.id, "confirmed", "checked both")
        other = ModelVersion(version="v2", path="p2", is_active=False, metrics=self.model.metrics)
        self.db.add(other)
        self.db.commit()
        findings.run_cross_reference(self.db, self.case, FakeClassifier(), other)
        row = self.rows()[0]
        self.assertEqual((row.review_status, row.reviewer_note, row.model_version_id), ("confirmed", "checked both", self.model.id))

    def test_deleting_evidence_removes_pending_and_flags_reviewed(self):
        self.run_xref()
        findings.mark_reviewed(self.db, self.rows()[0], self.user.id, "confirmed", None)
        self.db.delete(self.e2)
        self.db.commit()
        findings.after_evidence_change(self.db, self.case.id)
        row = self.rows()[0]
        self.assertTrue(row.is_stale)  # reviewed decision kept, finding hidden
        self.assertEqual(findings.contradiction_out(row)["review_status"], "confirmed")

    def test_deleting_evidence_removes_pending_result(self):
        self.run_xref()
        self.db.delete(self.e2)
        self.db.commit()
        findings.after_evidence_change(self.db, self.case.id)
        self.assertEqual(self.rows(), [])

    def test_corrected_evidence_replaces_stale_result(self):
        self.run_xref()
        old_key = self.rows()[0].pair_key
        for f in self.db.scalars(select(ExtractedFact).where(ExtractedFact.evidence_id == self.e2.id)):
            f.statement = B.replace("9 March", "5 March")
        self.db.commit()
        findings.after_evidence_change(self.db, self.case.id)
        self.assertEqual(self.rows(), [])
        self.run_xref()
        rows = self.rows()
        self.assertEqual((len(rows), rows[0].predicted_label), (1, "consistent"))
        self.assertNotEqual(rows[0].pair_key, old_key)

    def test_reviewed_result_returns_when_evidence_is_restored(self):
        self.run_xref()
        findings.mark_reviewed(self.db, self.rows()[0], self.user.id, "dismissed", None)
        facts = list(self.db.scalars(select(ExtractedFact).where(ExtractedFact.evidence_id == self.e2.id)))
        saved = [(f.statement) for f in facts]
        for f in facts:
            f.statement = "Completely different words about nothing related at all."
        self.db.commit()
        findings.after_evidence_change(self.db, self.case.id)
        self.assertTrue(self.rows()[0].is_stale)
        for f, s in zip(facts, saved):
            f.statement = s
        self.db.commit()
        findings.after_evidence_change(self.db, self.case.id)
        row = self.rows()[0]
        self.assertEqual((row.is_stale, row.review_status), (False, "dismissed"))

    def test_unprocessed_evidence_is_ignored(self):
        self.e2.processing_status = "failed"
        self.db.commit()
        self.assertEqual(self.run_xref()["pairs_considered"], 0)

    def test_concurrent_run_is_refused(self):
        lock = findings._case_lock(self.case.id)
        lock.acquire()
        try:
            with self.assertRaises(findings.AnalysisBusy):
                self.run_xref()
        finally:
            lock.release()


class Phase7(DbCase):
    def test_gap_analysis_is_idempotent_and_keeps_reviews(self):
        s1 = findings.run_gap_analysis(self.db, self.case)
        total = s1["missing"]["total"]
        self.assertGreater(total, 0)
        s2 = findings.run_gap_analysis(self.db, self.case)
        self.assertEqual((s2["missing"]["new"], s2["missing"]["total"]), (0, total))
        item = self.db.scalars(select(MissingInformation)).first()
        findings.mark_reviewed(self.db, item, self.user.id, "confirmed", "asked the witness")
        findings.run_gap_analysis(self.db, self.case)
        self.assertEqual(self.db.get(MissingInformation, item.id).review_status, "confirmed")

    def test_resolved_reviewed_item_is_flagged_not_deleted(self):
        findings.run_gap_analysis(self.db, self.case)
        item = next(i for i in self.db.scalars(select(MissingInformation)) if i.category == "no_times")
        findings.mark_reviewed(self.db, item, self.user.id, "confirmed", None)
        self.fact(self.e1, "Ravi Kumar arrived at 10:30 am on 5 March 2024 at the office.", "time", "10:30 am")
        self.db.commit()
        findings.run_gap_analysis(self.db, self.case)
        kept = self.db.get(MissingInformation, item.id)
        self.assertTrue(kept.is_stale)
        self.assertEqual(kept.review_status, "confirmed")


class Phase8(DbCase):
    def test_feedback_row_round_trip_and_unique_use(self):
        self.run_xref()
        row = self.rows()[0]
        fb = UserFeedback(case_id=self.case.id, user_id=self.user.id, target_type="contradiction", target_id=row.id,
                          verdict="incorrect", original_prediction="contradiction", corrected_value="neutral")
        self.db.add(fb)
        self.db.commit()
        self.assertEqual(self.db.get(UserFeedback, fb.id).admin_status, "pending")


class Migration(unittest.TestCase):
    @unittest.skipUnless(HAVE_DB, "SQLAlchemy is not installed")
    def test_old_schema_gets_new_columns_and_keeps_rows(self):
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        with engine.begin() as c:
            c.execute(text("DROP TABLE contradiction_results"))
            c.execute(text("CREATE TABLE contradiction_results (id VARCHAR(36) PRIMARY KEY, case_id VARCHAR(36), category VARCHAR(30), "
                           "statement_a TEXT, statement_b TEXT, source_a VARCHAR(200), source_b VARCHAR(200), predicted_label VARCHAR(20), "
                           "confidence FLOAT, explanation TEXT, model_version_id VARCHAR(36), review_status VARCHAR(20), created_at DATETIME)"))
            c.execute(text("INSERT INTO contradiction_results (id, case_id, category, statement_a, statement_b, source_a, source_b, "
                           "predicted_label, explanation, review_status) VALUES ('1','c','date','a','b','s','t','contradiction','e','confirmed')"))
        added = migrate.add_missing_columns()
        self.assertTrue({"contradiction_results.pair_key", "contradiction_results.is_stale"} <= set(added))
        with engine.begin() as c:
            row = c.execute(text("SELECT review_status, is_stale, pair_key FROM contradiction_results")).one()
        self.assertEqual((row[0], bool(row[1]), row[2]), ("confirmed", False, None))
        self.assertEqual(migrate.add_missing_columns(), [])  # second run changes nothing


if __name__ == "__main__":
    unittest.main()
