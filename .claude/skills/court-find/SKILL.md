---
name: court-find
description: Search London basketball courts right now for a plain-English request (day, hours, times, area, rating) and show the best options ranked by Court Score, distance and price, with booking links. Use when the user asks to find, search or check for a court. Saves and books nothing.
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
   Rating: "rating 4". Venue: "at Score". Month: "in February".
2. Reply with:
   - **Free now:** up to 5 options from `free_now`, best first. Give day and date, time, venue, court type, price, Court Score,
     distance, and the `book_url` as a link.
   - **Not on sale yet:** from `not_on_sale_yet`. Give date, time, venue and the `on_sale` time (Better opens 6 days ahead at 10pm).
   - If there's nothing, suggest widening the request (a later or earlier time, a bigger distance, a lower rating, or 40-minute slots).
3. Offer to save it as a standing request with `/court-request add ...`, so the cloud watcher books it as soon as it's free.
   Don't add anything to the basket from here. The user books through the links, or the cloud watcher does it.

Court Score (0–5) is 70% online reviews (shrunk towards 3.7 when there are few) and 30% court type (full 5, single 4.5, half 3.5).
`.venv/bin/python court_watcher.py --plan <request id>` shows the full venue ranking with rating sources.
Battersea is skipped here because it's slow to load. Add `FIND_PLACES=1` in front of the command to include it.
