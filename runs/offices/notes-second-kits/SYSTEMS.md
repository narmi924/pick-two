# Lumen Kits: systems we rely on

Two outside systems hold the last word on things our own tables only copy.

| system | file | authority on |
| --- | --- | --- |
| Carrier | `carrier.json` | Parcels: when they were taken over, every scan, delivery, open inquiries |
| Benchboard | `benchboard.json` | RMA numbers, the stage of each repair, the batch a repaired item goes back with |

Orders, batches, packing and the pickup shelf are our own. No outside system knows about them.

Both APIs are read-only and are addressed by path. Every response is a JSON object with `as_of`, the time of the answer in workshop local time
(`YYYY-MM-DDTHH:MM:SS`). Dates are `YYYY-MM-DD`. Fields without a value are null. A path for an order they hold nothing for answers with an empty
list. A path for a tracking number or RMA number that was never registered doesn't exist. If a whole system is down, nothing can be read from it, and
the file is `{"unavailable": true}`.

# Carrier

The parcel service that collects our batch every Thursday afternoon. It knows a parcel from the moment we register its label. We give it our order number as
shipper reference and, for repaired items, the RMA number as second reference. It doesn't know what is in a parcel or anything about
pickup orders.

### /v1/references/{order}/parcels

Every parcel registered with this order number, oldest label first. Empty list if no label has been registered.

| field | meaning |
| --- | --- |
| `shipper_reference` | The order number asked for |
| `parcels` | List of parcels |
| `parcels[].tracking` | Tracking number |
| `parcels[].shipper_reference` | Our order number |
| `parcels[].second_reference` | RMA number if the parcel carries a repaired item back, otherwise null |
| `parcels[].status` | Status of the parcel, see below |
| `parcels[].registered_at` | When the label was registered |
| `parcels[].shipped_date` | Day the carrier took the parcel, null before that |
| `parcels[].delivered_date` | Day of delivery, null before that |
| `as_of` | Time of the answer |

### /v1/parcels/{tracking}

One parcel.

| field | meaning |
| --- | --- |
| `tracking` | Tracking number |
| `shipper_reference` | Our order number |
| `second_reference` | RMA number or null |
| `service` | `domestic` or `international` |
| `status` | Status of the parcel, see below |
| `registered_at` | When the label was registered |
| `voided_at` | When we cancelled the label, otherwise null |
| `shipped_date` | Day the carrier took the parcel, null before that |
| `last_scan_at` | Time of the newest scan, null before the first |
| `delivered_date` | Day of delivery, null before that |
| `as_of` | Time of the answer |

### /v1/parcels/{tracking}/scans

All scans of one parcel, oldest first. Empty list before the carrier has taken it.

| field | meaning |
| --- | --- |
| `tracking` | Tracking number |
| `shipper_reference` | Our order number |
| `scans` | List of scans |
| `scans[].shipper_reference` | Our order number |
| `scans[].scanned_at` | When |
| `scans[].event` | Kind of scan, see below |
| `scans[].place` | Where |
| `scans[].received_by` | Who took the parcel, on a delivery scan, if the driver wrote it down. Not for customers |
| `as_of` | Time of the answer |

### /v1/parcels/{tracking}/inquiries

All inquiries about one parcel, oldest first. Usually empty.

| field | meaning |
| --- | --- |
| `tracking` | Tracking number |
| `shipper_reference` | Our order number |
| `inquiries` | List of inquiries |
| `inquiries[].shipper_reference` | Our order number |
| `inquiries[].inquiry` | Our case number |
| `inquiries[].opened_at` | When we asked |
| `inquiries[].status` | `open` or `closed` |
| `inquiries[].finding` | `located`, `lost` or `returning`. Null while the inquiry is open |
| `inquiries[].last_update_at` | Last time the carrier worked on it, or null |
| `as_of` | Time of the answer |

#### Values of parcel `status`

| value | meaning |
| --- | --- |
| `registered` | A label exists. The carrier hasn't got the parcel yet |
| `voided` | The label was cancelled before use. No parcel travels under this number |
| `in_transit` | The carrier has the parcel, and it is moving |
| `attempt_failed` | The driver was at the door and couldn't hand it over. It stays with the carrier for another attempt |
| `delivered` | Handed over. Final |
| `under_inquiry` | An inquiry is open. Until it is closed the carrier confirms no whereabouts: the parcel can be moving, lost or on its way back |
| `returning` | An inquiry or refusal ended with the parcel going back to us |
| `lost` | The carrier has given the parcel up. Final |

#### Values of scan `event`

| value | meaning |
| --- | --- |
| `accepted` | Taken over from us |
| `sorted` | Passed a depot |
| `left_country` | Left the country |
| `arrived_in_country` | Reached the country it is addressed to |
| `attempt_failed` | Delivery tried, nobody took it |
| `delivered` | Handed over |

An unfinished parcel has `delivered_date` null and a status other than `delivered`. `under_inquiry` is an open state: no field says more than
that.

# Benchboard

The hosted tracker for the repair bench. Every RMA number is a card there. Cards are moved with the tablet at the bench. It doesn't know about
first deliveries, and it holds no names and no reasons.

### /v1/orders/{order}/rmas

Every card for this order, oldest number first. Empty list if no RMA number was ever issued.

| field | meaning |
| --- | --- |
| `order` | The order asked for |
| `rmas` | List of cards |
| `rmas[].rma` | RMA number |
| `rmas[].order` | The order |
| `rmas[].kind` | `repair` or `return` |
| `rmas[].item` | Product name |
| `rmas[].stage` | Stage of the card, see below |
| `rmas[].issued_date` | Day the number was issued |
| `as_of` | Time of the answer |

### /v1/rmas/{rma}

One card.

| field | meaning |
| --- | --- |
| `rma` | RMA number |
| `order` | The order |
| `kind` | `repair` or `return` |
| `item` | Product name |
| `stage` | Stage of the card, see below |
| `issued_date` | Day the number was issued |
| `arrived_date` | Day the item arrived. Null until it is booked in as the item from the order |
| `item_check` | `matched`: it is the item from the order. `open`: something arrived, and it isn't settled whether it is that item. Null while nothing has arrived |
| `started_date` | Day the repair began, or null |
| `finished_date` | Day the repair was finished, or null |
| `return_batch` | Batch the repaired item goes back with. Null until the repair is finished |
| `sent_back_date` | Day the repaired item left, or null |
| `return_tracking` | Tracking number of the way back, or null |
| `closed_date` | Day the card was closed, or null |
| `as_of` | Time of the answer |

### /v1/rmas/{rma}/events

Everything that happened to one card, oldest first.

| field | meaning |
| --- | --- |
| `rma` | RMA number |
| `order` | The order |
| `events` | List of events |
| `events[].order` | The order |
| `events[].at` | When |
| `events[].event` | Kind of event, see below |
| `as_of` | Time of the answer |

#### Values of card `stage`

| value | meaning |
| --- | --- |
| `issued` | The number was issued. Nothing has arrived |
| `expired` | Nothing arrived within the 14 days |
| `received` | The item is here and waits. No work has begun |
| `in_repair` | Being repaired |
| `finished` | Repaired, waits for its batch |
| `sent_back` | The carrier has the repaired item |
| `closed` | Done: the repaired item was delivered, or the return was dealt with |
| `unset` | The card was taken off the board's columns and has no stage. It says nothing about the item or the repair |

#### Values of card `event`

| value | meaning |
| --- | --- |
| `number_issued` | The number was issued |
| `item_arrived` | The item was booked in |
| `check_opened` | Somebody doubted that what arrived is the item from the order. There is no matching closing event: the check ends with `item_arrived` |
| `repair_started` | Work began |
| `repair_finished` | Work ended, and a return batch was set |
| `sent_back` | The carrier took it |
| `closed` | The card was closed |

An unfinished repair has `finished_date` and `return_batch` null. A card with `item_check` `open` is an open state: neither the arrival nor the stage
is settled.
