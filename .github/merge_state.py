"""Merge two versions of watcher_state.json during a rebase conflict, so a
second watcher run never loses (or fails on) the first run's state."""
import json, subprocess

def stage(n):
    try:
        return json.loads(subprocess.run(["git", "show", f":{n}:watcher_state.json"],
                                         capture_output=True, text=True, check=True).stdout)
    except Exception:
        return {}

a, b = stage(2), stage(3)          # 2 = already on main, 3 = this run's commit
out = {"basketed": sorted(set(a.get("basketed", [])) | set(b.get("basketed", []))),
       "venues": {**a.get("venues", {}), **b.get("venues", {})},
       "nightly": {k: max(a.get("nightly", {}).get(k, ""), b.get("nightly", {}).get(k, ""))
                   for k in set(a.get("nightly", {})) | set(b.get("nightly", {}))}}
for k in set(a) | set(b):
    out.setdefault(k, b.get(k, a.get(k)))
open("watcher_state.json", "w").write(json.dumps(out, indent=2) + "\n")
print("merged watcher_state.json")
