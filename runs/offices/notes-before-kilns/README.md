# Cinder Lane Kilns

Cinder Lane Kilns is a fictional project, and all its bookings are fictional too.

We are a volunteer workshop with shared pottery kilns and an open-source booking tool called `kiln`. All times are London time.

## Booking a shelf

Each booking is for one shelf in one firing. Bisque firings run on Tuesdays, and glaze firings run on Fridays. `kiln list` shows the coming firings and their IDs. Book a shelf with `kiln book FIRING`. Booking closes at 18:00 two days before the firing. If a firing is full, the same command puts you on its waiting list. Places from the waiting list are given out until 12:00 on the day before the firing, and nobody moves up after that.

## Moving or cancelling

You can move a booking with `kiln move BOOKING FIRING`, as long as the new firing is still open for booking and has space. You can cancel with `kiln cancel BOOKING`. Both only work until 18:00 on the day before the firing, and a booking can't be moved or cancelled after that.

## Preparing your pots

Pots must air-dry for at least 7 full days before a bisque firing. No piece may be taller than 28 cm. Glaze firings reach cone 6, so only cone 6 clay may go in. Earthenware melts at that temperature and is not accepted. Keep the bottom 5 mm of each piece free of glaze.

## Bringing your pots

Bring your pots to the loading table between 16:00 and 19:00 on the day before the firing, or between 08:30 and 09:45 on the firing day. Loading starts at 10:00, but pots that arrive after 09:45 are not loaded, and the booking ends. Anyone who knows the booking number can drop off or collect pots for you.

## Kiln pass

You need a kiln pass that is valid on the firing day to load a shelf yourself. Anyone without a valid pass leaves the pots on the loading table, and a volunteer loads them. A pass is personal and can't be used by anybody else.

The online refresher, `kiln refresh`, renews a pass on the same day for another 12 months. You can take it from 30 days before the pass ends until 6 months after it ended. If your pass ended more than 6 months ago, you need a new induction.

Inductions are held every Wednesday at 18:30. Book one with `kiln induct DATE` until 12:00 on the same day. A new pass is active from the day after the induction. You must be at least 16 to do the induction or hold a pass. Younger people can book a shelf, and a volunteer loads it.

## Collecting your pots

The kiln is unloaded at 14:00 on the day after the firing. Collection is open from Wednesday to Saturday, 10:00 to 18:00, and closed on all other days. We keep pots for 14 days after the day they were unloaded, and then we give them away. You can add 7 days once with `kiln keep BOOKING`, if you do it before the 14 days are over.
