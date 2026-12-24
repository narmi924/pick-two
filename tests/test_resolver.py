"""The program in the investigator's place, against the demonstration office and the real gate. No model and no sandbox."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from picktwo import resolver
from picktwo.gate import Gate
from picktwo.policy import addresses, form_fault, load, schema
from picktwo.resolver import leave_open, own_checks, pages, resolve, settle, step, unsettled

DEMO = Path(__file__).resolve().parents[1] / "demo"
POLICY, CHECKS = load((DEMO / "truck" / "replies.json").read_text(encoding="utf-8")), own_checks(DEMO / "resolver.py")
ORDER, PICKUP, LIST = "PK-7718", "PU-957904", "/v1/orders/PK-7718/pickups"


class Office:
    """One of the demonstration's three answers from the carrier, with changes for one test."""

    def __init__(self, state="reinstated", topics=("pickup",), named=()):
        folder = DEMO / "truck" / "office" / state
        self.files = {path.name: path.read_text(encoding="utf-8") for path in (folder / "records").iterdir()}
        self.systems = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (folder / "systems").iterdir()}
        self.request = {"order": ORDER, "opened": "2026-12-14", "today": "2026-12-14", "topics": list(topics), "named": list(named)}
        self.asked, self.down = [], set()

    def add(self, table, **cells):
        file = f"{table}.jsonl"
        self.files[file] += json.dumps({**dict.fromkeys(json.loads(self.files[file].splitlines()[0])), **cells}) + "\n"

    def ask(self, name, path):
        self.asked.append(path)
        return (503, {}) if name in self.down else (200, self.systems[name][path]) if path in self.systems[name] else (404, {})

    def solve(self, checks=CHECKS, reads=None):
        return resolve(POLICY, self.request, self.files.__getitem__, self.ask, checks, reads)

    def settle(self):
        """The whole way through the gate, in the order of the product."""
        gate = Gate(POLICY, self.request, records=self.files.__getitem__, system=self.ask)
        leave_open(gate.take, self.request["topics"])
        return settle(gate.take, self.solve)[0]["status"], {topic: (one["conclusion"], one["values"]) for topic, one in gate.release.topics.items()} if gate.release else None


@patch.object(resolver.time, "sleep", lambda _: None)
class Program(unittest.TestCase):
    def held(self, office, reason):
        status, release = office.settle()
        self.assertEqual(("held", None), (status, release))
        self.assertIn(reason, " ".join(office.solve()["pickup"]["why"]))

    def test_the_three_answers_of_the_carrier(self):
        self.assertEqual(("released", {"pickup": ("pickup_window", {"pickup_id": PICKUP, "from": "13:15", "to": "15:45"})}), Office("reinstated").settle())
        self.assertEqual(("released", {"pickup": ("no_pickup", {})}), Office("declined").settle())
        self.assertEqual(("held", None), Office("pending").settle())

    def test_it_points_to_the_system_when_our_row_is_behind(self):
        (row,) = Office("reinstated").solve()["pickup"]["rows"]
        self.assertEqual({"system": "carrier", "path": f"/v1/pickups/{PICKUP}"}, row["rows"]["pickup"])
        self.assertTrue(resolver.form("first", {"pickup": {"rows": [row]}})["topics"]["pickup"]["open"])

    def test_it_asks_for_nothing_but_this_order(self):
        office = Office("reinstated", topics=("pickup", "purchase"))
        office.solve()
        mine = {ORDER, *(item[key] for page in (office.systems["carrier"][LIST]["pickups"], office.systems["label-store"][f"/v1/orders/{ORDER}/labels"]["labels"])
                         for item in page for key in ("pickup_id", "label_id") if key in item)}
        self.assertTrue(all(any(one in path for one in mine) for path in office.asked), office.asked)

    def test_a_phone_request_that_only_our_records_know(self):
        office = Office("declined")
        for page in (office.systems["carrier"][LIST]["pickups"][0], office.systems["carrier"][f"/v1/pickups/{PICKUP}"]):
            page["status"] = "confirmed"
        office.systems["carrier"][LIST]["dispatch"][0]["state"] = office.systems["carrier"][f"/v1/pickups/{PICKUP}/dispatch"]["state"] = "planned"
        self.assertEqual("released", office.settle()[0])
        office.add("phone_requests", call_no=99999, received_at="2026-12-14T10:30:00", order=ORDER, pickup_id=PICKUP, change="cancel", carrier_answer="open")
        self.held(office, "phone_request_open")

    def test_a_remark_that_leaves_it_open(self):
        office = Office("reinstated")
        office.files["staff-notes.md"] += f"\n- 2026-12-14 10:35 | Tveit | {ORDER} | Asked for a receipt, sent.\n"
        self.assertEqual("released", office.settle()[0])
        office.files["staff-notes.md"] += f"- 2026-12-14 10:38 | Tveit | {ORDER} | Carrier isn't sure about this pickup any more, waiting for their call.\n"
        self.held(office, "left_open")

    def test_a_remark_that_the_carrier_has_overtaken(self):
        office = Office("reinstated")
        office.files["staff-notes.md"] += f"\n- 2026-12-14 09:58 | Tveit | {ORDER} | Waiting for the carrier to decide about this pickup.\n"
        self.assertEqual("released", office.settle()[0])

    def test_somebody_who_can_read_a_remark(self):
        office, asked = Office("reinstated"), []
        office.files["staff-notes.md"] += (f"\n- 2026-12-14 09:58 | Tveit | {ORDER} | Dispatch has it on two lists.\n"
                                           f"- 2026-12-14 10:38 | Tveit | {ORDER} | Their depot tells another story about this one.\n")
        self.assertTrue(office.solve()["pickup"]["rows"])
        why = office.solve(reads=lambda topic, written: asked.append((topic, written)) or [text for text in written if "another story" in text])["pickup"]
        self.assertEqual((None, ["left_open:remark"]), (why["rows"], why["why"]))
        # One question, only about what was written after the carrier's last change, and never about other orders.
        ((topic, written),) = asked
        self.assertEqual(("pickup", 1), (topic, len(written)))
        self.assertTrue(office.solve(reads=lambda topic, written: [])["pickup"]["rows"])

    def test_a_remark_that_nobody_could_read(self):
        office = Office("reinstated")
        office.files["staff-notes.md"] += f"\n- 2026-12-14 10:38 | Tveit | {ORDER} | Rang again.\n"

        def down(topic, written):
            raise OSError("no model")
        self.assertEqual((None, ["check_failed:OSError"]), tuple(office.solve(reads=down)["pickup"].values()))

    def test_no_answer_from_the_system(self):
        office = Office("reinstated")
        office.down.add("carrier")
        self.held(office, "unavailable")

    def test_a_page_that_differs_from_its_list(self):
        office = Office("reinstated")
        office.systems["carrier"][f"/v1/pickups/{PICKUP}"]["collect_point"] = "Elsewhere"
        self.held(office, "contradict")

    def test_a_check_that_trips_holds_the_ticket(self):
        why = Office("reinstated").solve({"pickup": lambda case, said: (_ for _ in ()).throw(KeyError("status"))})["pickup"]
        self.assertEqual((None, ["check_failed:KeyError"]), (why["rows"], why["why"]))

    def test_words_for_open(self):
        for text, held in (("No answer from the carrier yet.", True), ("The label is wrong, somebody has to check.", False), ("Told them when the courier comes.", False)):
            self.assertEqual(held, unsettled(POLICY, "pickup", text), text)

    def test_as_steps_of_the_room(self):
        office, posted, noted, heard = Office("reinstated"), [], [], []
        office.files["staff-notes.md"] += f"\n- 2026-12-14 10:38 | Tveit | {ORDER} | Rang again.\n"
        gate = Gate(POLICY, office.request, records=office.files.__getitem__, system=office.ask)

        class Room:
            policy, request, config, read = POLICY, office.request, {"model": {"name": "small"}, "systems": {"carrier": "http://carrier", "label-store": "http://labels"}}, staticmethod(office.files.__getitem__)

            def hand_in(self, form):
                posted.append(form["by"])
                return gate.take(form)

            def event(self, kind, **details):
                noted.append(details)

            def get(self, service, url):
                status, value = office.ask(service, url.removeprefix("http://carrier"))
                return status, json.dumps(value).encode()

        with patch("picktwo.room.unsettled", lambda model, question, order, remarks: heard.append((model, remarks)) or []):
            self.assertEqual("investigate", step(Room(), "leave_open")["status"])
            self.assertEqual([], office.asked)
            done = step(Room(), "settle", CHECKS)
        self.assertEqual(("released", ["first", "second", "investigator"]), (done["status"], posted))
        self.assertNotIn(PICKUP, json.dumps([done, noted]))
        self.assertEqual([({"name": "small"}, 1)], [(model, len(remarks)) for model, remarks in heard])


@patch.object(resolver.time, "sleep", lambda _: None)
class Addresses(unittest.TestCase):
    """What the host writes down before the room is locked."""

    def pages(self, office, policy=POLICY):
        return pages(policy, office.request, office.files.__getitem__, office.ask)

    def test_the_ones_of_this_order_and_no_others(self):
        found = self.pages(Office())
        self.assertEqual({system: addresses(found, system) for system in POLICY.systems}, {
            "carrier": [LIST, f"/v1/pickups/{PICKUP}", f"/v1/pickups/{PICKUP}/dispatch"], "label-store": ["/v1/labels/LB-758871", f"/v1/orders/{ORDER}/labels"]})

    def test_a_thing_that_only_the_system_knows_is_among_them(self):
        office = Office()
        booked = {**office.systems["carrier"][LIST]["pickups"][0], "pickup_id": "PU-960001"}
        office.systems["carrier"][LIST]["pickups"].append(booked)
        self.assertIn("/v1/pickups/PU-960001", addresses(self.pages(office), "carrier"))

    def test_an_id_that_the_customer_names_counts_if_the_system_has_it(self):
        office = Office(named=("PU-960002", "PU-960003"))
        office.systems["carrier"]["/v1/pickups/PU-960002"] = {**office.systems["carrier"][f"/v1/pickups/{PICKUP}"], "pickup_id": "PU-960002", "order": ORDER}
        found = addresses(self.pages(office), "carrier")
        self.assertIn("/v1/pickups/PU-960002", found)
        self.assertNotIn("/v1/pickups/PU-960003", found)

    def test_a_system_that_is_down_or_a_flood_leaves_the_order_number(self):
        office = Office()
        office.down = {"carrier"}
        self.assertIn(LIST, addresses(self.pages(office), "carrier"))
        with patch.object(resolver, "MANY", 1):
            self.assertEqual([LIST], addresses(self.pages(Office()), "carrier"))

    def test_a_form_points_to_nothing_else(self):
        # The sentence as one long number still has the form of an ID.
        spelled = "PU-" + str(int.from_bytes(b"Two invoices are unpaid.", "big"))
        shape = schema(POLICY, ["pickup"], ORDER, self.pages(Office()))
        for number, fault in ((PICKUP, None), (spelled, "bad_pointer"), ("PU-1", "bad_pointer")):
            rows = {"pickup": {"system": "carrier", "path": f"/v1/pickups/{number}"}}
            form = {"by": "investigator", "topics": {"pickup": {"conclusion": "pickup_window", "open": False, "rows": rows}}}
            self.assertEqual(form_fault(form, shape), fault, number)
            self.assertEqual(form_fault(form, schema(POLICY, ["pickup"], ORDER)), None, "without the list the form of the ID is all there is")


if __name__ == "__main__":
    unittest.main()
