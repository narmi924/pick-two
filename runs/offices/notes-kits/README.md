# Lumen Kits

Lumen Kits is a two-person workshop that designs and sells open-source electronics kits: small synthesizer modules and macro keyboards. The business and all its orders are fictional. We answer questions in the issues of this repository within 2 working days. Quote your order number, such as LK-1234, but never post an address. Working days are Monday to Friday, and all times are workshop local time.

## Batches and shipping

- In-stock orders ship in one weekly batch, every Thursday. Batches are numbered, such as B12.
- Orders placed by Tuesday 18:00 go into that week's batch. Later orders go into the next week's batch.
- Tracking numbers appear on your order page by Thursday 20:00.
- Delivery usually takes 2 to 4 working days within the country and 6 to 12 working days abroad.

## Changing or cancelling an order

- For in-stock orders, you can cancel on your order page until Tuesday 18:00 in the week your batch ships.
- You can change the address there until Wednesday 12:00 of that week.
- Switching between shipping and pickup counts as an address change.

## Pre-orders

- A pre-order ships in the batch named on its product page, also on a Thursday.
- Cancellations and address changes close earlier: at 18:00 on the Thursday one week before the batch ships.
- If an order mixes in-stock and pre-order items, everything ships together in the pre-order batch and the pre-order deadlines apply. Place two orders to get in-stock items sooner.

## Returns

- You can return unsoldered kits. Ask for an RMA number in an issue within 30 days of delivery or pickup.
- The parcel must reach us within 14 days of the day we issue the number.
- Parcels without the RMA number on the outside are refused.
- Soldered kits can't be returned, only repaired.

## Repairs and warranty

- Repairs also need an RMA number, and the same 14-day limit applies. Include the output of `lumen test BOARD` in your request if the board still responds.
- A repair takes up to 10 working days, counted from the day after the item arrives.
- Repairs finished by Tuesday 18:00 go back with that week's Thursday batch, later ones with the next week's.
- The warranty lasts 24 months from the day of delivery or pickup, not from the order date. Ask for the RMA number before it ends.
- It covers faulty parts and boards, but not soldering damage. Flashing your own firmware doesn't void it.

## Missing or wrong parts

- Check the kit against its packing card and report problems in an issue within 14 days of delivery or pickup, with a photo of the card.
- If your report is complete by Tuesday 18:00, the parts ship with that week's Thursday batch.
- You don't need an RMA number, and you can keep wrong parts.

## Assembly and firmware

Solder the parts in the order printed on the build sheet, then use our open-source command line tool, `lumen`:

- `lumen list` shows connected boards and their names.
- `lumen backup BOARD` saves your settings to a file.
- `lumen flash BOARD` installs the latest stable firmware and erases your settings, so back up first.
- `lumen restore BOARD` loads the saved settings.
- `lumen test BOARD` checks every key, knob and output.

If a board isn't listed, hold its BOOT button while plugging in the cable.

## Picking up in person

- We're open for pickup on Fridays from 14:00 to 18:00, and on the first Saturday of each month from 10:00 to 13:00.
- Pickup orders follow the same batch cutoffs and are ready on the Friday after their batch's Thursday, from 14:00.
- We hold them for 21 days from that Friday, then cancel the order.
- Bring your order number.
