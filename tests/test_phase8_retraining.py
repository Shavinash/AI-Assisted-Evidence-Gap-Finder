import csv
import tempfile
import unittest
from pathlib import Path

from backend import retrain_data as r


class FeedbackLabel(unittest.TestCase):
    def test_correct_confirms_prediction(self):
        self.assertEqual(r.feedback_label("correct", "contradiction", None), "contradiction")

    def test_incorrect_needs_a_different_valid_label(self):
        self.assertEqual(r.feedback_label("incorrect", "contradiction", "consistent"), "consistent")
        self.assertIsNone(r.feedback_label("incorrect", "contradiction", "contradiction"))
        self.assertIsNone(r.feedback_label("incorrect", "contradiction", "maybe"))
        self.assertIsNone(r.feedback_label("incorrect", "contradiction", None))


class BuildRows(unittest.TestCase):
    def item(self, a, b, label):
        return {"statement_a": a, "statement_b": b, "label": label}

    def test_eval_pairs_never_enter_training(self):
        ev = {r.pair_id("A one.", "B one.")}
        rows, rep = r.build_training_rows([self.item("a ONE.", "b one.", "neutral"), self.item("x", "y", "neutral")], ev)
        self.assertEqual((len(rows), rep["eval_overlap"]), (1, 1))
        self.assertEqual(rows[0]["statement_a"], "x")

    def test_duplicates_collapsed_either_order(self):
        rows, rep = r.build_training_rows([self.item("x", "y", "neutral"), self.item("y", "x", "neutral")], set())
        self.assertEqual((len(rows), rep["duplicate"]), (1, 1))

    def test_conflicting_labels_are_dropped(self):
        rows, rep = r.build_training_rows([self.item("x", "y", "neutral"), self.item("y", "x", "consistent")], set())
        self.assertEqual((rows, rep["conflicting"]), ([], 1))

    def test_invalid_rows_are_dropped(self):
        rows, rep = r.build_training_rows([self.item("", "y", "neutral"), self.item("x", "y", "bogus")], set())
        self.assertEqual((rows, rep["invalid"]), ([], 2))

    def test_csv_round_trip_and_eval_loader(self):
        with tempfile.TemporaryDirectory() as d:
            rows, _ = r.build_training_rows([self.item("x", "y", "neutral")], set())
            path = r.write_feedback_csv(rows, "v1", Path(d))
            with open(path, newline="", encoding="utf-8") as fh:
                back = list(csv.DictReader(fh))
            self.assertEqual(back[0]["label"], "neutral")
            self.assertEqual(back[0]["source"], "reviewer_feedback")
            prepared = Path(d) / "prepared"
            prepared.mkdir()
            with open(prepared / "val.csv", "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["statement_a", "statement_b", "label"])
                w.writeheader()
                w.writerow({"statement_a": "P", "statement_b": "Q", "label": "neutral"})
            self.assertIn(r.pair_id("q", "p"), r.load_eval_pairs(prepared))


class Gate(unittest.TestCase):
    good = {"results": {"domain_test": {"macro_f1": 0.84}, "nli_test": {"macro_f1": 0.73}}}

    def test_good_model_passes(self):
        self.assertEqual(r.gate_failures(self.good), [])

    def test_smoke_test_refused(self):
        self.assertTrue(r.gate_failures({**self.good, "smoke_test": True}))

    def test_low_scores_and_missing_results_refused(self):
        self.assertTrue(r.gate_failures({"results": {"domain_test": {"macro_f1": 0.7}, "nli_test": {"macro_f1": 0.73}}}))
        self.assertTrue(r.gate_failures({"results": {"domain_test": {"macro_f1": 0.9}, "nli_test": {"macro_f1": 0.6}}}))
        self.assertTrue(r.gate_failures({}))

    def test_human_verified_gate_only_when_enough_examples(self):
        weak = {"macro_f1": 0.6, "n": 60}
        self.assertTrue(r.gate_failures({"results": {**self.good["results"], "domain_test_human_verified": weak}}))
        few = {"macro_f1": 0.6, "n": 20}
        self.assertEqual(r.gate_failures({"results": {**self.good["results"], "domain_test_human_verified": few}}), [])

    def test_version_names(self):
        for ok in ("feedback_v1", "t4-retrain-2", "abc"):
            self.assertTrue(r.VERSION_RE.match(ok), ok)
        for bad in ("../x", "a b", "ab", "-abc", "x" * 41, "a;rm"):
            self.assertFalse(r.VERSION_RE.match(bad), bad)


if __name__ == "__main__":
    unittest.main()
