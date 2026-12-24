"""What code can tell about a reply, and what counts of what the writer and the reviewer hand in."""

from datetime import date
import json
from types import SimpleNamespace as Obj
import unittest

from picktwo import checks, prompts

GUIDE = """Same-day pickups close at 14:00. A refund takes 10 working days. Unused labels can be voided for 14 days with `POST /v1/labels/{label_id}/void`.
Get the PDF with `GET /v1/labels/{label_id}/pdf?format=4x6`. Members renew with `kiln refresh` and keep pots with `kiln keep BOOKING`."""
ISSUE = "Can I still use it?\nOur label for PK-4401 came on Monday. We close before 5."
KNOWN = "- Order PK-4401 has label LB-7301. It was bought on 2026-10-05."


def found(text, **more):
    return [flaw["why"] for flaw in checks.flaws(text, guide=GUIDE, issue=ISSUE, known=KNOWN, order="PK-4401",
                                                 **{"forms": {"label_id": r"LB-\d+"}, "opened": "2026-10-06", **more})]


class Replies(unittest.TestCase):
    def test_a_reply_that_keeps_to_what_is_known_passes(self):
        self.assertEqual(found("Yes, `LB-7301` is ready. Get it with `GET /v1/labels/LB-7301/pdf?format=4x6`. You bought it on Monday 5 October, so you "
                               "can void it until Monday 19 October. You close before 17:00, and same-day pickups close at 14:00."), [])

    def test_ids_times_numbers_and_calls_have_to_come_from_somewhere(self):
        for text, why in (("Your label is LB-7302, so print that one.", "Nobody gave you LB-7302."),
                          ("Bring it to the desk before 15:30 today.", "Nobody gave you 15:30."),
                          ("The confirmation is 884213 for this order.", "Nobody gave you 884213."),
                          ("Send `DELETE /v1/labels/LB-7301` and buy a new one.", "DELETE /v1/labels/{} isn't in the guide."),
                          ("Run `kiln extend` before you go away.", "`kiln extend` isn't a command in the guide."),
                          ("Run `kiln refresh PK-4401` before you go away.", "`kiln refresh` takes nothing after it in the guide, not `PK-4401`."),
                          ("Fetch it with `GET /v1/labels/PK-4401/pdf` now.", "“PK-4401” is not a label_id.")):
            with self.subTest(text):
                self.assertEqual(found(text), [why])

    def test_a_date_needs_its_own_weekday_and_a_reason(self):
        self.assertEqual(found("You can void it until Tuesday 19 October."), ["19 October 2026 is a Monday."])
        self.assertEqual(found("The refund arrives by Monday 19 October."), [])
        self.assertEqual(found("The refund arrives by Friday 4 December."), ["Nobody gave you Friday 4 December."])
        self.assertEqual(found("Come back on 31 September."), ["There is no 31 September."])

    def test_nothing_that_github_would_turn_into_something_else(self):
        for text in ("Ask @maintainer about it today.", "See www.example.org for the label.", "This is the same as owner/repo#12 was.", "Print it <b>today</b>, please."):
            with self.subTest(text):
                self.assertEqual(found(text), ["No links, mentions or markup."])

    def test_nobody_is_sent_to_somebody_the_guide_does_not_name(self):
        self.assertEqual(found("Please contact the carrier about the pickup."), ["The guide names nobody to turn to."])

    def test_months_and_working_days_are_counted_for_the_writer(self):
        self.assertEqual(checks.counted(date(2026, 8, 31), 6, "month"), date(2027, 2, 28))
        self.assertEqual(list(checks.working_days(date(2026, 10, 9), GUIDE)), [(10, date(2026, 10, 23))])
        self.assertIn("14 days later is Monday 19 October 2026", prompts.sums(KNOWN, GUIDE, "2026-10-06"))


class Sentences(unittest.TestCase):
    """What a writer and a reviewer hand in."""

    def test_a_sentence_needs_words_that_really_stand_there(self):
        said = json.dumps({"reply": [{"says": "It was bought on Monday.", "rests_on": ["It was bought on 2026-10-05", "It was bought by phone"]}, {"says": "It costs nothing.", "rests_on": ["Labels are free of charge"]},
                                     {"says": "You can void it.", "rests_on": "Unused labels can be voided for 14 days"}]})
        kept, groundless = prompts.sentences("Here it is:\n" + said + "\n\nGood luck!", f"{KNOWN}\n{GUIDE}")
        self.assertEqual([("It was bought on Monday.", ["It was bought on 2026-10-05"]), ("You can void it.", ["Unused labels can be voided for 14 days"])], [(row["says"], row["rests_on"]) for row in kept])
        self.assertEqual(["It costs nothing."], [row["says"] for row in groundless])

    def test_a_reviewer_can_only_object(self):
        said = json.dumps({"solution": "Void it.", "sentences": [{"n": 1, "is": "ok", "why": "fine"}, {"n": 2, "is": "wrong", "why": "The day.", "shows": "It was bought on 2026-10-05"}, {"n": 3, "is": "idle"}, {"n": 4, "is": "add", "why": "Say more."},
                                                                  {"n": 5, "is": "wrong", "why": "I doubt it."}, {"n": 6, "is": "wrong", "why": "No.", "shows": "The shop is closed on Mondays"}]})
        self.assertEqual({2: ("wrong", "The day."), 3: ("idle", "")}, prompts.objections(said, KNOWN))

    def test_the_text_for_now_says_what_is_on_record_and_promises_nothing(self):
        policy = Obj(while_checking="", said=lambda name, order, values: f"One pickup is booked for {order}: {values['id']}.")
        release = Obj(order="PK-4401", topics={"pickup": {"conclusion": "pickup_window", "values": {"id": "PU-615"}}})
        text = prompts.standing(policy, release)
        self.assertTrue(text.startswith("Our records show this today: One pickup is booked for PK-4401: PU-615."))
        self.assertIn("Please wait for our next reply", text)
        policy.while_checking = "On our books: {on_record} More soon."
        self.assertEqual("On our books: One pickup is booked for PK-4401: PU-615. More soon.", prompts.standing(policy, release))


if __name__ == "__main__":
    unittest.main()
