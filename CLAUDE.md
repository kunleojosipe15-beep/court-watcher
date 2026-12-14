# Court finder: notes for Claude Code

This finds and books basketball courts in London. GitHub Actions runs it (public repo
`kunleojosipe15-beep/court-watcher`). Claude Code on the Mac is the conversational front end.
Use the `/court-*` skills in `.claude/skills/`.

## Files
- `court_watcher.py`: scanning, the auto-basket (Playwright), the nightly 10pm race, the calendar publish and the CLI.
- `planner.py`: requests (plain-English parser), venue catalogue, Court Score, ranking, `.ics` builder,
  secret-gist `Store`, and parsing of Better bookings.
- `venues.json`: London venues (Better + Battersea) with location, court types and review ratings.
- `watcher_state.json`: dates already handled. It's public, and CI commits to it often, so always `git pull --rebase` first.
- `.github/workflows/court-watcher.yml`: schedule + "Run workflow" form (add/list/remove requests, calendar, bookings).
- `dashboard/index.html`: the private dashboard page (a claude.ai artifact). It reads `data.json`, which comes from
  `--dashboard-data` and is published beside it, never committed. `private/dashboard_slug` holds the artifact's slug.
- `private/`: gitignored. `private/gist_id` points the Mac at the secret gist, which holds `requests.json`,
  `settings.json` (home area), `calendar-state.json` and `court-calendar.ics`.

## Commands (always use the venv)
```
.venv/bin/python court_watcher.py --find "2 hours Friday 6-10pm near Stratford" --json   # search now, saves nothing
.venv/bin/python court_watcher.py --list --json        # requests (from the gist)
.venv/bin/python court_watcher.py --add "..." --no-scan  # save a request; the cloud does the booking
.venv/bin/python court_watcher.py --remove r1
.venv/bin/python court_watcher.py --plan weekends       # ranked venues for a request
.venv/bin/python court_watcher.py --calendar            # refresh suggestions + publish calendar
.venv/bin/python court_watcher.py --check               # what the watcher would match now (no booking)
.venv/bin/python court_watcher.py --push-site           # send courts to the website (needs SITE_URL + SITE_SYNC_KEY env)
```
GitHub CLI: `.tools/gh_2.105.0_macOS_arm64/bin/gh` (logged in, scopes: repo, workflow, gist).
Trigger a cloud run with `gh workflow run court-watcher.yml -R kunleojosipe15-beep/court-watcher -f action="check now"`.

## Website link (FULLCOURT LONDON)
- The website (a Netlify site, kept outside this repo in `fullcourt-london/`) shows the courts in Organiser → Courts.
  After each cloud run, `push_site()` POSTs courts (with address, phone and website), venue ranking and requests to
  `SITE_URL/api/courts-sync` with header `x-sync-key: SITE_SYNC_KEY`. These are GitHub secrets, and the site needs the same key
  as `COURTS_SYNC_KEY`. It never logs the payload.
- `--find` results come in priority order: `book_now` (on sale now), then `provisional` (held in the basket first,
  then dates not on sale yet). Each one carries `address`, `phone`, `website` and `venue_page`. Contacts live in
  `venues.json` (`contact_source`). Leave a phone empty rather than guessing.

## Rules
- **Privacy:** the repo and its Actions logs are public. Never put the gist id or URL, the ntfy topic, the user's
  home area, or request details into tracked files, commit messages or anything that's logged in CI.
  `describe(b)` leaves out distance for this reason, and `describe(b, km=True)` is only for phone alerts.
- **Money and logins:** never type the Better password and never pay. Paying is always the user's job.
  Only the cloud watcher adds to the basket, using the secrets. Don't run `--once`, `--loop` or `--add` without
  `--no-scan` locally: those can try to book from the Mac.
- Ratings in `venues.json` need a source (`rating_source`). Don't make them up. Unknown ratings stay `null`.
- After code changes: `.venv/bin/python -m pyflakes court_watcher.py planner.py`, then `--check` and `--find "weekend"`.
  Commit or push only when the user asks.
- Better opens each day 6 days ahead at 22:00, and Battersea (Places) 8 days ahead at each slot's time.
  Dates further out can only be *suggested* (from the weekly timetable), not booked.
