---
name: court-status
description: Check how the court watcher is doing - recent GitHub Actions runs and failures, what's in the basket (provisional), confirmed bookings, and what goes on sale next. Use when the user asks if it's working, what it booked, or why something failed.
allowed-tools: Bash(.venv/bin/python court_watcher.py --dashboard-data:*), Bash(cat private/dashboard_slug), Bash(.tools/gh_2.105.0_macOS_arm64/bin/gh run list:*), Bash(.tools/gh_2.105.0_macOS_arm64/bin/gh run view:*), Bash(.venv/bin/python -c:*), Bash(git pull:*), Bash(cat watcher_state.json)
---

# Watcher status

1. Recent runs:
   `.tools/gh_2.105.0_macOS_arm64/bin/gh run list -R kunleojosipe15-beep/court-watcher -w court-watcher.yml -L 8`
   For any failed run: `gh run view <id> -R kunleojosipe15-beep/court-watcher --log-failed | tail -60`, and explain the cause in plain words.
   Look for "Calendar updated", "calendar not saved: add the GIST_TOKEN secret", and "booking sync: N upcoming booking(s)".
2. Bookings and suggestions, from the private calendar state:
   ```
   .venv/bin/python -c "import planner,json; s=planner.Store(); c=s.get_json('calendar-state.json',{}); print(json.dumps({k:c.get(k) for k in ('confirmed','provisional','free','synced_at','projected_at')}, indent=1)); print('next suggestions:', [(p['date'],p['start'],p['venue']) for p in c.get('projected',[])[:4]])"
   ```
   - **confirmed:** paid bookings read from the Better account.
   - **provisional:** in the basket but not paid. Remind the user to pay; baskets expire.
   - **free:** courts free right now but not taken.
3. `git pull -q --rebase && cat watcher_state.json` shows the dates already handled. Removing a date from that file lets the
   watcher try that day again.
4. Summarise in a few lines: whether it's healthy, what's booked or in the basket, and what goes on sale next
   (a date goes on sale 6 days before, at 10pm).

Never print the ntfy topic or the gist URL into files or commits. Showing them to the user in chat is fine if asked.

## Refresh the dashboard page
The user's private dashboard (a claude.ai artifact; its slug is in `private/dashboard_slug`) shows a snapshot.
Update it at the end, every time:
1. `.venv/bin/python court_watcher.py --dashboard-data private/data.json`
2. Get the live version with `get_artifact` (slug from `cat private/dashboard_slug`). Then call `publish_files` with that slug
   and `base_version`, mode patch, files `[{"as": "data.json", "path": "<abs path>/private/data.json"}]`.
   Also include `{"as": "index.html", "path": "<abs path>/dashboard/index.html"}` if `dashboard/index.html` changed.
3. Give the user the dashboard link from the result. It's private to them; tell them not to share it, because it shows their
   bookings and distances. If the artifact tools aren't available in this session, say the dashboard wasn't refreshed.
