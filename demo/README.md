# Parcel Desk

Support tickets for a fictional shipping API. This is a working demo of Pick Two, an OpenClaw workflow using NVIDIA OpenShell. The orders, events and carrier records are synthetic. Please do not post real order details.

## Download or reprint an existing label

Use the original label ID with `GET /v1/labels/{label_id}/pdf`. For a thermal printer use `GET /v1/labels/{label_id}/pdf?format=4x6`. You can reuse the PDF after a paper jam. A download does not buy postage or create a pickup.

The API credential selects the environment. Within one account, any valid test key can read an existing test label, including after key rotation. Even from a production client, use a test key for a test label. A live key can only read live labels.

## Buy or correct a label

`POST /v1/labels` purchases a label. A test credential creates sample records only, with no charge or physical pickup.

The `Idempotency-Key` identifies one purchase request. Reuse an idempotency key only to retry the **same request body within 24 hours**. More than 24 hours after a purchase request, check the purchase record before submitting it again.

For an unshipped parcel with a wrong address, void the unused label and create a corrected one. A changed address makes it a different purchase request, with a new idempotency key. Editing a PDF cannot update the carrier's record.

## Check a pickup

One booking can generate several deliveries of a webhook. The delivery ID identifies the notification. Use `pickup_id` to deduplicate notifications for a booking.

Notifications with **different pickup IDs** belong to different bookings. The callbacks alone do not establish how many couriers are coming. Cancelling the only active pickup will remove the collection.

## Timing and invoices

- Order webhooks for a given pickup by their numeric `sequence`, not by arrival time. The largest `sequence` is newest. Compare only events for the same pickup.
- Pickup changes made by phone can lag in the dashboard. After a change by phone, don't go by the dashboard alone. To cancel a known, uncollected booking, send `DELETE /v1/pickups/{pickup_id}`. Never cancel after a carrier scan.
- New same-day pickup requests close at 14:00 depot local time on weekdays. Requests after 14:00 are offered the next working day.
- Invoices close on the last day of the month and appear in `GET /v1/invoices` by the third working day of the following month.
