"""Cinder Lane Kilns' own checks for picktwo/resolver.py, taken from SCHEMA.md, SYSTEMS.md and the guide. Each one can hold a topic, none can answer it."""

from datetime import date, timedelta

# How far the pots are. `collected` and `given_away` both end it.
STAGES = {"on_table": 0, "in_kiln": 1, "to_collect": 2, "collected": 3, "given_away": 3}


def days_before(today, days):
    return str(date.fromisoformat(today) - timedelta(days=days))


def shelf(case, said):
    entries, lots = case.items("booking-server.entries"), case.items("workshop-tracker.lots")
    newest = max(entries, key=lambda row: row["entry_no"], default=None)
    loaded = [lot for lot in lots if STAGES.get(lot["status"], 1) > 0]
    # Whoever loads the pots ends the booking's entry for that firing, so the two systems have to name the same firings.
    if {lot["firing_id"] for lot in loaded} != {row["firing_id"] for row in entries if row["status"] == "used"} or loaded and newest and newest["status"] != "used":
        yield "server_and_tracker_differ"
    if newest and newest["status"] in ("confirmed", "waiting") and newest["firing_on"] < case.today:
        yield "firing_has_passed"
    if any((lot["unloaded_on"] is None) != (STAGES.get(lot["status"], 0) < 2) for lot in lots):
        yield "dates_and_stage_differ"
    # The kiln is unloaded on the day after the firing.
    fired = {row["firing_id"]: row["firing_on"] for row in entries}
    if any(lot["status"] == "in_kiln" and fired.get(lot["firing_id"], case.today) < days_before(case.today, 1) for lot in lots):
        yield "should_be_unloaded"
    if any(STAGES[label["stage"]] > STAGES.get(lot["status"], 3) for label in case.rows("pot_labels") for lot in lots if lot["lot_id"] == label["lot_id"]):
        yield "tracker_behind"
    done = [row for row in case.rows("tool_log") if row["booking_id"] == case.order and row["outcome"] == "ok"]
    for row in done:
        if row["command"] in ("book", "move") and row["firing_id"] not in fired:
            yield "command_without_effect"
        if row["command"] == "cancel" and newest and newest["status"] in ("confirmed", "waiting"):
            yield "command_without_effect"
        if row["command"] == "keep" and lots and not any(lot["extended_on"] for lot in lots):
            yield "command_without_effect"


def kiln_pass(case, said):
    passes, slots = case.items("member-register.passes"), case.items("member-register.inductions")
    if any((row["status"] == "active") != (row["valid_from"] <= case.today <= row["valid_until"]) for row in passes if row["valid_from"]):
        yield "dates_and_status_differ"
    # A passed induction gives a pass from the next day on, for a year.
    if said != "pass_valid" and any(slot["result"] == "passed" and slot["induction_on"] > days_before(case.today, 365) and not any((row["valid_from"] or "") > slot["induction_on"] for row in passes)
           for slot in slots):
        yield "passed_without_pass"
    known = {row["pass_id"] for row in passes} | {row["induction_id"] for row in slots}
    if any(row["status"] == "active" and row["pass_id"] not in known for row in case.rows("passes")) or any(
            row["status"] == "booked" and row["induction_id"] not in known for row in case.rows("inductions")):
        yield "register_behind"
    for row in case.rows("tool_log"):
        if row["outcome"] == "ok" and row["command"] == "refresh" and not any(one["granted_via"] == "refresher" and one["granted_at"][:10] >= row["run_at"][:10] for one in passes):
            yield "command_without_effect"
        if row["outcome"] == "ok" and row["command"] == "induct" and not any(slot["booked_at"][:10] >= row["run_at"][:10] for slot in slots):
            yield "command_without_effect"


CHECKS = {"shelf": shelf, "pass": kiln_pass}
