---
name: court-request
description: Manage the standing court requests the cloud watcher books from - add one in plain English, list them, remove one, or show a request's venue ranking. Use when the user wants the watcher to keep looking for (and auto-basket) a court on certain days/times/areas.
argument-hint: "add 2 hours on Fridays 6-10pm near Stratford | list | remove r2 | plan weekends"
allowed-tools: Bash(.venv/bin/python court_watcher.py --list:*), Bash(.venv/bin/python court_watcher.py --add:*), Bash(.venv/bin/python court_watcher.py --remove:*), Bash(.venv/bin/python court_watcher.py --plan:*), Bash(.venv/bin/python court_watcher.py --find:*)
---

# Standing requests

Requests live in the user's secret gist (`requests.json`). The cloud watcher (GitHub Actions) reads them on every run.
It adds the best free block to the Better basket (unless the request is suggest-only) and alerts the phone.
The user then pays.

Work out the action from `$ARGUMENTS` (add / list / remove / plan). With no arguments, list.

- **list:** `.venv/bin/python court_watcher.py --list --json`. Show each request in one line: id, days or dates, times, hours,
  area, distance, minimum rating, favourite venue, and whether it adds to the basket or only suggests.
- **add:** first preview with `.venv/bin/python court_watcher.py --find "<text>" --json` and confirm the parse looks
  right (fix the wording if not). Then save it:
  ```
  .venv/bin/python court_watcher.py --add "<text>" --no-scan
  ```
  Always use `--no-scan`. That way the Mac never tries to book: the cloud watcher has the Better login.
  Report the new id, the summary and the top venues. Say that the next scheduled run picks it up (within about 2 hours, and
  every night at 10pm for newly released days). Offer to start a check now with
  `.tools/gh_2.105.0_macOS_arm64/bin/gh workflow run court-watcher.yml -R kunleojosipe15-beep/court-watcher -f action="check now"`,
  and run it only if the user says yes.
  Mention "suggestions only" if they don't want it added to the basket automatically.
- **remove:** confirm the id with the user if it's ambiguous, then `.venv/bin/python court_watcher.py --remove <id>`.
- **plan:** `.venv/bin/python court_watcher.py --plan <id>` shows the ranked venues with Court Score, distance and rating sources.

Request wording the parser understands: hours ("2 hours", "90 minutes"); days ("Fridays", "weekends", "weekdays");
times ("6-10pm", "after 7pm", "18:00-21:00"); area ("near Stratford"); distance ("within 8km", "within 3 miles");
rating ("rating 4", "4 stars"); venue ("at Score"); dates ("in February", "14 Feb", "2027-02-14"); "suggestions only".
To change the home area, edit `settings.json` in the gist. Request details are private, so never write them into repo files.
