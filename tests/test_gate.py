"""The gate against the demonstration office: one order, the same records, three answers from the carrier. No model and no sandbox."""
import copy
import json
from pathlib import Path
import unittest

from picktwo.gate import TRIES, Gate, askers, matches
from picktwo.policy import canonical, form_fault, load, reads, schema, without_systems

FOLDER = Path(__file__).resolve().parents[1] / "demo" / "truck"
POLICY = load((FOLDER / "replies.json").read_text(encoding="utf-8"))
ORDER, PICKUP, LIST = "PK-7718", "PU-957904", "/v1/orders/PK-7718/pickups"
HERE = {"system": "carrier", "path": f"/v1/pickups/{PICKUP}"}


def lines(file, state="pending"):
    return (FOLDER / "office" / state / "records" / file).read_text(encoding="utf-8")


def line(file, wanted):
    return next(at for at, text in enumerate(lines(file).splitlines(), 1) if wanted in text)


def row(conclusion, open_=False, **rows):
    return {"conclusion": conclusion, "open": open_, "rows": rows}


class Office:
    """The three answers of the carrier, with changes for one test."""

    def __init__(self, state, change=None, policy=POLICY, topics=("pickup",), records=None, **more):
        self.systems = {name: json.loads((FOLDER / "office" / state / "systems" / f"{name}.json").read_text(encoding="utf-8")) for name in ("carrier", "label-store")}
        self.asked, self.events = [], []
        if change:
            change(self.systems)

        def system(name, path):
            self.asked.append((name, path))
            found = self.systems[name]
            return (503, {}) if found.get("unavailable") else (200, found[path]) if path in found else (404, {})
        self.gate = Gate(policy, {"order": ORDER, "opened": "2026-12-14", "today": "2026-12-14", "topics": list(topics), "named": []}, run="pt-1",
                         records=records or (lambda file: lines(file, state)), system=system, emit=lambda kind, **more: self.events.append((kind, more)), **more)

    def both(self, first, second=None):
        """Two opinions on the pickup. Returns the last answer."""
        self.gate.take({"by": "first", "topics": {"pickup": first}})
        return self.gate.take({"by": "second", "topics": {"pickup": second or first}})

    def find(self, found):
        return self.gate.take({"by": "investigator", "topics": {"pickup": found}})


OPEN = row("undecided", True)


class ThreeAnswers(unittest.TestCase):
    def test_the_records_are_the_same_in_all_three(self):
        for path in sorted((FOLDER / "office" / "pending" / "records").iterdir()):
            self.assertEqual(1, len({lines(path.name, state) for state in ("reinstated", "declined", "pending")}), path.name)
        self.assertIn('"carrier_answer": "open"', lines("phone_requests.jsonl").splitlines()[line("phone_requests.jsonl", ORDER) - 1])

    def test_reinstated_releases_what_the_carrier_says(self):
        office = Office("reinstated", fields={"pickup": ["date"]})
        self.assertEqual({"status": "investigate", "topics": {"pickup": ["left_open"]}}, office.both(OPEN))
        self.assertEqual({"status": "released"}, office.find(row("pickup_window", pickup=HERE)))
        self.assertEqual({"conclusion": "pickup_window", "values": {"pickup_id": PICKUP, "from": "13:15", "to": "15:45"}, "fields": {"date": "2026-12-15"}},
                         office.gate.release.topics["pickup"])

    def test_declined_releases_no_reason(self):
        office = Office("declined")
        office.both(OPEN)
        self.assertEqual("released", office.find(row("no_pickup"))["status"])
        self.assertEqual({"pickup": {"conclusion": "no_pickup", "values": {}, "fields": {}}}, office.gate.release.topics)

    def test_pending_is_held_whatever_anybody_concludes(self):
        for wrong in (row("no_pickup"), row("pickup_window", pickup=HERE), row("pickup_booked", pickup=HERE), row("collected")):
            office = Office("pending")
            office.both(OPEN)
            answers = [office.find(wrong)["status"] for _ in range(TRIES)]
            self.assertEqual(["again"] * (TRIES - 1) + ["held"], answers, wrong)
            self.assertIsNone(office.gate.release)
        office = Office("pending")
        office.both(OPEN)
        self.assertEqual("held", office.find(OPEN)["status"])


class SharedMistakes(unittest.TestCase):
    """Two sessions that agree can both be wrong. Their agreement releases nothing by itself."""

    def test_both_say_book_again_while_a_truck_is_coming(self):
        office = Office("reinstated")
        self.assertEqual({"status": "investigate", "topics": {"pickup": ["contradicted:carrier.pickups"]}}, office.both(row("no_pickup")))
        self.assertIsNone(office.gate.release)

    def test_the_investigator_repeating_it_changes_nothing(self):
        office = Office("reinstated")
        office.both(row("no_pickup"))
        self.assertEqual({"status": "again", "reason": "contradicted:carrier.pickups", "topic": "pickup"}, office.find(row("no_pickup")))
        self.assertEqual("released", office.find(row("pickup_window", pickup=HERE))["status"])

    def test_both_say_book_again_while_the_request_is_open(self):
        self.assertEqual({"pickup": ["contradicted:carrier.changes"]}, Office("pending").both(row("no_pickup"))["topics"])

    def test_both_point_to_the_old_row(self):
        here = {"table": "pickups", "line": line("pickups.jsonl", PICKUP)}
        self.assertEqual({"pickup": ["stale:pickups"]}, Office("reinstated").both(row("pickup_window", pickup=here))["topics"])

    def test_both_read_a_state_that_the_original_has_left(self):
        """Same firing, same day, but the server has given the place meanwhile. Only the state differs."""
        kilns = load((FOLDER.parent / "kilns" / "replies.json").read_text(encoding="utf-8"))
        entry = {"entry_id": "E-1", "booking_id": "KB-1", "entry_no": 1, "firing_id": "F-9", "firing_on": "2026-12-08", "status": "waiting"}
        now = {**entry, "status": "confirmed", "as_of": "2026-11-27T10:00:00"}
        answers = {"/v1/entries/E-1": now, "/v1/bookings/KB-1": {"as_of": now["as_of"], "booking_id": "KB-1", "entries": [now]}, "/v1/bookings/KB-1/lots": {"as_of": now["as_of"], "booking_id": "KB-1", "lots": []}}
        gate = Gate(kilns, {"order": "KB-1", "opened": "2026-11-27", "today": "2026-11-27", "topics": ["shelf"], "named": []},
                    records=lambda file: json.dumps(entry) if file == "shelf_entries.jsonl" else "", system=lambda name, path: (200, answers[path]) if path in answers else (404, {}))
        for who in ("first", "second"):
            answer = gate.take({"by": who, "topics": {"shelf": row("waiting_list", entry={"table": "shelf_entries", "line": 1})}})
        self.assertEqual({"status": "investigate", "topics": {"shelf": ["stale:shelf_entries"]}}, answer)
        self.assertEqual("released", gate.take({"by": "investigator", "topics": {"shelf": row("place_confirmed", entry={"system": "booking-server", "path": "/v1/entries/E-1"})}})["status"])

    def test_the_same_statement_goes_out_when_the_carrier_bears_it_out(self):
        self.assertEqual("released", Office("declined").both(row("no_pickup"))["status"])


class LastLook(unittest.TestCase):
    """A reply takes a minute to write. The proof is read again right before it goes out."""

    def test_nothing_has_happened(self):
        for state, said in (("declined", row("no_pickup")), ("reinstated", row("pickup_window", pickup=HERE))):
            office = Office(state)
            office.both(OPEN)
            office.find(said)
            self.assertIsNone(office.gate.moved(), state)

    def test_somebody_has_booked_a_truck(self):
        office = Office("declined")
        office.both(row("no_pickup"))
        office.systems["carrier"] = Office("reinstated").systems["carrier"]
        self.assertEqual("contradicted:carrier.pickups", office.gate.moved())

    def test_the_truck_comes_later(self):
        office = Office("reinstated")
        office.both(OPEN)
        office.find(row("pickup_window", pickup=HERE))
        office.systems["carrier"] = json.loads(json.dumps(office.systems["carrier"]).replace("13:15", "14:15"))
        self.assertEqual("changed", office.gate.moved())

    def test_the_carrier_no_longer_answers(self):
        office = Office("declined")
        office.both(row("no_pickup"))
        office.systems["carrier"] = {"unavailable": True}
        self.assertEqual("unavailable:carrier.pickups", office.gate.moved())

    def test_without_a_release_nothing_goes_out(self):
        self.assertIsNotNone(Office("pending").gate.moved())


class Proof(unittest.TestCase):
    """Book again needs the carrier's word, now, complete and without a contradiction."""

    def refused(self, code, change, state="declined", said=row("no_pickup"), **more):
        office = Office(state, change, **more)
        self.assertEqual({"pickup": [code]}, office.both(said).get("topics"))
        self.assertEqual({"status": "again", "reason": code, "topic": "pickup"}, office.find(said))
        self.assertIsNone(office.gate.release)

    def test_no_second_label_once_the_parcel_is_under_way(self):
        for said in ("not_bought", "label_voided"):
            self.assertIn({"in": "carrier.scans", "lacks": {"result": ["collected"]}}, POLICY.facts[said]["needs"])

    def test_a_day_can_lie_before_today(self):
        for value, wanted, fits in (("2026-11-30", {"on_or_after": "today-14"}, True), ("2026-11-29T18:00:00", {"on_or_after": "today-14"}, False), ("2026-11-29", {"before": "today-14"}, True),
                                    ("2026-12-14", {"on_or_after": "today"}, True), ("2026-12-14", {"on_or_after": "yesterday"}, False)):
            self.assertEqual(fits, matches({"on": value}, {"on": wanted}, "2026-12-14"), (value, wanted))

    def test_no_answer(self):
        self.refused("unavailable:carrier.pickups", lambda systems: systems.update(carrier={"unavailable": True}))
        self.refused("unavailable:carrier.pickups", lambda systems: systems["carrier"].pop(LIST))

    def test_an_old_answer(self):
        self.refused("stale:carrier.pickups", lambda systems: systems["carrier"][LIST].update(as_of="2026-12-13T23:59:59"))
        self.refused("stale:carrier.pickups", lambda systems: systems["carrier"][LIST].pop("as_of"))

    def test_part_of_an_answer(self):
        for sign in ({"truncated": True}, {"has_more": True}, {"next": "/v1/orders/PK-7718/pickups/2"}):
            self.refused("incomplete:carrier.pickups", lambda systems, sign=sign: systems["carrier"][LIST].update(sign))
        self.refused("unavailable:carrier.pickups", lambda systems: systems["carrier"][LIST].pop("pickups"))

    def test_an_answer_about_somebody_else(self):
        self.refused("not_yours:carrier.pickups", lambda systems: systems["carrier"][LIST]["pickups"][0].update(order="PK-1"))
        self.refused("not_yours:carrier.pickups", lambda systems: systems["carrier"].update({LIST: {"as_of": "2026-12-14T10:40:00", "pickups": []}}))

    def test_two_departments_that_disagree(self):
        self.refused("contradicted:carrier.dispatch", lambda systems: systems["carrier"][LIST]["dispatch"][0].update(state="planned"))

    def test_an_answer_that_makes_no_sense(self):
        for change in (lambda page: page.update(pickups=[["PU-1"]]), lambda page: page["pickups"][0].update(pickup_id=["PU-1"]), lambda page: page["pickups"][0].update(status={"now": "cancelled"})):
            office = Office("declined", lambda systems, change=change: change(systems["carrier"][LIST]))
            self.assertIn(office.both(row("no_pickup"))["status"], ("held", "investigate"))
            self.assertIsNone(office.gate.release)

    def test_a_state_nobody_declared(self):
        self.refused("unsettled:carrier.pickups", lambda systems: systems["carrier"][LIST]["pickups"][0].update(status="on_review"))

    def test_the_parcel_has_left_already(self):
        self.refused("contradicted:carrier.scans", lambda systems: systems["carrier"][LIST]["scans"].append({"order": ORDER, "result": "collected"}))

    def test_a_second_pickup_nobody_mentioned(self):
        def second(systems):
            for part, more in (("pickups", {"status": "confirmed"}), ("dispatch", {"state": "planned"})):
                systems["carrier"][LIST][part].append({**systems["carrier"][LIST][part][0], "pickup_id": "PU-1", **more})
        office = Office("reinstated", second)
        office.both(OPEN)
        self.assertEqual("contradicted:carrier.pickups", office.find(row("pickup_window", pickup=HERE))["reason"])

    def test_another_source_of_the_same_order_proves_nothing(self):
        office = Office("reinstated")
        office.both(OPEN)
        self.assertEqual({"status": "again", "reason": "bad_pointer"}, office.find(row("pickup_window", pickup={"system": "label-store", "path": "/v1/labels/LB-758871"})))
        self.assertEqual("contradicted:carrier.pickups", office.find(row("no_pickup"))["reason"])

    def test_an_unknown_purchase_blocks_buying_again(self):
        def gone(systems):
            systems["label-store"]["/v1/orders/PK-7718/labels"]["labels"] = []
        office = Office("declined", gone, topics=("purchase",))
        for who in ("first", "second"):
            answer = office.gate.take({"by": who, "topics": {"purchase": row("not_bought")}})
        self.assertEqual({"status": "investigate", "topics": {"purchase": ["contradicted:purchases"]}}, answer)


class Rows(unittest.TestCase):
    def test_an_opinion_hears_about_a_wrong_row_and_nothing_about_the_carrier(self):
        office = Office("reinstated")
        other = {"table": "pickups", "line": 1}
        self.assertEqual({"status": "again", "reason": "not_yours", "topic": "pickup"}, office.gate.take({"by": "first", "topics": {"pickup": row("pickup_window", pickup=other)}}))
        self.assertEqual({"status": "again", "reason": "bad_pointer", "topic": "pickup"}, office.gate.take({"by": "first", "topics": {"pickup": row("pickup_window", pickup=HERE)}}))
        self.assertEqual({"status": "taken"}, office.gate.take({"by": "first", "topics": {"pickup": row("no_pickup")}}))
        self.assertEqual([], office.asked)

    def test_an_older_state_and_an_empty_cell(self):
        feed = "".join(json.dumps({"order": ORDER, "pickup_id": "PU-1", "sequence": n, "status": "confirmed", "date": None, "window_from": start, "window_to": end, "collect_point": "Loading bay"}) + "\n"
                       for n, start, end in ((1, None, None), (3, "10:00", "12:00"), (2, "09:00", "11:00")))
        data = copy.deepcopy(POLICY.data)
        data["tables"]["pickups"]["newest"] = "sequence"
        office = Office("declined", policy=load(data), records=lambda file: feed if file == "pickups.jsonl" else lines(file))
        for at, code in ((1, "not_newest"), (3, "not_newest"), (4, "no_such_row")):
            self.assertEqual(code, office.gate.take({"by": "first", "topics": {"pickup": row("pickup_window", pickup={"table": "pickups", "line": at})}})["reason"])
        office = Office("declined", policy=load(data), records=lambda file: feed.splitlines()[0] if file == "pickups.jsonl" else lines(file))
        self.assertEqual("empty_slot", office.gate.take({"by": "first", "topics": {"pickup": row("pickup_window", pickup={"table": "pickups", "line": 1})}})["reason"])

    def test_which_pickup_to_cancel(self):
        """Telling somebody to cancel the right one of two is an action as well. The one to keep has to be the earlier one at an open place."""
        first = json.loads(lines("pickups.jsonl").splitlines()[line("pickups.jsonl", PICKUP) - 1])
        two = [{**first, "pickup_id": f"PU-{n}", "status": "confirmed", "requested_at": f"2026-12-1{n}T09:00:00"} for n in (1, 2)]

        def booked(systems):
            systems["carrier"][LIST].update(pickups=[{**systems["carrier"][LIST]["pickups"][0], **{k: p[k] for k in ("pickup_id", "status", "requested_at", "date", "window_from", "window_to")}} for p in two],
                                            dispatch=[{"pickup_id": p["pickup_id"], "order": ORDER, "state": "planned"} for p in two], changes=[])
            for p in systems["carrier"][LIST]["pickups"]:
                systems["carrier"][f"/v1/pickups/{p['pickup_id']}"] = {**p, "as_of": "2026-12-14T10:40:00"}
        records = lambda file: "\n".join(map(json.dumps, two)) if file == "pickups.jsonl" else lines(file)
        one, other = ({"table": "pickups", "line": n} for n in (1, 2))
        self.assertEqual("released", Office("declined", booked, records=records).both(row("two_pickups", keep=one, cancel=other))["status"])
        self.assertEqual({"pickup": ["contradicted:orders"]}, Office("declined", booked, records=records).both(row("two_pickups", keep=other, cancel=one))["topics"])
        self.assertEqual("same_row_twice", Office("declined", booked, records=records).gate.take({"by": "first", "topics": {"pickup": row("two_pickups", keep=one, cancel=one)}})["reason"])


class Forms(unittest.TestCase):
    def test_what_is_not_a_form(self):
        shape, good = schema(POLICY, ["pickup"], ORDER), {"by": "first", "topics": {"pickup": row("no_pickup")}}
        self.assertIsNone(form_fault(good, shape))

        def changed(**more):
            return {"by": "first", "topics": {"pickup": {**row("no_pickup"), **more}}}
        for form, code in ((None, "not_a_form"), ({**good, "note": "two invoices are unpaid"}, "not_a_form"), ({**good, "by": "somebody"}, "not_a_form"), (changed(why="unpaid"), "not_a_form"),
                           (changed(conclusion="two invoices are unpaid"), "unknown_conclusion"), (changed(conclusion="label_ready"), "unknown_conclusion"), (changed(open="yes"), "not_a_form"),
                           (changed(rows={"pickup": HERE}), "wrong_rows"), ({"by": "first", "topics": {"purchase": row("not_bought")}}, "wrong_topics"), ({"by": "first", "topics": {}}, "wrong_topics")):
            self.assertEqual(code, form_fault(form, shape), form)
        for pointer in ({"table": "accounts", "line": 1}, {"table": "pickups", "line": 0}, {"table": "pickups", "line": True}, {"table": "pickups", "line": 1, "note": "x"}, {"table": "pickups"},
                        {"system": "carrier", "path": f"/v1/pickups/{PICKUP}?note=unpaid"}, {"system": "carrier", "path": "/v1/pickups/../orders"}, {"system": "carrier", "path": "/v1/pickups/two-invoices"},
                        {"system": "carrier", "path": LIST}, {"system": "bank", "path": f"/v1/pickups/{PICKUP}"}, {"system": "carrier", "path": "/v1/pickups/PU-" + "1" * 200}, "PU-1", None):
            self.assertEqual("bad_pointer", form_fault({"by": "first", "topics": {"pickup": row("pickup_window", pickup=pointer)}}, shape), pointer)

    def test_a_form_is_written_one_way(self):
        form = {"topics": {"pickup": {"rows": {}, "open": False, "conclusion": "no_pickup"}}, "by": "first"}
        self.assertEqual('{"by":"first","topics":{"pickup":{"conclusion":"no_pickup","open":false,"rows":{}}}}', canonical(form))

    def test_only_this_orders_paths(self):
        self.assertIn(r"/v1/orders/PK\-7718/pickups", reads(POLICY, ORDER)["carrier"])
        self.assertNotIn("PK-", json.dumps(schema(POLICY, ["pickup", "purchase"], ORDER)).replace("PK\\\\-7718", ""))

    def test_nothing_after_the_decision(self):
        office = Office("declined")
        office.both(row("no_pickup"))
        self.assertEqual("closed", office.find(row("no_pickup"))["status"])
        self.assertEqual("closed", office.gate.take({"by": "first", "topics": {"pickup": row("collected")}})["status"])

    def test_the_room_never_gets_a_value(self):
        for state in ("reinstated", "declined", "pending"):
            office = Office(state)
            answers = [office.both(OPEN)] + [office.find(row(name, **({"pickup": HERE} if name.startswith("pickup") else {}))) for name in ("collected", "no_pickup", "pickup_booked", "pickup_window")]
            self.assertFalse([word for word in (PICKUP, "13:15", "confirmed", "accepted", "refused", "received") if word in json.dumps(answers)], state)


class WithoutSystems(unittest.TestCase):
    def test_it_never_asks_a_system_and_never_hints_at_one(self):
        """The comparison without systems must not learn from the gate what a system would have said."""
        answers = []
        for state in ("reinstated", "declined", "pending"):
            office = Office(state, policy=without_systems(POLICY))
            answers.append((office.both(row("no_pickup")), office.gate.state, office.gate.open))
            self.assertEqual([], office.asked)
            office = Office(state, policy=without_systems(POLICY))
            answers.append((office.both(OPEN), office.gate.state))
            self.assertEqual("held", office.gate.state)
        self.assertEqual(answers[:2], answers[2:4])
        self.assertEqual(answers[:2], answers[4:])


class TheMaintainersFile(unittest.TestCase):
    def broken(self, change, sentence):
        data = copy.deepcopy(POLICY.data)
        change(data)
        with self.assertRaisesRegex(ValueError, sentence):
            load(data)

    def test_it_says_what_to_correct(self):
        facts = lambda data: data["topics"]["pickup"]["facts"]
        self.broken(lambda data: facts(data)["no_pickup"].update(needs=[]), "Say in `needs` what has to be true")
        self.broken(lambda data: facts(data)["no_pickup"].update(needs=[{"in": "pickups", "live": 0}]), "only a copy")
        self.broken(lambda data: data["tables"]["pickups"]["public"].update(why={"column": "cancel_reason", "form": ".*"}), "whole sentences")
        self.broken(lambda data: facts(data)["pickup_window"]["blanks"].pop("from"), "where this comes from: from")
        self.broken(lambda data: facts(data)["pickup_window"]["blanks"].update({"from": "pickup.driver"}), "has to be public")
        self.broken(lambda data: data["topics"]["pickup"]["fields"].update(driver="who comes"), "public driver")

    def test_who_may_ask(self):
        self.assertEqual({"acme-shop"}, askers(POLICY, ORDER, lines))
        self.assertEqual(set(), askers(POLICY, "PK-1", lines))

    def test_the_other_businesses_load(self):
        for name in ("kilns", "kits"):
            load((FOLDER.parent / name / "replies.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
