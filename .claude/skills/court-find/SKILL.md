---
name: court-find
description: Search London basketball courts right now for a plain-English request (day, hours, times, area, rating) and show the best options ranked by Court Score, distance and price, with booking links. Results come in priority order: book now, then provisional, with address, phone and website. Use when the user asks to find, search or check for a court. Saves and books nothing.
argument-hint: "2 hours Friday 6-10pm near Stratford within 8km rating 4"
allowed-tools: Bash(.venv/bin/python court_watcher.py --find:*), Bash(.venv/bin/python court_watcher.py --plan:*)
---

# Find a court now

The request is in `$ARGUMENTS`. If it's empty, ask what day, how long and roughly where. The defaults are 2 hours, 4–10pm and within 10km of home.

1. Run:
   ```
   .venv/bin/python court_watcher.py --find "$ARGUMENTS" --json
   ```
   `request` shows how the text was understood. Check it matches what the user meant (day, times, hours, area).
   If not, rephrase and run again. Times: "6-10pm" or "18:00-22:00". Area: "near <area>". Distance: "within Nkm".
   Rating: "rating 4". Venue: "at Score".
   Time frame: "in February", "14 Feb", "15-20 Dec", "from 15 Dec to 10 Jan", "between 1 and 14 Feb", "this weekend",
   "next week", "next 3 weeks", "next month", "tomorrow". Check `parsed.from`/`parsed.to` or `parsed.dates`.
2. Reply in this priority order. Give every option its address, phone (if any), website and booking link:
   - **Already booked** (`already_booked`): just mention them.
   - **1. Book now** (`book_now`): up to 5, best first. Day and date, time, venue, court type, price, Court Score, distance,
     then `address`, `phone`, `book_url` (link) and `website`.
   - **2. Provisional** (`provisional`): first the ones already held in the basket (status says "in your basket": pay at
     the basket link to confirm), then dates not on sale yet with their `on_sale` time and `venue_page` link
     (Better opens 6 days ahead at 10pm, Battersea 8 days ahead). The watcher can hold these when they open if the request is saved.
   - If there's nothing, suggest widening the request (a later or earlier time, a bigger distance, a lower rating, or 40-minute slots).
   Missing contact details are `""`. Say "no phone listed" rather than guessing one.
3. Offer to save it as a standing request with `/court-request add ...`, so the cloud watcher books it as soon as it's free.
   Don't add anything to the basket from here. The user books through the links, or the cloud watcher does it.

Court Score (0–5) is 70% online reviews (shrunk towards 3.7 when there are few) and 30% court type (full 5, single 4.5, half 3.5).
`.venv/bin/python court_watcher.py --plan <request id>` shows the full venue ranking with rating sources.
Battersea is skipped here because it's slow to load. Add `FIND_PLACES=1` in front of the command to include it.
