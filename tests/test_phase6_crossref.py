import unittest

from backend.ai import crossref as c


def fact(ev, ftype, value, statement, ref=None, visual=False):
    return {"evidence_id": ev, "fact_type": ftype, "value": value, "statement": statement,
            "source_ref": ref or f"{ev}.txt", "is_visual_observation": visual}


A = "The meeting with Ravi Kumar was on 5 March 2024 in Chennai."
B = "The meeting with Ravi Kumar took place on 9 March 2024 in Chennai."
FACTS = [fact("e1", "person", "Ravi Kumar", A), fact("e1", "date", "5 March 2024", A), fact("e1", "location", "Chennai", A),
         fact("e2", "person", "Ravi Kumar", B), fact("e2", "date", "9 March 2024", B), fact("e2", "location", "Chennai", B)]


class Units(unittest.TestCase):
    def test_visual_observations_are_never_paired(self):
        facts = FACTS + [fact("e3", "description", "a man holding a phone", "Automated image description: a man holding a phone", visual=True),
                         fact("e3", "object", "phone", "Automated detection suggests the photograph may show: phone", visual=True)]
        units = c.build_units(facts)
        self.assertEqual({u["evidence_id"] for u in units}, {"e1", "e2"})
        self.assertTrue(all(p["a"]["evidence_id"] != "e3" and p["b"]["evidence_id"] != "e3" for p in c.candidate_pairs(units)))

    def test_short_or_sentence_less_facts_are_dropped(self):
        units = c.build_units([fact("e1", "date", "5 March", "On 5 March"), fact("e1", "date", "5 March", None)])
        self.assertEqual(units, [])


class Pairs(unittest.TestCase):
    def test_cross_source_pair_is_built_with_date_category(self):
        pairs = c.candidate_pairs(c.build_units(FACTS))
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["category"], "date")
        self.assertNotEqual(pairs[0]["a"]["evidence_id"], pairs[0]["b"]["evidence_id"])

    def test_same_file_statements_are_not_paired(self):
        facts = [fact("e1", "date", "5 March 2024", A), fact("e1", "date", "9 March 2024", B)]
        self.assertEqual(c.candidate_pairs(c.build_units(facts)), [])

    def test_unrelated_statements_are_not_paired(self):
        facts = [fact("e1", "date", "5 March 2024", "The invoice was posted on 5 March 2024 from Mumbai."),
                 fact("e2", "person", "Priya", "Priya enjoys swimming every Sunday morning.")]
        self.assertEqual(c.candidate_pairs(c.build_units(facts)), [])

    def test_identical_statements_are_not_paired(self):
        facts = [fact("e1", "date", "5 March 2024", A), fact("e2", "date", "5 March 2024", A.lower())]
        self.assertEqual(c.candidate_pairs(c.build_units(facts)), [])

    def test_pair_key_is_order_independent_and_stable(self):
        u = c.build_units(FACTS)
        self.assertEqual(c.pair_key(u[0], u[1]), c.pair_key(u[1], u[0]))
        self.assertEqual(c.pair_key(u[0], u[1]), c.pair_key(c.build_units(FACTS)[0], c.build_units(FACTS)[1]))

    def test_max_pairs_cap(self):
        facts = []
        for i in range(30):
            facts.append(fact("e1", "date", "5 March", f"Ravi Kumar met Anita Rao in Chennai on 5 March visit number {i}."))
            facts.append(fact("e2", "date", "6 March", f"Ravi Kumar met Anita Rao in Chennai on 6 March visit number {i}."))
        self.assertEqual(len(c.candidate_pairs(c.build_units(facts), max_pairs=25)), 25)


def row(i, key, status="pending", stale=False, model="m1"):
    return {"id": i, "pair_key": key, "review_status": status, "is_stale": stale, "model_version_id": model}


class Sync(unittest.TestCase):
    def pairs(self, *keys):
        return [{"key": k} for k in keys]

    def test_new_pairs_are_inserted(self):
        self.assertEqual(c.plan_sync([], self.pairs("a", "b"), "m1")["insert"], ["a", "b"])

    def test_reanalysis_does_not_duplicate(self):
        p = c.plan_sync([row("1", "a")], self.pairs("a"), "m1")
        self.assertEqual((p["insert"], p["keep"]), ([], ["1"]))

    def test_removed_pending_result_is_deleted(self):
        self.assertEqual(c.plan_sync([row("1", "a")], [], "m1")["delete"], ["1"])

    def test_removed_reviewed_result_is_kept_and_flagged_never_deleted(self):
        p = c.plan_sync([row("1", "a", "confirmed"), row("2", "b", "dismissed")], [], "m1")
        self.assertEqual(p["delete"], [])
        self.assertEqual(sorted(p["mark_stale"]), ["1", "2"])

    def test_reviewed_result_survives_model_change(self):
        p = c.plan_sync([row("1", "a", "confirmed", model="old")], self.pairs("a"), "new")
        self.assertEqual((p["reclassify"], p["keep"]), ([], ["1"]))

    def test_pending_result_is_reclassified_for_a_new_model(self):
        self.assertEqual(c.plan_sync([row("1", "a", "pending", model="old")], self.pairs("a"), "new")["reclassify"], ["1"])

    def test_stale_reviewed_result_returns_when_evidence_returns(self):
        p = c.plan_sync([row("1", "a", "confirmed", stale=True)], self.pairs("a"), "m1")
        self.assertEqual(p["unstale"], ["1"])

    def test_already_stale_reviewed_result_is_not_flagged_again(self):
        self.assertEqual(c.plan_sync([row("1", "a", "confirmed", stale=True)], [], "m1")["mark_stale"], [])

    def test_duplicate_pending_rows_are_removed_reviewed_one_wins(self):
        p = c.plan_sync([row("1", "a", "pending"), row("2", "a", "confirmed")], self.pairs("a"), "m1")
        self.assertEqual(p["duplicates_removed"], ["1"])
        self.assertEqual(p["keep"], ["2"])

    def test_legacy_rows_without_key_are_left_alone(self):
        p = c.plan_sync([row("1", None)], [], "m1")
        self.assertEqual((p["delete"], p["mark_stale"]), ([], []))

    def test_corrected_evidence_changes_key_so_old_reviewed_row_goes_stale(self):
        corrected = [dict(f) for f in FACTS]
        for f in corrected:
            if f["evidence_id"] == "e2":
                f["statement"] = f["statement"].replace("9 March", "5 March")
        old = c.candidate_pairs(c.build_units(FACTS))
        new = c.candidate_pairs(c.build_units(corrected))
        self.assertNotEqual(old[0]["key"], new[0]["key"])
        p = c.plan_sync([row("1", old[0]["key"], "confirmed")], new, "m1")
        self.assertEqual((p["mark_stale"], p["insert"]), (["1"], [new[0]["key"]]))


class Explanation(unittest.TestCase):
    def test_explanation_reports_real_output_and_disclaims_truth(self):
        text = c.explanation("contradiction", 0.9137)
        self.assertIn("contradiction", text)
        self.assertIn("0.91", text)
        self.assertIn("not a calibrated probability", text)
        self.assertIn("does not decide which statement is true", text)


if __name__ == "__main__":
    unittest.main()
