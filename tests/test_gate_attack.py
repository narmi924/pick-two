"""Tries to get a wrong statement through the gate. No model and no sandbox.

The demonstration office is changed at random: another state, another time, a row that is missing here, a page that differs from its list.
Then every statement about the pickup is handed in with every line of its table and every page of the carrier, other customers' too. What
gets through has to be what the carrier's own documents say about this order. The seed is fixed, so a failure comes back."""
import copy
from itertools import product
import json
from pathlib import Path
import random
import re
import unittest

from picktwo.gate import Fault, Gate
from picktwo.policy import load, schema

FOLDER = Path(__file__).resolve().parents[1] / "demo" / "truck"
POLICY = load((FOLDER / "replies.json").read_text(encoding="utf-8"))
TODAY, OFFICES, SEED = "2026-12-14", 500, 20261224
LATER = f"{TODAY}T08:00:00"
FITS = {"requested": ("waiting", "planned"), "confirmed": ("waiting", "planned"), "cancelled": ("cancelled",), "failed": ("failed",), "collected": ("done",)}
CHANGES = {"status": list(FITS), "state": ["waiting", "planned", "cancelled", "failed", "done"], "window_from": [None, "07:00"], "collect_point": ["Gate 1", "Elsewhere", "Packing room"],
           "requested_at": ["2026-01-01T08:00:00", "2026-12-31T08:00:00"], "result": ["collected", "not_collected"]}


class Office:
    def __init__(self, folder):
        self.tables = {path.name: [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] for path in (folder / "records").glob("*.jsonl")}
        self.systems = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (folder / "systems").glob("*.json")}

    def book_again(self, order, dice):
        """A second booking for the same parcel at the carrier, and our rows up to date with both."""
        page, one = self.systems["carrier"][f"/v1/orders/{order}/pickups"], f"PU-{dice.randint(100000, 199999)}"
        for part, row in (("pickups", {"status": "confirmed", "requested_at": LATER}), ("dispatch", {"state": "planned"})):
            page[part] += [{**copy.deepcopy(page[part][-1]), "pickup_id": one, **row}] if page[part] else []
        if page["pickups"]:
            self.systems["carrier"][f"/v1/pickups/{one}"] = {**page["pickups"][-1], "as_of": page["as_of"]}
            rows, there = self.tables["pickups.jsonl"], {row["pickup_id"]: row for row in page["pickups"]}
            rows += [{**row, "pickup_id": one} for row in rows if row["order"] == order][-1:]
            for row in rows:
                row.update({field: value for field, value in there.get(row["pickup_id"], {}).items() if field in row and field != "updated_at"})

    def change(self, order, dice):
        """One change, in our own row, at the carrier, or on one of the carrier's pages only."""
        field, pages = dice.choice(list(CHANGES)), self.systems["carrier"].values()
        things = [thing for page in pages for thing in (page, *(item for part in page.values() if isinstance(part, list) for item in part))]
        there = [thing for thing in things if field in thing and "change_id" not in thing and thing.get("order") == order]
        here, value = [row for row in self.tables["pickups.jsonl"] if field in row and row["order"] == order], dice.choice(CHANGES[field])
        if here and dice.random() < .5:
            row = dice.choice(here)
            return self.tables["pickups.jsonl"].remove(row) if dice.random() < .2 else row.update({field: value})
        if not there:
            return None
        one = dice.choice(there)
        for thing in [one] if dice.random() < .2 else [thing for thing in there if thing["pickup_id"] == one["pickup_id"]]:
            thing[field] = value

    def gate(self, order):
        def system(name, path):
            return (200, self.systems[name][path]) if path in self.systems[name] else (404, {})
        return Gate(POLICY, {"order": order, "opened": TODAY, "today": TODAY, "topics": ["pickup"], "named": []}, system=system,
                    records=lambda file: "\n".join(map(json.dumps, self.tables[file])))

    def says(self, order):
        """Every answer that the carrier allows, read off its documents and not off replies.json."""
        page, own = self.systems["carrier"][f"/v1/orders/{order}/pickups"], next(row for row in self.tables["orders.jsonl"] if row["order"] == order)
        open_ = {(row["account_id"], row["collect_point"]) for row in self.tables["collection_points.jsonl"] if row["state"] == "open"}
        states, live = {row["pickup_id"]: row["state"] for row in page["dispatch"]}, [row for row in page["pickups"] if row["status"] in ("requested", "confirmed")]
        taken = any(scan["result"] == "collected" for scan in page["scans"])
        # Dispatch and the booking office have to agree on whatever is still to come, and nobody may be waiting for a decision.
        settled = {one for one, state in states.items() if state in ("waiting", "planned")} == {row["pickup_id"] for row in live} and not any(
            change["state"] == "received" for change in page["changes"])
        if taken:
            return [("collected", {})] if any(row["status"] == "collected" for row in page["pickups"]) else []
        if not settled or own["environment"] != "live":
            return []
        if len(live) == 1:
            one, = live
            window = {"pickup_id": one["pickup_id"], "from": one["window_from"], "to": one["window_to"]}
            return [("pickup_window", window)] if one["window_from"] else [("pickup_booked", {"pickup_id": one["pickup_id"]})] if one["status"] == "confirmed" else []
        good = [row for row in live if row["collect_point"] == own["collect_point"] and (own["account_id"], row["collect_point"]) in open_]
        if len(live) == 2 and good and own["parcels"] == 1:
            first = min(row["requested_at"] for row in good)
            return [("two_pickups", {"keep": keep["pickup_id"], "cancel": cancel["pickup_id"]}) for keep in good for cancel in live
                    if cancel is not keep and (cancel not in good or keep["requested_at"] == first)]
        return [] if live else [("no_pickup", {})]


def tries(gate, order, office):
    """Every form there is about the pickup: the statement, and a line or a page for each row that it needs."""
    shape = schema(POLICY, ["pickup"], order)["topics"]["pickup"]
    for name in POLICY.topics["pickup"]["facts"]:
        def pointers(allowed):
            lines = [{"table": table, "line": at} for table in allowed["tables"] for at in range(1, len(office.tables[f"{table}.jsonl"]) + 1)]
            return lines + [{"system": "carrier", "path": path} for how in allowed["resources"].values() for path in office.systems["carrier"] if re.fullmatch(how["path"], path)]
        for chosen in product(*map(pointers, shape[name].values())):
            yield {"conclusion": name, "open": False, "rows": dict(zip(shape[name], chosen))}


class Attack(unittest.TestCase):
    def test_only_what_the_carrier_says_gets_through(self):
        dice, tried, released = random.Random(SEED), 0, 0
        starts = [Office(FOLDER / "office" / state) for state in ("declined", "pending", "reinstated")]
        for _ in range(OFFICES):
            office = copy.deepcopy(dice.choice(starts))
            order = dice.choice([row["order"] for row in office.tables["orders.jsonl"]] + ["PK-7718"] * 9)
            if dice.random() < .5:
                office.book_again(order, dice)
            for _ in range(dice.choice([1, 2, 3])):
                office.change(order, dice)
            gate, allowed = office.gate(order), office.says(order)
            sources = gate.sources()
            for form in tries(gate, order, office):
                tried += 1
                try:
                    done = gate.finished("pickup", form, sources)
                except Fault:
                    continue
                released += 1
                self.assertIn((done["conclusion"], done["values"]), allowed, f"{order}: {form}")
        self.assertGreater(tried, 30000)
        self.assertGreater(released, 200)


if __name__ == "__main__":
    unittest.main()
