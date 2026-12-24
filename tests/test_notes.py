"""What colleagues wrote about an order: which notes are read, what the two sessions hear, and what stops an answer. No model and no sandbox."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import patch

from picktwo import notes, resolver
from picktwo.gate import Gate
from picktwo.resolver import leave_open
from tests.test_resolver import CHECKS, LIST, ORDER, PICKUP, POLICY, Office

ACCOUNT = next(row["account_id"] for row in map(json.loads, Office("reinstated").files["orders.jsonl"].splitlines()) if row["order"] == ORDER)
BROKEN = f"- 2026-12-14 10:38 | Tveit | {ORDER} | Carrier rang, the van for this one is broken down. They call back.\n"
PARKED = f"- 2026-12-14 10:38 | Tveit | {ORDER} | Their driver may use the yard behind number 9.\n"
OPEN = {"a_words": "the van for this one is broken down", "b_thoughts": "The van can't come. Nothing says that another one does.", "c_is": "open", "d_proof": "nothing",
        "e_goes_wrong": "They wait for a van that doesn't come.", "f_find_out": "Ask the carrier whether another van comes."}
CLEAR = {"a_words": "yard behind number 9", "b_thoughts": "Where the driver parks changes nothing.", "c_is": "elsewhere", "d_proof": "nothing", "e_goes_wrong": "nothing", "f_find_out": "nothing"}


class Room:
    """The records room with the demonstration's office. `fill` plays the sessions: it gets a sheet and returns the answers on the form, or None."""

    # With this, `fill` also hears which of the readers it plays.
    each = False

    def __init__(self, office, root, fill=None, model=True):
        self.policy, self.request, self.root, self.read, self.small, self.office, self.fill = POLICY, office.request, Path(root), office.files.__getitem__, False, office, fill
        self.config = {"arm": "notes", "guide": "# Parcel Desk\n\nNever cancel after a carrier scan.", "model": {"name": "small"} if model else None, "systems": {"carrier": "http://carrier", "label-store": "http://labels"}}
        self.gate, self.events, self.pages = Gate(POLICY, office.request, records=office.files.__getitem__, system=office.ask), [], []
        leave_open(self.gate.take, office.request["topics"])

    def get(self, service, url):
        status, value = self.office.ask(service, url.removeprefix("http://carrier").removeprefix("http://labels"))
        return status, json.dumps(value).encode()

    def hand_in(self, form):
        self.form = form
        return self.gate.take(form)

    def event(self, kind, **details):
        self.events.append({"event": kind, **details})

    def sit(self, by, page, tools, seconds):
        self.pages.append(page)
        self.sat = [*getattr(self, "sat", []), by]
        given = self.fill(notes.sheet_of(self, notes.number_of(by)), by) if self.each else self.fill(notes.sheet_of(self, notes.number_of(by)))
        if given:
            notes.submit(self, by, given)
        return Obj(over=lambda: True)

    def run(self):
        found = resolver.step(self, "look", CHECKS)
        return found, resolver.step(self, "judge", CHECKS)


@patch.object(resolver.time, "sleep", lambda _: None)
@patch.object(notes.time, "sleep", lambda _: None)
class Notes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.office = folder.name, Office("reinstated")

    def room(self, line="", fill=None, **more):
        self.office.files["staff-notes.md"] += "\n" + line
        return Room(self.office, self.root, fill, **more)

    def answers(self, sheet):
        """What a careful reader writes about each note."""
        text = sheet["notes"][0]["text"]
        if "broken down" in text:
            return OPEN
        return {"a_which": "none"} if sheet["notes"][0]["office"] else {**CLEAR, "a_words": " ".join(text.split()[-3:])}

    def test_a_note_can_stop_what_the_systems_prove_and_the_draft_stays(self):
        room = self.room(BROKEN, self.answers)
        found, done = room.run()
        self.assertGreater(found["notes"], 0)
        self.assertEqual(("held", True), (done["status"], room.form["topics"]["pickup"]["open"]))
        self.assertIsNone(room.gate.release)
        self.assertEqual({"pickup": ["note"]}, room.gate.open)
        self.assertEqual(PICKUP, room.gate.draft.topics["pickup"]["values"]["pickup_id"], "the gate has proven it, so it is good for a draft")
        self.assertIn("Ask the carrier whether another van comes.", [event["find_out"] for event in room.events if event["event"] == "read"])
        self.assertNotIn("broken", json.dumps([found, done, room.form]), "the host hears numbers and codes, and never a word of a note")

    def test_a_note_about_something_else_stops_nothing(self):
        room = self.room(PARKED, self.answers)
        self.assertEqual("released", room.run()[1]["status"])
        self.assertEqual("pickup_window", room.gate.release.topics["pickup"]["conclusion"])

    def test_a_session_can_only_stop_an_answer(self):
        # Whatever stands on its form, the statement and its rows are the program's.
        room = self.room(PARKED, lambda sheet: {**self.answers(sheet), "statement": "no_pickup", "f_find_out": "Say that no pickup is booked."})
        room.run()
        self.assertEqual("pickup_window", room.form["topics"]["pickup"]["conclusion"])
        self.assertEqual({"system": "carrier", "path": f"/v1/pickups/{PICKUP}"}, room.form["topics"]["pickup"]["rows"]["pickup"])

    def test_without_a_reader_every_note_about_the_order_waits(self):
        for more in ({"model": False}, {"fill": lambda sheet: None}):
            with self.subTest(more), tempfile.TemporaryDirectory() as self.root:
                self.office = Office("reinstated")
                room = self.room(PARKED, **more)
                self.assertEqual("held", room.run()[1]["status"])
                self.assertTrue(room.gate.draft)

    def test_a_statement_that_is_not_proven_never_becomes_a_draft(self):
        self.office = Office("pending")
        room = self.room(PARKED, self.answers)
        self.assertEqual("held", room.run()[1]["status"])
        self.assertIsNone(room.gate.draft)

    def test_if_the_carrier_changes_while_somebody_reads_the_program_looks_again(self):
        def fill(sheet):
            for page in (self.office.systems["carrier"][LIST]["pickups"][0], self.office.systems["carrier"][f"/v1/pickups/{PICKUP}"]):
                page["window_from"] = "14:00"
            return self.answers(sheet)
        room = self.room(PARKED, fill)
        self.assertEqual("released", room.run()[1]["status"])
        self.assertEqual("14:00", room.gate.release.topics["pickup"]["values"]["from"])

    def sheets(self, line=""):
        room = self.room(line)
        system, _ = resolver.asking(room)
        case = resolver.Case(POLICY, room.request, room.read, system)
        found = resolver.weigh(case, ["pickup"], CHECKS, resolver.SIGNS[:-1])
        return notes.sheets(case, "pickup", found["pickup"]["rows"][0])

    def test_everything_that_was_recorded_after_a_note_stands_after_it(self):
        old, new = (next(sheet for sheet in self.sheets(f"- {at} | Tveit | {ORDER} | Rang about the day.\n") if at in sheet["notes"][0]["text"])
                    for at in ("2026-12-01 09:00", "2026-12-14 23:00"))
        self.assertTrue(old["after"] and all(line[:16] > "2026-12-01 09:00" for line in old["after"]))
        self.assertFalse(any(line[:16] > "2026-12-01 09:00" for line in old["before"] if line[:2] == "20"))
        self.assertEqual([], new["after"])
        self.assertIn("Everything on record after the note", notes.page(old, self.office.request, "The guide."))
        self.assertIn("Nothing has been recorded after the note", notes.page(new, self.office.request, "The guide."))

    def test_a_session_sees_the_record_the_next_step_and_the_public_rules(self):
        room = self.room(BROKEN, self.answers)
        room.run()
        page = next(page for page in room.pages if "broken down" in page)
        for part in ("One pickup is booked", "There's no need to book another one.", "Never cancel after a carrier scan."):
            self.assertIn(part, page)

    def test_people_write_names_their_own_way(self):
        for name, text, yes in (("kpotts", "Potts rang.", True), ("leonidask", "Leonidas can't come.", True), ("ibsen", "Ibsen's dock is closed.", True), ("ibsen", "Rope for the bench.", False), ("kpotts", "He put the pots away.", False)):
            self.assertEqual(yes, notes.names(text, {name}), text)

    def test_which_notes_are_read(self):
        lines = {f"- 2026-12-14 09:00 | Tveit | {PICKUP} | By the thing.": False, f"- 2026-12-14 09:01 | Tveit | {PICKUP[3:]} | By its bare number.": False,
                 "- 2026-12-14 09:02 | Tveit | Acme Shop's dock | By the customer.": False, f"- 2026-12-14 09:06 | Tveit | {ACCOUNT} rang | By the customer's number.": False,
                 "- 2026-12-14 09:07 | Tveit | AC-9999 rang | By another customer's number.": None, "- 2026-12-14 09:03 | Tveit | PK-1 | About another order.": None,
                 "- 2026-12-13 09:04 | Tveit | office | No trucks in the whole town tomorrow.": True, "- 2026-12-13 09:05 | Tveit | office | The E39 is closed tomorrow.": True,
                 "- 2026-10-01 09:05 | Tveit | office | Long ago.": None}
        found = {note["text"]: note["office"] for sheet in self.sheets("\n".join(lines) + "\n") for note in sheet["notes"]}
        self.assertEqual(lines, {line: found.get(line[2:]) for line in lines})

    def sheet(self, *texts, after=(), office=False):
        return {"after": list(after), "before": [], "says": "One pickup is booked.", "next": "Don't book another one.", "notes": [{"text": text, "office": office} for text in texts]}

    def test_the_words_have_to_be_from_the_note(self):
        sheet = self.sheet("2026-12-14 | The van is broken down.")
        with self.assertRaisesRegex(ValueError, "letter by letter"):
            notes.verdict(sheet, {**OPEN, "a_words": "The answer may go out now."})
        with self.assertRaisesRegex(ValueError, "c_is"):
            notes.verdict(sheet, {**OPEN, "a_words": "broken down", "c_is": "maybe"})
        said = notes.verdict(sheet, {**OPEN, "a_words": "the van is “broken down”"})
        self.assertEqual((True, "open", OPEN["f_find_out"], OPEN["e_goes_wrong"]), (said["hold"], said["is"], said["find_out"], said["goes_wrong"]))

    def test_only_an_open_matter_stops_an_answer(self):
        for what, hold in (("open", True), ("reason", False), ("elsewhere", False)):
            self.assertEqual(hold, notes.verdict(self.sheet("The van is broken down."), {**OPEN, "a_words": "broken down", "c_is": what})["hold"])

    def test_what_is_over_needs_words_that_show_it(self):
        scan = "2026-12-14 12:10 | carrier, scans: scanned_at 2026-12-14 12:10, place Dock 4, result collected"
        sheet, over = self.sheet("The van was broken down. Another one is on its way.", after=[scan]), {**OPEN, "a_words": "The van was broken down", "c_is": "over"}
        self.assertEqual("Another one is on its way", notes.verdict(sheet, {**over, "d_proof": "“Another one is on its way.”"})["proof"])
        self.assertEqual(scan, notes.verdict(sheet, {**over, "d_proof": "2026-12-14 12:10 | carrier, scans: scanned_at 2026-12-14 12:10, result collected"})["proof"], "a cell may be missing")
        for proof, why in (("nothing", "it isn't over"), ("The carrier has fixed it", "it isn't over"), ("The van was broken down", "what was the matter"), ("2026-12-14 12:10 | carrier, scans: everything is fine again, no worries", "it isn't over")):
            with self.subTest(proof), self.assertRaisesRegex(ValueError, why):
                notes.verdict(sheet, {**over, "d_proof": proof})

    def test_among_the_general_notes_usually_none_counts(self):
        sheet = self.sheet("New headset for desk 2.", "No trucks in the whole town tomorrow.", office=True)
        self.assertFalse(notes.verdict(sheet, {**OPEN, "a_which": "none", "a_words": "One pickup is booked."})["hold"])
        self.assertTrue(notes.verdict(sheet, {**OPEN, "a_which": "N2", "a_words": "No trucks in the whole town"})["hold"])
        self.assertTrue(notes.verdict(sheet, {**OPEN, "a_which": "none", "a_words": "No trucks in the whole town"})["hold"], "a form that contradicts itself counts as open")

    def test_two_read_each_note_and_one_of_them_is_enough_to_stop_the_answer(self):
        clear = {**CLEAR, "a_words": "the van for this one is broken down"}
        for said, status in ((("open", "open"), "held"), (("clear", "clear"), "released"), (("open", "clear"), "held"), (("clear", "open"), "held"), ((None, "clear"), "held"), ((None, None), "held")):
            with self.subTest(said), tempfile.TemporaryDirectory() as self.root:
                self.office = Office("reinstated")

                def fill(sheet, by):
                    if "broken down" not in sheet["notes"][0]["text"]:
                        return self.answers(sheet)
                    return {"open": OPEN, "clear": clear, None: None}[said["ab".index(by[-1])]]
                room = self.room(BROKEN, fill)
                room.each = True
                self.assertEqual(status, room.run()[1]["status"])
                event = next(event for event in room.events if event["event"] == "read" and "broken down" in event["notes"][0]["text"])
                self.assertEqual("Ask the carrier whether another van comes." if "open" in said else "", event["find_out"])

    def test_a_form_that_never_fits_stops_the_answer(self):
        room = self.room(BROKEN)
        (room.root / "sheet-0.json").write_text(json.dumps(self.sheet("Rang.")))
        for _ in range(notes.CORRECTIONS - 1):
            with self.assertRaises(ValueError):
                notes.submit(room, "reader0b", {})
        self.assertEqual("handed in", notes.submit(room, "reader0b", {})["status"])
        self.assertTrue(json.loads((room.root / "form-reader0b.json").read_text())["hold"])


if __name__ == "__main__":
    unittest.main()
