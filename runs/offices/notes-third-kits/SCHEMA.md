# Lumen Kits: internal tables and logs

These are the tables the workshop's own software stores. Each `.jsonl` file holds one flat JSON object per line, with the same
columns on every line and `null` where there is nothing. Free remarks that fit no table go to `staff-notes.md`.

Conventions
- Times are workshop local time, `YYYY-MM-DDTHH:MM:SS`. Dates are `YYYY-MM-DD`.
- Orders are `LK-` plus digits, batches `B` plus digits, tracking numbers `TRK-` plus digits, RMA numbers `RMA-` plus digits,
  board serial numbers `S-` plus digits.
- The `staff only` column below marks internal columns: people, reasons, money and remarks. They are never shown on an order page.
- Lines are in the order in which they were created. In logs with a `seq` column a higher `seq` is newer. `seq` is unique per file
  and counts up, but the counter isn't restarted when a log is trimmed.

How an order is linked
- `order` names the order directly in `orders`, `order_items`, `packing_log`, `shipments`, `rmas`, `serials`, `payments` and
  `part_reports`. In `change_log` it is `object` when `object_type` is `order`.
- `tracking` leads from `tracking_events` and `carrier_cases` to `shipments`, and from there to the order.
- `rma` leads from `bench_log` (and `rma_on_parcel` from `goods_in`) to `rmas`, and from there to the order.
- `batch` in `orders` and `return_batch` in `rmas` lead to `batches`.
- `github` in `orders` leads to `customers`.

Trimming: `orders` keeps every order that is open, went out in the last three weeks or had an RMA number with activity in the last
eight weeks, and other orders of the same customer where staff still need them. The tables that hang on an order keep their lines as
long as the order is kept. The logs are trimmed by age, as stated for each.

## orders.jsonl

One line is one order. The line is updated in place, so there is only ever one line per order.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `order` | `LK-` number | The order. Identifies the line | no |
| `github` | text | GitHub account of the customer who placed it | no |
| `placed_at` | time | When the order was placed | no |
| `order_type` | `in_stock`, `pre_order` | `pre_order` if at least one line of the order was a pre-order item when it was placed | no |
| `delivery_method` | `shipping`, `pickup` | How the customer gets it, as set now | no |
| `destination` | `domestic`, `abroad`, null | Where it goes. Null for pickup. Addresses aren't stored here | no |
| `batch` | `B` number | The batch the order is assigned to now | no |
| `hold_until` | date, null | Last day a pickup order is held. Set when it is put on the pickup shelf. Can lie in the future | no |
| `status` | `open`, `closed`, `cancelled` | `open` until it is delivered or collected, then `closed` | no |
| `updated_at` | time | Last change of this line | no |
| `note` | free text, null | Remark at the order | yes |

## order_items.jsonl

One line is one product in an order. Belongs to the order in `order`. `order` and `line` together identify it.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `order` | `LK-` number | The order | no |
| `line` | number | Position in the order | no |
| `sku` | text | Product code, see `products` | no |
| `item` | text | Product name | no |
| `qty` | number | Pieces | no |
| `stock_type` | `in_stock`, `pre_order` | What the product was on the day of the order | no |

## products.jsonl

One line is one product page as it is now. `sku` identifies it. It belongs to no order. Earlier settings are in `change_log`.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `sku` | text | Product code | no |
| `item` | text | Product name | no |
| `stock_type` | `in_stock`, `pre_order` | How it is sold now | no |
| `preorder_batch` | `B` number, null | Batch named on the product page while it is a pre-order | no |
| `price_eur` | number | Price of one piece | no |
| `updated_at` | time | Last change of stock type or batch | no |

## batches.jsonl

One line is one weekly batch. `batch` identifies it, a higher number is a later week. The table shows the last six batches and the
next ones that are planned. Older batches are archived, so an old order can name a batch that isn't listed any more.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `batch` | `B` number | The batch | no |
| `ship_date` | date | The Thursday the batch leaves or left. Can lie in the future | no |
| `status` | `planned`, `filling`, `closed`, `collected` | `planned`: a later week. `filling`: in-stock orders placed now go into it. `closed`: past Tuesday 18:00, being packed. `collected`: the carrier has taken it | no |
| `status_at` | time | When this status was set | no |

## change_log.jsonl

One line is one change to an order or a product page after it was created. The thing it is about is `object`. For orders that is
the order number. Newer lines have a higher `seq`. Kept for eight weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `seq` | number | Running number | no |
| `changed_at` | time | When | no |
| `object_type` | `order`, `product` | What was changed | no |
| `object` | `LK-` number or product code | Which one | no |
| `field` | text | `batch`, `delivery_method`, `address`, `status`, `preorder_batch`, `stock_type`, `page_text` | no |
| `old_value` | text, null | Value before. Always null for `address` and `page_text` | no |
| `new_value` | text, null | Value after. Always null for `address` and `page_text` | no |
| `changed_by` | staff name, `customer` | Who made the change | yes |
| `reason` | free text, null | Why | yes |

## packing_log.jsonl

One line is one step at the packing table. Belongs to the order in `order`. If `rma` is set, the step is about the repaired item on its
way back and not about the original order. Newer lines have a higher `seq`. Kept for three weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `seq` | number | Running number | no |
| `at` | time | When | no |
| `order` | `LK-` number | The order | no |
| `rma` | `RMA-` number, null | Set for repaired items only | no |
| `batch` | `B` number | The batch being packed | no |
| `event` | see right | `pick_list`: on the printed list of orders still to be packed. `packed`: box closed and on the shelf. `ready_for_pickup`: moved to the pickup shelf. `collected`: handed to the customer | no |
| `by` | staff name | Who did it | yes |
| `note` | free text, null | Remark | yes |

## shipments.jsonl

One line is one shipping label. `tracking` identifies it, and it belongs to the order in `order`. An order can have several lines: a voided label
and its replacement, or the first delivery and the way back from a repair. The one with the later `label_printed_at` is newer.

The label columns are our own. `shipped_date`, `last_scan_at`, `delivered_date` and `carrier_status` are a copy of what the carrier
holds. They are pulled every hour, five minutes past, until a parcel is delivered or voided. If a pull fails, the line keeps its old values
and `synced_at` stays behind.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `tracking` | `TRK-` number | Tracking number of the label | no |
| `order` | `LK-` number | The order | no |
| `rma` | `RMA-` number, null | Set if the parcel carries a repaired item back | no |
| `direction` | `outbound`, `repair_return` | First delivery of the order, or the way back from a repair | no |
| `batch` | `B` number | Batch the parcel goes with | no |
| `label_printed_at` | time | When the label was printed | no |
| `voided_at` | time, null | When the label was cancelled. A voided label never travels | no |
| `void_reason` | free text, null | Why it was cancelled | yes |
| `shipped_date` | date, null | Day the carrier took the parcel | no |
| `last_scan_at` | time, null | Newest scan | no |
| `delivered_date` | date, null | Day of the delivery scan | no |
| `carrier_status` | see `SYSTEMS.md` | Status of the parcel at the carrier | no |
| `synced_at` | time | Last successful pull for this line | no |

## tracking_events.jsonl

One line is one scan by the carrier. Belongs to the parcel in `tracking`. Newer lines have a later `scanned_at` and a higher `seq`.
It is a copy of the carrier's scans, filled by the same hourly pull as `shipments`, and can fall behind in the same way. Kept for three weeks. The carrier
keeps the full history.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `seq` | number | Running number | no |
| `tracking` | `TRK-` number | The parcel | no |
| `scanned_at` | time | When | no |
| `event` | see `SYSTEMS.md` | Kind of scan | no |
| `place` | text | Where | no |
| `received_by` | text, null | Who took the parcel, on a delivery scan, if the carrier wrote it down | yes |

## carrier_cases.jsonl

One line is one question we have put to the carrier about a parcel. `case_id` identifies it, and it belongs to the parcel in `tracking`.
The line is updated in place. Kept for eight weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `case_id` | `CQ-` number | The case. A higher number is newer | no |
| `tracking` | `TRK-` number | The parcel | no |
| `opened_at` | time | When we asked | no |
| `status` | `open`, `closed` | Whether the carrier has settled it | no |
| `finding` | `located`, `lost`, `returning`, null | What the carrier found. Null while open | no |
| `last_reply_at` | time, null | Last word from the carrier | no |
| `handled_by` | staff name | Who talks to the carrier | yes |
| `reply_note` | free text, null | What the carrier said | yes |

## rmas.jsonl

One line is one RMA number. `rma` identifies it, and it belongs to the order in `order`. A higher number was issued later. Numbers come from a counter that
Benchboard also uses for its other cards, so there are gaps.

The table is a copy of the cards in Benchboard, the workshop tracker. It is pulled every 30 minutes until a card is closed. If a pull
fails, the line keeps its old values and `synced_at` stays behind.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `rma` | `RMA-` number | The number | no |
| `order` | `LK-` number | The order the item comes from | no |
| `kind` | `repair`, `return` | What the number was issued for | no |
| `item` | text | Product name | no |
| `stage` | see `SYSTEMS.md` | Where the card stands | no |
| `issued_date` | date | Day the number was issued | no |
| `arrived_date` | date, null | Day the item arrived. Entered when the item has been booked in as the one from the order | no |
| `item_check` | `matched`, `open`, null | Whether what arrived is the item from the order. Null while nothing has arrived | no |
| `started_date` | date, null | Day the repair began | no |
| `finished_date` | date, null | Day the repair was finished | no |
| `return_batch` | `B` number, null | Batch the repaired item goes back with | no |
| `sent_back_date` | date, null | Day the carrier took the repaired item | no |
| `return_tracking` | `TRK-` number, null | Tracking number of the way back, once it is sent | no |
| `closed_date` | date, null | Day the card was closed | no |
| `synced_at` | time | Last successful pull for this line | no |

## bench_log.jsonl

One line is one tap on the tablet at the repair bench. Belongs to the RMA number in `rma`. Newer lines have a higher `seq`. Kept for
five weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `seq` | number | Running number | no |
| `at` | time | When | no |
| `rma` | `RMA-` number | The RMA number | no |
| `event` | see right | `number_issued`, `item_arrived`, `check_opened` (doubt whether the item is the right one), `repair_started`, `repair_finished`, `sent_back`, `closed` | no |
| `by` | staff name | Who tapped | yes |
| `remark` | free text, null | Remark | yes |

## goods_in.jsonl

One line is one parcel from a customer that was handed in at the workshop. `seq` identifies it. It belongs to the RMA number written on it.
Kept for eight weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `seq` | number | Running number | no |
| `received_at` | time | When it was handed in | no |
| `rma_on_parcel` | `RMA-` number | Number on the outside. Parcels without one are refused and not logged | no |
| `contents` | text | What was inside | no |
| `serial_found` | `S-` number | Serial number on the board inside | no |
| `by` | staff name | Who took it in | yes |
| `remark` | free text, null | Remark | yes |

## serials.jsonl

One line is one board that was packed. `serial` identifies it, and it belongs to the order in `order`. Typed in by hand at the packing table.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `serial` | `S-` number | Serial number printed on the board | no |
| `sku` | text | Product code | no |
| `item` | text | Product name | no |
| `order` | `LK-` number | The order it was packed for | no |
| `listed_at` | time | When it was entered | no |
| `listed_by` | staff name | Who entered it | yes |

## payments.jsonl

One line is one movement of money, as reported by the card processor or entered by us. `payment_id` identifies it, and it belongs to the order in
`order`. A higher number is newer. The whole table is internal.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `payment_id` | `PAY-` number | The movement | no |
| `order` | `LK-` number | The order | no |
| `at` | time | When | no |
| `type` | `charge`, `refund`, `chargeback` | Kind of movement | yes |
| `result` | `cleared`, `declined` | Whether the money moved | yes |
| `amount_eur` | number | Amount | yes |
| `handled_by` | staff name, null | Who dealt with it. Null if nobody had to | yes |
| `note` | free text, null | Remark | yes |

## customers.jsonl

One line is one customer. `github` identifies the customer and leads to the orders. Updated in place.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `github` | text | GitHub account | no |
| `customer_since` | date | Day of the first order still on file | no |
| `note` | free text, null | Remark about the customer | yes |
| `note_by` | staff name, null | Who wrote it | yes |
| `note_at` | time, null | When | yes |

## part_reports.jsonl

One line is one report of missing or wrong parts. `report_id` identifies it, and it belongs to the order in `order`. Updated in place. Parts go out as
untracked letters with a Thursday batch. Kept for eight weeks.

| column | format | meaning | staff only |
| --- | --- | --- | --- |
| `report_id` | `PR-` number | The report. A higher number is newer | no |
| `order` | `LK-` number | The order | no |
| `item` | text | The kit | no |
| `parts` | text | What is missing or wrong | no |
| `reported_at` | time | When the customer reported it | no |
| `photo_on_file` | true, false | Whether we have the photo of the packing card | no |
| `status` | `incomplete`, `complete`, `sent` | `incomplete`: the photo is missing. `complete`: waits for its batch. `sent`: gone out | no |
| `parts_batch` | `B` number, null | Batch the parts go with | no |
| `handled_by` | staff name | Who deals with it | yes |

## staff-notes.md

Free text, staff only. One line is one remark, with the time and who wrote it. Newest at the bottom. Remarks are never edited later. Kept for three to
four weeks. A remark belongs to an order only if it names the order, its tracking number or its RMA number.
