"""Lumen Kits' own checks for picktwo/resolver.py, taken from SCHEMA.md and SYSTEMS.md. Each one can hold a topic, none can answer it."""

# How far a card is, and how far each tap at the bench brings it.
STAGES = {"issued": 0, "expired": 0, "received": 1, "in_repair": 2, "finished": 3, "sent_back": 4, "closed": 5}
TAPS = {"number_issued": 0, "item_arrived": 1, "repair_started": 2, "repair_finished": 3, "sent_back": 4, "closed": 5}
MOVING = ("in_transit", "attempt_failed", "delivered")


def shipment(case, said):
    order, = case.rows("orders")
    parcels = {row["tracking"]: row for row in case.items("carrier.outbound")}
    labels = [row for row in case.history("shipments") if row["direction"] == "outbound"]
    steps = [row for row in case.rows("packing_log") if row["event"] != "pick_list"]
    travelling = [row for row in parcels.values() if row["status"] != "voided"]
    if len(travelling) > 1:
        yield "several_parcels"
    for row in travelling:
        yield from journey(case, row)
    # A voided label never travels, and the carrier knows every other one from the moment we print it.
    if any((parcels.get(row["tracking"], {}).get("status") in (None, "voided")) == (row["voided_at"] is None) for row in labels):
        yield "label_and_carrier_differ"
    if order["status"] == "cancelled" or order["status"] == "closed" and said != "delivered":
        yield "order_is_over"
    if said in ("packed_for_shipping", "on_its_way", "delivered") and order["delivery_method"] != "shipping":
        yield "other_delivery_method"
    if said == "ready_for_pickup" and travelling:
        yield "other_delivery_method"
    if said in ("waiting_for_batch", "preorder_waiting", "packed_for_shipping") and left(case, order["batch"]):
        yield "batch_has_left"
    if said in ("packed_for_shipping", "ready_for_pickup") and max(steps, key=lambda row: row["seq"])["batch"] != order["batch"]:
        yield "packed_with_another_batch"
    yield from paperwork(case, order)


def left(case, batch):
    """True if the carrier has taken a batch, or its day is over."""
    return any(row["batch"] == batch and (row["status"] == "collected" or row["ship_date"] < case.today) for row in case.sources.lines("batches") if row)


def paperwork(case, order):
    """The order has to be what its last changes made of it."""
    last = {row["field"]: row["new_value"] for row in sorted(case.history("change_log"), key=lambda row: row["seq"])
            if row["object_type"] == "order" and row["new_value"] is not None}
    if any(field in order and str(order[field]) != value for field, value in last.items()):
        yield "change_not_carried_out"


def journey(case, parcel):
    """What the carrier says about a parcel, its scans and our questions about it have to fit together."""
    one, status = parcel["tracking"], parcel["status"]
    scans = {row["event"] for row in case.page("carrier.scans", tracking=one)}
    inquiries = {row["inquiry"]: row for row in case.page("carrier.inquiries", tracking=one)}
    asked = [row for row in case.sources.lines("carrier_cases") if row and row["tracking"] == one]
    if status not in (*MOVING, "registered") or any(row["status"] == "open" for row in inquiries.values()):
        yield "under_inquiry"
    # Our own list of questions can be behind, but not the carrier's.
    if any(row["status"] == "open" and row["case_id"] not in inquiries for row in asked):
        yield "under_inquiry"
    if any(row["finding"] in ("lost", "returning") and status != "delivered" for row in inquiries.values()):
        yield "carrier_disagrees"
    if not bool(scans) == bool(parcel["shipped_date"]) == (status in MOVING) or ("delivered" in scans) != (status == "delivered") or bool(parcel["delivered_date"]) != (status == "delivered"):
        yield "carrier_disagrees"


def repair(case, said):
    cards = [row for row in case.items("benchboard.card") if row["kind"] == "repair"]
    if sum(row["stage"] not in ("closed", "expired") for row in cards) > 1:
        yield "several_repairs"
    card = max(cards, key=lambda row: int(row["rma"].partition("-")[2]))
    stage, events = STAGES.get(card["stage"], -1), case.page("benchboard.events", rma=card["rma"])
    # Our list of numbers can be behind, so these two go by the number on the card.
    taps, handed_in = ([row for row in case.sources.lines(table) if row and row[column] == card["rma"]] for table, column in (("bench_log", "rma"), ("goods_in", "rma_on_parcel")))
    # Something arrived, and it isn't settled whether it is the right item.
    if card["item_check"] == "open" or events and events[-1]["event"] == "check_opened" or any(
            row["event"] == "check_opened" and row["at"] > max(event["at"] for event in events) for row in taps if events):
        yield "being_checked"
    if stage == 0 and handed_in:
        yield "arrived_and_not_booked_in"
    if stage < 5 and [bool(card[day]) for day in ("arrived_date", "started_date", "finished_date", "sent_back_date")] != [n < stage for n in range(4)]:
        yield "dates_and_stage_differ"
    if max((TAPS.get(row["event"], 0) for row in [*events, *taps]), default=stage) > stage:
        yield "card_behind"
    if said == "repaired_waiting_for_batch" and left(case, card["return_batch"]):
        yield "batch_has_left"
    if said == "sent_back":
        parcel, = case.page("carrier.parcel", tracking=card["return_tracking"])
        if parcel["second_reference"] != card["rma"] or parcel["status"] not in MOVING:
            yield "way_back_unclear"
        yield from journey(case, parcel)


CHECKS = {"shipment": shipment, "repair": repair}
