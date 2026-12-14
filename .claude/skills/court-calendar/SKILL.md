---
name: court-calendar
description: Refresh and show the basketball calendar (confirmed bookings, provisional basket holds, free-now and future suggestions such as February), and explain how to subscribe on iPhone or Google Calendar.
allowed-tools: Bash(.venv/bin/python court_watcher.py --dashboard-data:*), Bash(cat private/dashboard_slug), Bash(.venv/bin/python court_watcher.py --calendar:*), Bash(.venv/bin/python -c:*), Bash(cat private/gist_id)
---

# Court calendar

1. Refresh the suggestions and publish:
   `.venv/bin/python court_watcher.py --calendar`
   This writes `court-calendar.ics` to the user's secret gist through the Mac's `gh` login.
2. Show what's coming, grouped by status:
   ```
   .venv/bin/python -c "import planner,court_watcher as cw,datetime as dt; c=cw.Ctx.get().cal; [print(e['date'],e['start'],'-',e['end'],e['status'],e['title']) for e in sorted(planner.calendar_events(c, dt.date.today()), key=lambda e:(e['date'],e['start']))]"
   ```
   - **CONFIRMED:** booked and paid.
   - **TENTATIVE** with ⏳: in the basket, so pay to confirm.
   - **TENTATIVE** with 💡: a suggestion (free now, or not on sale yet).

   If `$ARGUMENTS` names a month (e.g. "February"), show only that month.
3. If the user asks how to subscribe, build the URL from `cat private/gist_id`:
   `https://gist.githubusercontent.com/kunleojosipe15-beep/<id>/raw/court-calendar.ics`
   - **iPhone:** Settings → Calendar → Accounts → Add Account → Other → Add Subscribed Calendar.
   - **Google Calendar:** Other calendars + → From URL.

   Calendar apps refresh on their own schedule: iPhone roughly hourly, Google up to a day.
   Give this URL only in chat. It must never go into the repo.
4. If the cloud runs log "calendar not saved: add the GIST_TOKEN secret", the user still needs to create a classic GitHub token
   with only the **gist** scope and add it as the repo secret `GIST_TOKEN`. Claude can't create tokens.

## Refresh the dashboard page
The user's private dashboard (a claude.ai artifact; its slug is in `private/dashboard_slug`) shows a snapshot.
Update it at the end, every time:
1. `.venv/bin/python court_watcher.py --dashboard-data private/data.json`
2. Get the live version with `get_artifact` (slug from `cat private/dashboard_slug`). Then call `publish_files` with that slug
   and `base_version`, mode patch, files `[{"as": "data.json", "path": "<abs path>/private/data.json"}]`.
   Also include `{"as": "index.html", "path": "<abs path>/dashboard/index.html"}` if `dashboard/index.html` changed.
3. Give the user the dashboard link from the result. It's private to them; tell them not to share it, because it shows their
   bookings and distances. If the artifact tools aren't available in this session, say the dashboard wasn't refreshed.
