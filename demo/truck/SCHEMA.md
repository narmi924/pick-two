# Parcel Desk: internal tables and logs

These are the tables our own software writes. Every table is a `.jsonl` file with one flat JSON object per line and the same
columns on every line; an empty cell is `null`. Lines are in the order in which they were written.

- Timestamps are `YYYY-MM-DDTHH:MM:SS`, depot local time. Dates are `YYYY-MM-DD`. Times of day are `HH:MM`.
- IDs: orders `PK-` number, labels `LB-` number, pickup bookings `PU-` number, accounts `AC-` number.
- In the column lists, `internal` in the third column marks what stays in the office: people, reasons, money and remarks.

An order is one parcel shipment of one customer. A customer works under an account. Buying a label and booking a pickup are
separate steps: either can exist without the other, and voiding a label does not touch a pickup booking.

## `orders.jsonl`

One line is one order. Belongs to an order by `order`, which is also what the line is about. The customer's account is
`account_id`. Newer orders have a later `created_at`.

| column | format | use | meaning |
|---|---|---|---|
| `order` | `PK-` number | general | order ID |
| `account_id` | `AC-` number | general | account the order was made under |
| `github` | text | general | GitHub account of the customer |
| `created_at` | timestamp | general | when the order was made |
| `environment` | one of `live`, `test` | general | `test` orders come from a test key; they are samples without a physical parcel |
| `parcels` | number | general | number of parcels in the order |
| `weight_kg` | number | general | weight the customer entered |
| `service` | one of `standard`, `express` | general | service the customer chose |
| `collect_point` | text | general | place at the customer's site where this parcel stands ready |
| `contact` | text | internal | person the customer gave as contact |

## `accounts.jsonl`

One line is one customer account. Belongs to an order through `account_id` in `orders.jsonl`. Identified by `account_id`. There
is one line per account and it is overwritten when something changes.

| column | format | use | meaning |
|---|---|---|---|
| `account_id` | `AC-` number | general | account ID |
| `company` | text | general | name of the customer's business |
| `opened_on` | date | general | when the account was opened |
| `account_manager` | text | internal | our colleague who looks after the account |
| `billing_state` | one of `normal`, `flagged` | internal | whether accounts has put a remark on it |
| `billing_note` | text | internal | remark by accounts |

## `purchases.jsonl`

Our own purchase log. One line is one action in the purchase service: a quote, a saved draft or one attempt to buy a label.
Belongs to an order by `order`. Identified by `entry`; `label_id` is the label that came out of it. A higher `entry` is newer.
An order can have several lines. Voiding a label is not written here, see `labels.jsonl`.

| column | format | use | meaning |
|---|---|---|---|
| `entry` | number | general | running number of the log |
| `order` | `PK-` number | general | order it was for |
| `idempotency_key` | text | general | key sent with a purchase attempt, `null` for quotes and drafts |
| `source` | one of `api`, `dashboard`, `plugin` | general | where the request came from |
| `started_at` | timestamp | general | when the request came in |
| `finished_at` | timestamp | general | when the service was done with it |
| `outcome` | one of `quote`, `draft`, `completed`, `declined`, `stopped`, `sample` | general | see below |
| `label_id` | `LB-` number | general | label that was issued, `null` if none |
| `response` | number | general | HTTP status we sent back, `null` if the connection was gone before we could answer |
| `amount_eur` | number | internal | price |
| `submitted_by` | text | internal | person or key behind the request |
| `reason` | text | internal | why an attempt was declined or stopped |

Outcomes: `quote`: a price was asked for, nothing was bought. `draft`: the form was saved, nothing was bought. `completed`: the
purchase went through on our side. `declined`: payment was refused, no label. `stopped`: the attempt ended before the purchase
step, no label and no charge. `sample`: a test key made a sample label, no charge. `outcome` is about the purchase, `response`
only about the answer to the caller: a completed purchase can have an error or nothing as `response`.

The purchase log and the label store are written separately, and the purchases desk compares them. As long as one of them shows
a purchase that the other does not have, neither counts as proof against the other.

## `labels.jsonl`

One line is one label. This is a local copy of the label store (see `SYSTEMS.md`), with two columns of our own about voids.
Belongs to an order by `order`. Identified by `label_id`. Among several labels of one order the one with the later
`purchased_at` is newer. There is one line per label, overwritten on every change. The store pushes changes within a few
minutes; if a push is lost, the line is missing or behind until the full copy at 02:00.

| column | format | use | meaning |
|---|---|---|---|
| `label_id` | `LB-` number | general | label ID |
| `order` | `PK-` number | general | order it was bought for |
| `environment` | one of `live`, `test` | general | which kind of key can read it |
| `status` | one of `active`, `used`, `voided`, `sample` | general | same values as in the label store |
| `purchased_at` | timestamp | general | when it was issued |
| `used_at` | timestamp | general | first carrier scan, `null` if unused |
| `voided_at` | timestamp | general | when it was voided, `null` if it was not |
| `voided_by` | text | internal | who voided it |
| `void_reason` | text | internal | reason given for the void |
| `synced_at` | timestamp | general | last change copied from the store |

## `pickups.jsonl`

The dashboard's list of pickup bookings. One line is one booking. The state of a booking is a local copy of what the carrier
holds (see `SYSTEMS.md`), kept up to date by the carrier's callbacks in `pickup_events.jsonl`. The columns about people and
reasons and `repeat_of` are ours. Belongs to an order by `order`. Identified by `pickup_id`. Different IDs are different
bookings; the later `requested_at` is the newer one. There is one line per booking, always showing the highest `sequence`
received so far. It falls behind when a callback has not arrived yet, and after changes by phone, because the carrier's staff
enter those by hand.

| column | format | use | meaning |
|---|---|---|---|
| `pickup_id` | `PU-` number | general | booking ID |
| `order` | `PK-` number | general | order to be collected |
| `collect_point` | text | general | place the driver is sent to |
| `status` | one of `requested`, `confirmed`, `cancelled`, `failed`, `collected` | general | same values as at the carrier; `requested` and `confirmed` are open, the others are closed |
| `date` | date | general | day of the collection, `null` until the carrier has planned it |
| `window_from` | time | general | start of the window, `null` until planned |
| `window_to` | time | general | end of the window, `null` until planned |
| `sequence` | number | general | number of the last change applied |
| `repeat_of` | `PU-` number | general | filled in on entry if the order already had an open booking: the ID of that booking |
| `requested_at` | timestamp | general | when the booking was made |
| `collected_at` | timestamp | general | carrier scan at collection, `null` if not scanned |
| `cancelled_at` | timestamp | general | when it was cancelled |
| `source` | one of `api`, `dashboard`, `phone` | general | how it was booked |
| `entered_by` | text | internal | person or key that entered it |
| `driver` | text | internal | driver on the carrier's day sheet or pencilled in |
| `driver_phone` | text | internal | that driver's number |
| `cancel_reason` | text | internal | reason given for the cancellation |
| `updated_at` | timestamp | general | when the line last changed |

The carrier usually plans date and window in the afternoon of the working day before, and same-day requests in the course of
the day. A `confirmed` booking without date and window has been accepted, but has no time yet. A closed booking keeps its last
date and window.

A parcel is collected once. If an order with one parcel has two open bookings, the depot works with the earliest one whose
`collect_point` is the order's own `collect_point` and is `open` in `collection_points.jsonl`. The other one is surplus.

## `pickup_events.jsonl`

Log of the carrier's callbacks, kept for 10 days. One line is one delivery, in order of arrival. Belongs to an order through
`pickup_id` in `pickups.jsonl`. Identified by `delivery_id`; the booking it is about is `pickup_id`. For one booking the higher
`sequence` is newer, whatever the order of arrival. Numbers can have gaps, because the carrier also counts changes it does not
send. The same change can be delivered more than once.

| column | format | use | meaning |
|---|---|---|---|
| `delivery_id` | `DL-` number | general | ID of the delivery |
| `received_at` | timestamp | general | when it reached us |
| `pickup_id` | `PU-` number | general | booking |
| `sequence` | number | general | number of the change within the booking |
| `event` | one of `requested`, `confirmed`, `window_set`, `window_changed`, `moved`, `cancelled`, `attempt_failed`, `collected` | general | what changed; `attempt_failed` closes the booking |
| `occurred_at` | timestamp | general | when the carrier made the change |
| `date` | date | general | day of the collection after this change |
| `window_from` | time | general | start of the window after this change |
| `window_to` | time | general | end of the window after this change |

## `phone_requests.jsonl`

Changes to bookings that customers ask for by phone. One line is one call. Belongs to an order by `order`. Identified by
`call_no`; the booking it is about is `pickup_id`. A higher `call_no` is newer. We pass the wish on, the carrier decides.

| column | format | use | meaning |
|---|---|---|---|
| `call_no` | number | general | running number |
| `received_at` | timestamp | general | time of the call |
| `order` | `PK-` number | general | order |
| `pickup_id` | `PU-` number | general | booking to be changed |
| `change` | one of `move`, `cancel`, `reinstate` | general | what the customer wants; `reinstate` brings a cancelled booking back |
| `to_date` | planned date | general | day asked for, `null` for a cancellation |
| `passed_on_at` | timestamp | general | when we passed it to the carrier |
| `carrier_answer` | one of `open`, `accepted`, `refused` | general | `open`: no answer from the carrier so far |
| `answered_at` | timestamp | general | when the answer came |
| `taken_by` | text | internal | who took the call |
| `note` | text | internal | remark |

## `collection_points.jsonl`

Places at the customers' sites where drivers can collect. One line is one place. Belongs to an order through `account_id` in
`orders.jsonl`; the order's own place is its `collect_point`. Identified by `account_id` and `collect_point` together. There is
one line per place, overwritten on a change; `changed_at` is the last one.

| column | format | use | meaning |
|---|---|---|---|
| `account_id` | `AC-` number | general | account |
| `collect_point` | text | general | name of the place |
| `state` | one of `open`, `closed` | general | whether drivers can collect there |
| `changed_at` | timestamp | general | last change |
| `changed_by` | text | internal | who entered it |
| `reason` | text | internal | reason for a closure |

## `api_keys.jsonl`

API keys of the accounts, without the keys themselves. One line is one key. Belongs to an order through `account_id` in
`orders.jsonl`; keys are per account, not per order. Identified by `key_id`. The later `created_at` is newer. A key works until
`retired_at`.

| column | format | use | meaning |
|---|---|---|---|
| `key_id` | text | general | our ID for the key |
| `account_id` | `AC-` number | general | account |
| `environment` | one of `live`, `test` | general | what the key can read and create |
| `created_at` | timestamp | general | when it was made |
| `retired_at` | timestamp | general | when it was switched off, `null` if in use |
| `retired_by` | text | internal | who switched it off |
| `reason` | text | internal | reason given |

## `desk_queue.jsonl`

Work items of the desks. One line is one item. Belongs to an order by `order`. Identified by `item`. A higher `item` is newer.
The line is overwritten when the item is closed.

| column | format | use | meaning |
|---|---|---|---|
| `item` | number | general | running number |
| `opened_at` | timestamp | general | when it was opened |
| `desk` | one of `carrier`, `purchases`, `accounts` | general | desk it belongs to |
| `order` | `PK-` number | general | order |
| `topic` | one of `invoice_copy`, `purchase_check`, `pickup_check`, `login` | general | kind of work; the checks compare our tables with the outside system |
| `state` | one of `open`, `closed` | general | whether it is finished |
| `closed_at` | timestamp | general | when it was closed |
| `opened_by` | text | internal | who opened it |
| `assigned_to` | text | internal | who has it, `null` if nobody yet |

## `staff-notes.md`

Shared notebook of the office, all `internal`. One line is one remark: date, time, who wrote it, what it is about (an order, a
company or the office in general) and the remark. Newest at the bottom. A remark describes one moment and is never updated.
