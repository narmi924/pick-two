"""Parcel Desk's own checks for picktwo/resolver.py, taken from SCHEMA.md and SYSTEMS.md. Each one can hold a topic, none can answer it."""

# What dispatch says when it agrees with the booking office.
AGREES = {"requested": ("waiting", "planned"), "confirmed": ("waiting", "planned"), "cancelled": ("cancelled",), "failed": ("failed",), "collected": ("done",)}
OPEN = ("requested", "confirmed")


def pickup(case, said):
    bookings = {row["pickup_id"]: row for row in case.items("carrier.pickups")}
    dispatch = {row["pickup_id"]: row["state"] for row in case.items("carrier.dispatch")}
    changes, scans = case.items("carrier.changes"), case.items("carrier.scans")
    live = [row for row in bookings.values() if row["status"] in OPEN]
    order, = case.rows("orders")
    if any(state not in AGREES.get(bookings.get(one, {}).get("status"), ()) for one, state in dispatch.items()) or {row["pickup_id"] for row in live} - set(dispatch):
        yield "carrier_disagrees"
    if any(scan["result"] == "collected" and bookings.get(scan["pickup_id"], {}).get("status") in (None, "cancelled", "failed") for scan in scans):
        yield "scan_without_booking"
    if any(row["date"] and row["date"] < case.today for row in live) and not any(scan["result"] == "collected" for scan in scans):
        yield "day_has_passed"
    if said == "two_pickups" and order["parcels"] != 1:
        yield "several_parcels"
    if order["environment"] != "live":
        yield "sample_order"
    if any(row["topic"] == "pickup_check" and row["state"] == "open" for row in case.rows("desk_queue")):
        yield "being_checked"
    # A callback the carrier has sent can't be newer than what its own system says.
    if any(event["sequence"] > bookings[event["pickup_id"]]["sequence"] for event in case.sources.lines("pickup_events") if event and event["pickup_id"] in bookings):
        yield "carrier_behind"
    for call in case.rows("phone_requests"):
        booking = bookings.get(call["pickup_id"])
        since = [row for row in changes if row["pickup_id"] == call["pickup_id"] and (row["decided_at"] or "") >= call["received_at"]]
        if booking in live and call["carrier_answer"] == "open" and not since:
            yield "phone_request_open"
        if booking in live and call["carrier_answer"] == "accepted" and booking["updated_at"] < (call["passed_on_at"] or call["received_at"]):
            yield "phone_request_not_carried_out"
    if any(row["state"] == "accepted" and bookings.get(row["pickup_id"]) in live and bookings[row["pickup_id"]]["updated_at"] < row["received_at"] for row in changes):
        yield "change_not_carried_out"


def purchase(case, said):
    bought = {row["label_id"] for row in case.rows("purchases") if row["outcome"] == "completed"}
    stored = {row["label_id"] for row in case.items("label-store.labels") if row["status"] != "sample"}
    # As long as one of the two shows a purchase that the other doesn't have, neither counts as proof.
    if bought != stored:
        yield "log_and_store_differ"
    if any(row["topic"] == "purchase_check" and row["state"] == "open" for row in case.rows("desk_queue")):
        yield "being_checked"


CHECKS = {"pickup": pickup, "purchase": purchase}
