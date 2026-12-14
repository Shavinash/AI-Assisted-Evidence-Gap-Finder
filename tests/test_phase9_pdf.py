import subprocess
import tempfile
import unittest
from pathlib import Path

from backend import pdf_report


def snapshot(findings=True, facts=60, title="CASE <b>1</b> & Co"):
    ev = [{"id": "e1", "filename": "statement.pdf", "category": "text", "size_bytes": 2048, "sha256": "a" * 64,
           "uploaded_at": "2026-11-01T00:00:00+00:00", "status": "processed", "note": None,
           "facts": [{"fact_type": "date", "value": f"{i} March 2026 <script>x</script>", "statement": "s",
                      "source_ref": "statement.pdf p.1", "is_visual_observation": i % 5 == 0, "confidence": None}
                     for i in range(1, facts + 1)], "transcription": None, "observations": []}]
    f = {"available": True, "analysis_run": {"cross_reference": True, "gap_analysis": True}, "model_versions": ["t4_full_1epoch"],
         "contradictions": [{"category": "date", "statement_a": "The meeting was on 5 March.", "statement_b": "It was on 9 March.",
                             "source_a": "a p.1", "source_b": "b @00:41", "label": "contradiction", "confidence": 0.91,
                             "explanation": "", "review_status": "confirmed", "reviewer_note": "checked", "model_version": "t4_full_1epoch"}],
         "missing_information": [{"category": "no_times", "explanation": "No time stated.", "source_ref": None,
                                  "suggested_question": "At what time?", "review_status": "pending"}],
         "logical_gaps": [{"gap_type": "location_conflict", "description": "X in A and B.", "related": [{"text": "s", "source": "f"}],
                           "reasoning": "Rule-based check.", "review_status": "pending"}]} if findings else \
        {"available": False, "contradictions": [], "missing_information": [], "logical_gaps": []}
    return {"title": "Evidence Gap Report", "generated_at": "2026-11-22T10:00:00+00:00",
            "generated_by": {"name": "Test", "email": "t@example.com"},
            "case": {"title": title, "reference_number": "CASE-1", "description": "d", "incident_date": None},
            "summary": {"total_evidence": 1, "documents": 1, "audio": 0, "images": 0, "processed": 1, "facts_total": facts, "facts_by_type": {}},
            "evidence": ev, "findings": f, "disclaimer": "AI-assisted."}


def text_of(data: bytes) -> str:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "x.pdf"
        p.write_bytes(data)
        return subprocess.run(["pdftotext", str(p), "-"], capture_output=True, text=True).stdout


class Pdf(unittest.TestCase):
    def test_is_a_pdf_with_expected_content(self):
        data = pdf_report.build_pdf(snapshot(), "rid-1")
        self.assertTrue(data.startswith(b"%PDF-"))
        t = text_of(data)
        for needle in ("Evidence Gap Report", "Human verification required", "The meeting was on 5 March.",
                       "At what time?", "location_conflict", "t4_full_1epoch", "rid-1", "Reviewer sign-off"):
            self.assertIn(needle, t)

    def test_markup_in_evidence_is_shown_as_text_not_interpreted(self):
        t = text_of(pdf_report.build_pdf(snapshot(), "rid-1"))
        self.assertIn("<script>x</script>", t)
        self.assertIn("<b>1</b>", t)

    def test_old_snapshot_without_findings_renders(self):
        t = text_of(pdf_report.build_pdf(snapshot(findings=False), "rid-2"))
        self.assertIn("before cross-referencing and gap analysis existed", t)

    def test_long_fact_lists_are_capped_with_a_note(self):
        t = text_of(pdf_report.build_pdf(snapshot(facts=200), "rid-3"))
        self.assertIn("160 further item(s) are in the HTML report", t)

    def test_empty_case_renders(self):
        s = snapshot(findings=False, facts=0)
        s["evidence"], s["summary"]["total_evidence"] = [], 0
        self.assertTrue(pdf_report.build_pdf(s, "rid-4").startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
