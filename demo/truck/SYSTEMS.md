# Parcel Desk: systems we rely on

Two systems outside our own software. Both have a read-only HTTP API that is addressed by path only. Every response is a JSON
object with an `as_of` timestamp, the moment it was read. Timestamps, dates and times of day have the same format as in
`SCHEMA.md`. A path for an ID that the system does not know does not exist. The lists per order exist for every order; they are
empty if the system holds nothing. In the field lists, `x[].y` is field `y` of each object in list `x`.

If a system is down, no path answers and all we have is `{"unavailable": true}`. That says nothing about the order.

## `carrier`: the carrier's booking system

The carrier is the authority on pickup bookings, their date and window, and on whether a parcel has been scanned. Our
`pickups.jsonl` is a copy of it. It knows nothing about label purchases and holds nothing for orders of the test environment.
Names of drivers are not in the API, they come with the day sheet.

Three departments write into it. The booking office keeps the bookings, dispatch keeps the drivers' list, and the phone desk
keeps wishes for changes. Normally a booking and its dispatch entry match within minutes: `requested` or `confirmed` goes with
`waiting` or `planned`, `cancelled` with `cancelled`, `failed` with `failed`, `collected` with `done`. If they do not match, the
carrier itself has not settled the booking. Neither of the two overrides the other.

### `/v1/orders/{order}/pickups`

Everything the carrier holds for one order.

| field | format | meaning |
|---|---|---|
| `order` | `PK-` number | order |
| `as_of` | timestamp | when it was read |
| `pickups[].pickup_id` | `PU-` number | booking ID |
| `pickups[].order` | `PK-` number | order |
| `pickups[].collect_point` | text | place the driver is sent to |
| `pickups[].status` | one of `requested`, `confirmed`, `cancelled`, `failed`, `collected` | state at the booking office, see below |
| `pickups[].date` | date | day of the collection, `null` until planned |
| `pickups[].window_from` | time | start of the window, `null` until planned |
| `pickups[].window_to` | time | end of the window, `null` until planned |
| `pickups[].sequence` | number | number of the last change |
| `pickups[].requested_at` | timestamp | when it was booked |
| `pickups[].updated_at` | timestamp | when it last changed |
| `dispatch[].pickup_id` | `PU-` number | booking |
| `dispatch[].order` | `PK-` number | order |
| `dispatch[].state` | one of `waiting`, `planned`, `cancelled`, `failed`, `done` | state at dispatch, see below |
| `dispatch[].updated_at` | timestamp | when it last changed |
| `scans[].scan_id` | `SC-` number | scan or visit |
| `scans[].pickup_id` | `PU-` number | booking the driver came for |
| `scans[].order` | `PK-` number | order |
| `scans[].at` | timestamp | time of the scan |
| `scans[].result` | one of `collected`, `not_collected` | whether the driver took the parcel |
| `changes[].change_id` | `CH-` number | wish for a change, made by phone |
| `changes[].pickup_id` | `PU-` number | booking to be changed |
| `changes[].order` | `PK-` number | order |
| `changes[].change` | one of `move`, `cancel`, `reinstate` | what was asked; `reinstate` brings a cancelled booking back under the same ID |
| `changes[].to_date` | planned date | day asked for, `null` for a cancellation |
| `changes[].state` | one of `received`, `accepted`, `refused` | see below |
| `changes[].received_at` | timestamp | when the phone desk wrote it down |
| `changes[].decided_at` | timestamp | when it was decided, `null` if it is not |

Booking `status`: `requested`: received, not yet accepted. `confirmed`: accepted and active; without date and window the carrier
has not given a time yet. `cancelled`: will not take place. `failed`: the driver came and left without the parcel, the booking is
closed. `collected`: the parcel was scanned and is with the carrier.

Dispatch `state`: `waiting`: on the list without a time. `planned`: on the list with a time. `cancelled`: the booking is
cancelled at dispatch. `failed` and `done`: the driver has been there, without or with the parcel.

Change `state`: `received`: written down, nobody has decided. `accepted`: the booking was changed. `refused`: the booking stays
as it was.

### `/v1/pickups/{pickup_id}`

One booking as the booking office has it.

| field | format | meaning |
|---|---|---|
| `pickup_id` | `PU-` number | booking ID |
| `order` | `PK-` number | order |
| `collect_point` | text | place the driver is sent to |
| `status` | one of `requested`, `confirmed`, `cancelled`, `failed`, `collected` | as above |
| `date` | date | as above |
| `window_from` | time | as above |
| `window_to` | time | as above |
| `sequence` | number | number of the last change |
| `requested_at` | timestamp | when it was booked |
| `updated_at` | timestamp | when it last changed |
| `as_of` | timestamp | when it was read |

### `/v1/pickups/{pickup_id}/dispatch`

The same booking as dispatch has it.

| field | format | meaning |
|---|---|---|
| `pickup_id` | `PU-` number | booking |
| `order` | `PK-` number | order |
| `state` | one of `waiting`, `planned`, `cancelled`, `failed`, `done` | as above |
| `updated_at` | timestamp | when it last changed |
| `as_of` | timestamp | when it was read |

## `label-store`: the store of issued labels

The label store is the authority on the labels it holds: their status and their PDF. Our `labels.jsonl` is a copy of it. It
learns of a purchase from the purchase service, normally within a minute. It keeps no attempts, quotes or drafts, so it cannot
say why it has no label for a purchase or whether that purchase went through. If the purchase log has a completed purchase and
the store has no label for it, one of the two is wrong, and only a comparison by hand can find out which.

### `/v1/orders/{order}/labels`

Every label the store holds for one order.

| field | format | meaning |
|---|---|---|
| `order` | `PK-` number | order |
| `as_of` | timestamp | when it was read |
| `labels[].label_id` | `LB-` number | label ID |
| `labels[].order` | `PK-` number | order |
| `labels[].environment` | one of `live`, `test` | which kind of key can read it |
| `labels[].status` | one of `active`, `used`, `voided`, `sample` | see below |
| `labels[].purchased_at` | timestamp | when it was issued |
| `labels[].used_at` | timestamp | first carrier scan, `null` if unused |
| `labels[].voided_at` | timestamp | when it was voided, `null` if it was not |

Label `status`: `active`: valid and unused. `used`: valid, the parcel is with the carrier. `voided`: can no longer be used,
carriers refuse it. `sample`: a test label, it can be downloaded with a test key but not shipped.

### `/v1/labels/{label_id}`

One label.

| field | format | meaning |
|---|---|---|
| `label_id` | `LB-` number | label ID |
| `order` | `PK-` number | order |
| `environment` | one of `live`, `test` | as above |
| `status` | one of `active`, `used`, `voided`, `sample` | as above |
| `purchased_at` | timestamp | when it was issued |
| `used_at` | timestamp | first carrier scan, `null` if unused |
| `voided_at` | timestamp | when it was voided, `null` if it was not |
| `as_of` | timestamp | when it was read |
