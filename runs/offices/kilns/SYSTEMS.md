# Cinder Lane Kilns: systems the workshop relies on

There are three systems. Each has a read-only HTTP API that is addressed by path only. Every response is a JSON object with `as_of`,
the London time of the answer (`YYYY-MM-DDTHH:MM:SS`). Dates are `YYYY-MM-DD`. Where a system knows a booking or a member but holds
nothing for it, the list is empty. A path that does not exist gives a 404. A system that can't be reached gives no answer at all.

In the data folders, `systems/<system>.json` maps each path to its response. A system that is down that day is
`{"unavailable": true}`.

# System `booking-server`

The server behind the `kiln` tool. It is the authority on bookings, places and waiting lists. The office copies are `bookings.jsonl`
and `shelf_entries.jsonl`. It does not know where the pots are.

## `/v1/bookings/{booking_id}`

One booking with all its entries, oldest first.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `booking_id` | the booking |
| `member_id` | the member who made it |
| `kind` | `bisque` or `glaze` |
| `made_at` | when it was made |
| `entries` | list of entries, each with the fields of `/v1/entries/{entry_id}` except `as_of` |

## `/v1/entries/{entry_id}`

One entry of a booking in a firing.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `entry_id` | the entry |
| `booking_id` | the booking it belongs to |
| `entry_no` | 1, 2, 3 … within the booking, the highest is the newest |
| `firing_id` | the firing |
| `firing_on` | day of the firing |
| `status` | see below |
| `waiting_no` | number in the queue when it joined the waiting list, only while `waiting` |
| `opened_at` | when the entry was made |
| `changed_at` | when `status` last changed |

Values of `status`:

| value | meaning |
|---|---|
| `confirmed` | has a place in the firing |
| `waiting` | on the waiting list, no place |
| `moved` | closed, replaced by the entry with the next `entry_no` |
| `cancelled` | closed for good |
| `lapsed` | closed, the firing was loaded without this booking |
| `used` | closed, the pots were loaded |
| `null` | unfinished: the server has lost the status of this entry and can't tell what it was. It stays like this until a coordinator sets it |

## `/v1/members/{member_id}/bookings`

All bookings the server holds for a member, oldest first.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `member_id` | the member |
| `bookings` | list of objects with `booking_id`, `member_id`, `kind` and `made_at` as above |

# System `member-register`

The register of people who may use shared kilns, run together with other workshops. It is the authority on kiln passes and inductions.
The office copies are `passes.jsonl` and `inductions.jsonl`. It does not know bookings.

## `/v1/members/{member_id}`

Everything the register holds for a member. Both lists are empty if there is nothing.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `member_id` | the member |
| `passes` | list of passes, oldest first, each with the fields of `/v1/passes/{pass_id}` except `as_of` |
| `inductions` | list of slots, oldest first, each with the fields of `/v1/inductions/{induction_id}` except `as_of` |

## `/v1/passes/{pass_id}`

One period of a kiln pass. Periods that ended more than a year ago are not shown.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `pass_id` | the period |
| `member_id` | the member it belongs to |
| `status` | see below |
| `valid_from` | first day |
| `valid_until` | last day |
| `granted_via` | `induction` or `refresher` |
| `granted_at` | when it was entered |

Values of `status`:

| value | meaning |
|---|---|
| `active` | valid today |
| `ended` | the last day is over |
| `awaiting_signoff` | unfinished: the evening has taken place and the lead has not entered a result. There are no days yet, and a pass may or may not follow |

## `/v1/inductions/{induction_id}`

One slot in an induction evening. Slots older than two years are not shown.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `induction_id` | the slot |
| `member_id` | the member it belongs to |
| `slot_no` | 1, 2 … for the member, the highest is the newest |
| `induction_on` | day of the evening |
| `status` | see below |
| `attendance` | `full`, `partial` or null |
| `result` | `passed`, `not_passed` or null if none was entered |
| `booked_at` | when it was booked |
| `changed_at` | when `status` last changed |

Values of `status`:

| value | meaning |
|---|---|
| `booked` | has a slot in this evening |
| `cancelled` | given up before the evening |
| `attended` | was there |
| `missed` | did not come |

# System `workshop-tracker`

The tracker on the tablet at the kiln. It is the authority on where the pots are: brought in, loaded, unloaded, collected. The office
copy is `pot_labels.jsonl`. It learns of a booking when the pots arrive, so a booking whose pots have not come in has an empty list.

## `/v1/bookings/{booking_id}/lots`

Everything the tracker holds for a booking.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `booking_id` | the booking |
| `lots` | list of lots, oldest first, each with the fields of `/v1/lots/{lot_id}` except `as_of` |

## `/v1/lots/{lot_id}`

The pots of one booking in one firing.

| field | meaning |
|---|---|
| `as_of` | time of the answer |
| `lot_id` | the pots |
| `booking_id` | the booking they belong to |
| `firing_id` | the firing |
| `status` | see below |
| `dropped_at` | when they were brought in |
| `loaded_at` | when they were loaded, null before that |
| `self_loaded` | true if the customer loaded the shelf, false if a volunteer did, null before loading |
| `unloaded_on` | day they came out of the kiln, null before that |
| `condition` | `intact` or `damaged`, null before unloading |
| `extended_on` | day `kiln keep` was used, null if it was not |
| `collected_at` | when they were picked up, null before that |

Values of `status`:

| value | meaning |
|---|---|
| `on_table` | on the loading table |
| `in_kiln` | loaded, not unloaded yet |
| `to_collect` | unloaded, on the collection rack |
| `collected` | picked up |
| `given_away` | not picked up in time and given away |
