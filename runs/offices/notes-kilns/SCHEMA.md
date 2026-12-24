# Cinder Lane Kilns: tables in the office

The office machine keeps these files next to the `kiln` tool. Every `.jsonl` file has one flat JSON object per line, with the same
columns on every line and `null` where there is nothing. Dates are `YYYY-MM-DD`, times are `YYYY-MM-DDTHH:MM:SS`, both London time.

Some general facts:

- A booking (`KB-…`) is the order. A member (`M-…`) is the person. Passes and inductions belong to the member, so they are found
  through `member_id` in `bookings.jsonl`. One member can have several bookings.
- The files are not a full history. Finished bookings are cleared out by hand now and then, together with their other rows.
- Every firing also has shelves for classes and partner studios. They are not in these files, so the number of entries does not show
  whether a firing is full.
- Firing numbers count up by date. Bisque firings are on Tuesdays, glaze firings on Fridays.
- Columns marked "internal" and the whole of `staff-notes.md` can hold names of staff, money matters, reasons and private remarks.

## `bookings.jsonl`

One line is one booking. Local copy of the bookings on the booking server, written at each `kiln book`. If the connection drops, a new
booking is missing here until the next one goes through. The row does not say where the booking stands; that is in `shelf_entries.jsonl`.

| column | meaning |
|---|---|
| `booking_id` | booking number, `KB-` and digits. Identifies the row and is the order |
| `github` | GitHub account of the customer |
| `member_id` | the customer in the member register, `M-` and digits |
| `kind` | `bisque` or `glaze` |
| `pieces` | number of pieces the customer announced |
| `made_at` | when the booking was made. A later time is a newer booking |

## `shelf_entries.jsonl`

One line is one entry of a booking in a firing: a place or a spot on the waiting list. A move closes the entry and opens the next one.
Local copy of the entries on the booking server, written at each change. It falls behind only while the server can't be reached.

| column | meaning |
|---|---|
| `entry_id` | `E-` and digits. Identifies the entry |
| `booking_id` | the booking it belongs to |
| `entry_no` | 1, 2, 3 … within the booking. The highest number is the newest entry |
| `firing_id` | the firing, `F-` and digits |
| `firing_on` | day of that firing |
| `status` | see below |
| `waiting_no` | number in the queue when it joined the waiting list, only while `waiting` |
| `opened_at` | when the entry was made |
| `changed_at` | when `status` last changed |
| `closed_reason` | internal: why an entry was cancelled |
| `handled_by` | internal: member of staff who last dealt with the entry, null if nobody did |
| `note` | internal: free text |

Values of `status`:

| value | meaning |
|---|---|
| `confirmed` | the booking has a place in this firing |
| `waiting` | the booking is on the waiting list and has no place |
| `moved` | closed, the booking went on to another firing with the next `entry_no` |
| `cancelled` | closed, the place or spot was given up or taken back. A cancelled booking is not opened again |
| `lapsed` | closed, the firing was loaded without this booking |
| `used` | closed, the pots were loaded. What happened to them since is in `pot_labels.jsonl` |
| `null` | the entry exists, but the tool has no status for it. This can happen when the server stops in the middle of its work. The status is not known then |

## `firings.jsonl`

One line is one firing in the calendar. It belongs to no single booking; `shelf_entries.jsonl` and `pot_labels.jsonl` point to it.

| column | meaning |
|---|---|
| `firing_id` | `F-` and digits. Identifies the firing. A higher number is a later firing |
| `kind` | `bisque` or `glaze` |
| `firing_on` | day of the firing |
| `booking_until` | when booking closes |
| `list_until` | when places from the waiting list stop being given out |
| `plan_checked_at` | when a coordinator compared the paper shelf plan with the entries, usually on the evening before the firing. Null: not done |
| `coordinator` | internal: who looks after the firing |

## `pot_labels.jsonl`

One line is one label printed for the pots of a booking. Every step on the way through the workshop gets a new label. The labels are
the office's copy of what the workshop tracker holds. The tracker is updated on the tablet at the kiln; a row appears here only when
somebody also prints the label. If no label was printed after a step, the newest row still shows the step before.

| column | meaning |
|---|---|
| `label_no` | counts up. For the same `lot_id` the highest number is the newest label |
| `label_at` | when the label was printed |
| `lot_id` | the pots of one booking in one firing, `L-` and digits. Identifies the pots |
| `booking_id` | the booking they belong to |
| `firing_id` | the firing |
| `stage` | see below |
| `self_loaded` | true if the customer loaded the shelf, false if a volunteer did, null before loading |
| `unloaded_on` | day the pots came out of the kiln, null before that |
| `extended_on` | day `kiln keep` was used for these pots, null if it was not |
| `condition` | `intact` or `damaged`, as seen at unloading |
| `handled_by` | internal: who printed the label |
| `note` | internal: free text |

Values of `stage`:

| value | meaning |
|---|---|
| `on_table` | brought in, on the loading table |
| `in_kiln` | loaded |
| `to_collect` | unloaded, on the collection rack |
| `collected` | picked up |
| `given_away` | not picked up in time and given away |

## `passes.jsonl`

One line is one period of a kiln pass. Local copy of the member register, written at each change and in full every night. If the
register can't be reached, changes are missing until the next night. A period stays here for a year after it ended.

| column | meaning |
|---|---|
| `pass_id` | `P-` and digits. Identifies the period |
| `member_id` | the member. Leads to the booking through `bookings.jsonl` |
| `status` | see below |
| `valid_from` | first day |
| `valid_until` | last day. For the same member, the later day is the newer period |
| `granted_via` | `induction` or `refresher` |
| `granted_at` | when the row was made in the register |

Values of `status`:

| value | meaning |
|---|---|
| `active` | valid today |
| `ended` | the last day is over |
| `awaiting_signoff` | the induction evening has taken place, but no result was entered. The row has no days, and it does not say whether a pass will follow |

## `inductions.jsonl`

One line is one slot of a member in an induction evening. Local copy of the member register, copied together with `passes.jsonl`.
Slots stay here for two years.

| column | meaning |
|---|---|
| `induction_id` | `I-` and digits. Identifies the slot |
| `member_id` | the member. Leads to the booking through `bookings.jsonl` |
| `slot_no` | 1, 2 … for the member. The highest number is the newest slot |
| `induction_on` | the Wednesday of the evening |
| `status` | see below |
| `attendance` | `full` or `partial`, null if the evening has not been attended |
| `result` | `passed` or `not_passed`, null if none was entered |
| `sheet_no` | number of the filed sign-off sheet of this person, `S-` and digits, null if none is filed |
| `booked_at` | when the slot was booked |
| `changed_at` | when `status` last changed |
| `lead` | internal: who teaches the evening |
| `handled_by` | internal: member of staff who last dealt with the slot |
| `note` | internal: free text |

Values of `status`:

| value | meaning |
|---|---|
| `booked` | the member has a slot in this evening |
| `cancelled` | the slot was given up before the evening. A replacement has the next `slot_no` |
| `attended` | the member was there. `attendance` and `result` say more |
| `missed` | the member did not come |

## `charges.jsonl`

One line is one item of money. All of it is internal.

| column | meaning |
|---|---|
| `charge_no` | `C-` and digits. Identifies the item. A higher number is newer |
| `posted_at` | when it was entered |
| `member_id` | the member |
| `booking_id` | the booking, null if it is about something else |
| `kind` | internal: `shelf_fee`, `refund`, `chargeback` or `studio_fine` |
| `amount` | internal: pounds |
| `status` | internal: `paid`, `paid_late`, `waived`, `refunded`, `open` or `closed` |
| `reason` | internal: free text |
| `handled_by` | internal: member of staff, null if it ran by itself |

## `desk_log.jsonl`

One line is one contact with a customer by phone, by mail or at the desk. A contact does not change anything by itself.

| column | meaning |
|---|---|
| `contact_no` | counts up. Identifies the contact. A higher number is newer |
| `contact_at` | when it was |
| `member_id` | the member |
| `booking_id` | the booking it was about, null if none was named |
| `channel` | `phone`, `mail` or `desk` |
| `topic` | one or two words |
| `taken_by` | internal: member of staff |
| `note` | internal: free text |

## `tool_log.jsonl`

One line is one command that reached the server of the `kiln` tool. Lines are kept for about six weeks. `list` is only logged when it
fails.

| column | meaning |
|---|---|
| `log_no` | counts up. Identifies the line. A higher number is newer |
| `run_at` | when the command arrived |
| `command` | `book`, `move`, `cancel`, `keep`, `induct`, `refresh` or `list` |
| `booking_id` | the booking, null for `induct`, `refresh` and `list` |
| `member_id` | the member |
| `firing_id` | the firing named in the command (for `move`: the new one), otherwise null |
| `outcome` | `ok`: carried out. For `book` that can be a place or a spot on the waiting list. `refused`: not allowed. `error`: the server failed |
| `reply` | `delivered` or `not_delivered`: whether the answer reached the customer's computer |
| `run_by` | internal: the GitHub account or the member of staff who ran it |

## `staff-notes.md`

Short remarks by staff, one per line, with time and name. Internal. The newest one is at the bottom.
