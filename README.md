# London basketball court finder

Tell it what you want, for example *"2 hours on Fridays 6-10pm near Stratford, rating 4+"*.
It searches **every Better venue in London that hires out basketball courts (27 of them), plus Battersea**, and ranks them for you.
It watches for free slots, adds the best one to your Better basket, and keeps a **calendar** of your courts:

| In your calendar | Meaning |
|---|---|
| 🏀 **Booked** | Paid and confirmed (read from your Better account) |
| ⏳ **Provisional** | In your Better basket, not paid yet. Pay to confirm |
| 💡 **Free now** | Free right now but not booked (e.g. over your weekly limit, or a suggest-only request) |
| 💡 **Suggestion** | Not on sale yet (e.g. February). This venue usually runs at this time, and the watcher will try when it goes on sale |

Your requests, home area and calendar live in a **secret gist** (a hidden GitHub page), not in this public repo.

## Requests

Each request has: days or dates, times, hours, area (`near ...`), distance (`within ...`), minimum Court Score (`rating ...`),
favourite venue (`at ...`), and whether to add to your basket or only suggest.

**Add one from your phone:** GitHub app or github.com → this repo → **Actions → Court watcher → Run workflow**.
Pick **add request** and type it in plain English, for example:

- `2 hours on a Friday`
- `2 hours on Fridays 6pm-10pm near Stratford within 8km rating 3.8`
- `1 hour at Score on 14 Feb after 7pm`
- `weekends in February near Leyton, suggestions only`
- `90 minutes on Tuesdays 18:00-21:00 near Brixton within 3 miles`

You get a ntfy alert with the best venues, anything free now, and the upcoming suggestions. The calendar updates too.
**list requests** sends you your requests with their ids, and **remove request** (with the id) deletes one.
You can also edit `requests.json` and `settings.json` (your `home` area) in the secret gist directly.

Defaults: 2 hours, 4–10pm, any day, within 10km of home, added to basket.
The two starting requests are *Weekend evenings* (Sat after 6pm, Sun from 4pm, Score first, max 2 a week) and *February weekends*.

## Court Score (our own rating, 0–5)

- **70% online reviews.** Google ratings via Better's Listen360 pages, Trustpilot, or both. Few reviews count for less:
  ratings are pulled towards 3.7 until there are enough of them, so a 4.5 from 16 reviews doesn't beat a 4.2 from 1,500.
- **30% the best court on offer.** Full court 5, single court 4.5, half court 3.5.

Search results are then ranked by Court Score (45%), distance from your area (35%) and price per hour (20%).
Your favourite venue (`prefer`) always comes first.
`python court_watcher.py --plan weekends` lists the ranking with each venue's sources.
Ratings and locations are in `venues.json`. Venues with no ratings found get a neutral score.

## When it checks

- **Better** opens each day **6 days ahead at 10pm**. Every night at **9:55pm** you get "Court scan starts at 10pm", and by **10:05pm** a summary.
  If a request wants the day going on sale, the watcher logs in early and checks every 4 seconds around 10pm.
- **Battersea** (Places Leisure) opens each slot 8 days ahead at that slot's own time. You get an alert and a link, and you book it yourself.
- **Every 2 hours** for cancellations. After each run the calendar is refreshed: suggestions about once a day, your bookings about every 3 hours.

## Setup

### 1. Phone alerts (ntfy)
Install **ntfy** (free), tap **+** and subscribe to your private topic (the one saved as the `NTFY_TOPIC` secret).

### 2. Secrets
Repo → **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `NTFY_TOPIC` | your private ntfy topic |
| `BETTER_EMAIL` / `BETTER_PASSWORD` | your Better login (for the basket and booking sync) |
| `GIST_ID` | the id of your secret gist (the last part of its address) |
| `GIST_TOKEN` | a GitHub token that can edit gists (see below) |

**GIST_TOKEN:** github.com → your photo → **Settings → Developer settings → Personal access tokens → Tokens (classic) →
Generate new token**. Name it `court-watcher`, choose an expiry, tick only **gist**, generate it, and paste it as the secret.

### 3. Subscribe to the calendar
Use your gist's raw calendar address, which ends in `/raw/court-calendar.ics` (don't post it anywhere public).
- **iPhone:** Settings → Calendar → Accounts → Add Account → Other → **Add Subscribed Calendar** → paste.
- **Google Calendar:** calendar.google.com → **Other calendars + → From URL** → paste.

Calendar apps re-check subscribed calendars on their own schedule: iPhone roughly every hour, Google can take up to a day.

## Good to know

- **You still pay.** Pay soon after the "in your basket" alert, because baskets expire.
- Each date is handled once (tracked in `watcher_state.json`). Delete a date from that file to try that day again.
- GitHub pauses scheduled workflows after **60 days with no repo activity**. Click "Enable workflow" on the Actions tab.
- If auto-basket fails, the run keeps a screenshot under **Artifacts** for 7 days.
- On your Mac: `.venv/bin/python court_watcher.py --check` lists what's free right now.
  Without `GIST_ID` set, private files go to a local `private/` folder.

## Website link (optional)
To show courts in the FULLCOURT website's organiser page (Organiser → Courts), add two repo secrets:
`SITE_URL` (the site's address) and `SITE_SYNC_KEY` (the same long random key as the site's `COURTS_SYNC_KEY`).
Every cloud run then sends booked, in-basket, free and suggested courts with addresses, phones and websites.
