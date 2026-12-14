import unittest
from datetime import date

from backend.ai import gaps as g


def fact(ev, ftype, value, statement, ref=None, visual=False):
    return {"evidence_id": ev, "fact_type": ftype, "value": value, "statement": statement,
            "source_ref": ref or f"{ev}.txt", "is_visual_observation": visual}


EV = [{"id": "e1", "filename": "a.pdf", "category": "text", "status": "processed"},
      {"id": "e2", "filename": "b.mp3", "category": "audio", "status": "processed"}]


class Parsing(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(g.parse_date("5th March 2024"), (2024, 3, 5))
        self.assertEqual(g.parse_date("March 5, 2024"), (2024, 3, 5))
        self.assertEqual(g.parse_date("05/03/2024"), (2024, 3, 5))
        self.assertEqual(g.parse_date("2024-03-05"), (2024, 3, 5))
        self.assertEqual(g.parse_date("5 March"), (None, 3, 5))
        self.assertIsNone(g.parse_date("31 February 2024"))
        self.assertIsNone(g.parse_date("last week"))

    def test_times(self):
        self.assertEqual(g.parse_time("10:30 pm"), 22 * 60 + 30)
        self.assertEqual(g.parse_time("10 PM"), 22 * 60)
        self.assertEqual(g.parse_time("22:15"), 22 * 60 + 15)
        self.assertEqual(g.parse_time("12 a.m."), 0)
        self.assertIsNone(g.parse_time("25:00"))

    def test_same_date_allows_missing_year(self):
        self.assertTrue(g.same_date((None, 3, 5), (2024, 3, 5)))
        self.assertFalse(g.same_date((2023, 3, 5), (2024, 3, 5)))


class Missing(unittest.TestCase):
    def kinds(self, items):
        return {i["category"] for i in items}

    def test_questions_for_absent_facts(self):
        facts = [fact("e1", "event", "left", "The man left the building quickly after the argument.")]
        out = g.find_missing_information(facts, EV, None)
        self.assertTrue({"no_dates", "no_times", "no_locations", "no_people"} <= self.kinds(out))
        self.assertTrue(all(i["suggested_question"].endswith("?") for i in out))

    def test_nothing_missing_when_all_present(self):
        s = "Ravi Kumar was at the Chennai office on 5 March 2024 at 10:30 am."
        facts = [fact("e1", "person", "Ravi Kumar", s), fact("e1", "location", "Chennai", s),
                 fact("e1", "date", "5 March 2024", s), fact("e1", "time", "10:30 am", s)]
        self.assertEqual(self.kinds(g.find_missing_information(facts, EV[:1], None)) & {"no_dates", "no_times", "no_locations", "no_people"}, set())

    def test_incident_date_not_supported(self):
        s = "Ravi Kumar was at the Chennai office on 5 March 2024."
        facts = [fact("e1", "date", "5 March 2024", s), fact("e1", "person", "Ravi Kumar", s)]
        out = g.find_missing_information(facts, EV[:1], date(2024, 3, 9))
        self.assertIn("incident_date_not_supported", self.kinds(out))
        out = g.find_missing_information(facts, EV[:1], date(2024, 3, 5))
        self.assertNotIn("incident_date_not_supported", self.kinds(out))

    def test_failed_and_unprocessed_files_are_reported(self):
        ev = [{"id": "x", "filename": "bad.pdf", "category": "text", "status": "failed"},
              {"id": "y", "filename": "new.pdf", "category": "text", "status": "uploaded"}]
        out = g.find_missing_information([], ev, None)
        self.assertEqual(len([i for i in out if i["category"] == "evidence_not_analysed"]), 2)

    def test_unidentified_person(self):
        facts = [fact("e1", "event", "ran", "Someone ran from the shop after the alarm sounded loudly.")]
        self.assertIn("unidentified_person", self.kinds(g.find_missing_information(facts, EV, None)))

    def test_visual_observations_do_not_count_as_facts(self):
        facts = [fact("e1", "date", "5 March 2024", "Automated image description: a calendar showing 5 March 2024", visual=True)]
        self.assertEqual(g.find_missing_information(facts, EV[:1], None), [])

    def test_item_keys_are_stable_and_unique(self):
        facts = [fact("e1", "event", "left", "The man left the building quickly after the argument.")]
        a, b = g.find_missing_information(facts, EV, None), g.find_missing_information(facts, EV, None)
        self.assertEqual([i["item_key"] for i in a], [i["item_key"] for i in b])
        self.assertEqual(len({i["item_key"] for i in a}), len(a))


class Logical(unittest.TestCase):
    def placed(self, ev, who, place, when, clock, extra=""):
        s = f"{who} was at the {place} on {when} at {clock}{extra}."
        return [fact(ev, "person", who, s), fact(ev, "location", place, s), fact(ev, "date", when, s), fact(ev, "time", clock, s)]

    def test_location_conflict(self):
        facts = self.placed("e1", "Ravi Kumar", "Chennai office", "5 March 2024", "10:30 am") + \
                self.placed("e2", "Ravi Kumar", "Mumbai warehouse", "5 March 2024", "10:45 am")
        out = g.find_logical_gaps(facts, today=date(2026, 1, 1))
        self.assertEqual([x["gap_type"] for x in out], ["location_conflict"])
        self.assertEqual(len(out[0]["related"]), 2)

    def test_no_conflict_when_far_apart_in_time(self):
        facts = self.placed("e1", "Ravi Kumar", "Chennai office", "5 March 2024", "8:00 am") + \
                self.placed("e2", "Ravi Kumar", "Mumbai warehouse", "5 March 2024", "6:00 pm")
        self.assertEqual(g.find_logical_gaps(facts, today=date(2026, 1, 1)), [])

    def test_no_conflict_on_different_days_or_same_place(self):
        facts = self.placed("e1", "Ravi Kumar", "Chennai office", "5 March 2024", "10:30 am") + \
                self.placed("e2", "Ravi Kumar", "Mumbai warehouse", "6 March 2024", "10:30 am")
        self.assertEqual(g.find_logical_gaps(facts, today=date(2026, 1, 1)), [])
        facts = self.placed("e1", "Ravi Kumar", "Chennai office", "5 March 2024", "10:30 am") + \
                self.placed("e2", "Ravi Kumar", "Chennai office", "5 March 2024", "10:35 am")
        self.assertEqual(g.find_logical_gaps(facts, today=date(2026, 1, 1)), [])

    def test_future_date(self):
        s = "The payment was received on 5 March 2031 by the clerk."
        out = g.find_logical_gaps([fact("e1", "date", "5 March 2031", s)], today=date(2026, 1, 1))
        self.assertEqual([x["gap_type"] for x in out], ["future_date"])

    def test_secondhand_claim_without_own_account(self):
        s = "Meena Rao said that she saw the accused near the gate."
        out = g.find_logical_gaps([fact("e1", "person", "Meena Rao", s)], today=date(2026, 1, 1))
        self.assertEqual([x["gap_type"] for x in out], ["uncorroborated_secondhand"])

    def test_gap_text_is_cautious_and_rule_based(self):
        s = "The payment was received on 5 March 2031 by the clerk."
        out = g.find_logical_gaps([fact("e1", "date", "5 March 2031", s)], today=date(2026, 1, 1))
        self.assertIn("Rule-based check", out[0]["reasoning"])


if __name__ == "__main__":
    unittest.main()
