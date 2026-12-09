"""History of completed notes.

Nothing extra is stored: every note on the board is a Taskwarrior task
tagged +dayflow that is marked completed when the note reaches Done, and its
time is tracked in Timewarrior under its title and the `dayflow` tag. Both
keep that record after the Done column is cleared, so the history is built
from them, and it includes everything finished before this view existed.
"""

import json
import subprocess
from collections import defaultdict
from datetime import datetime, timezone

from lib.boardstate import TIMEW_TAG
from lib.tasks import DAYFLOW_TAG, _task
from lib.timer import parse_estimate


def _when(stamp):
    """Taskwarrior/Timewarrior UTC stamp '20261209T151554Z' -> aware datetime."""
    return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def _completed_tasks():
    result = _task(f"+{DAYFLOW_TAG}", "status:completed", "export")
    return json.loads(result.stdout or "[]")


def _intervals():
    try:
        out = subprocess.run(["timew", "export", TIMEW_TAG], capture_output=True,
                             text=True, timeout=15, stdin=subprocess.DEVNULL)
        return json.loads(out.stdout or "[]")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []  # no Timewarrior: history still lists the notes, without time


def load():
    """Completed notes, newest first, as dicts:
    title, done (local datetime), estimate (s), tracked (s)."""
    by_title = defaultdict(list)
    for iv in _intervals():
        if "end" not in iv:
            continue  # still running
        start, end = _when(iv["start"]), _when(iv["end"])
        for tag in iv.get("tags", []):
            if tag != TIMEW_TAG:
                by_title[tag].append((start, (end - start).total_seconds()))

    notes = []
    for t in _completed_tasks():
        if "end" not in t:
            continue
        created, done = _when(t["entry"]), _when(t["end"])
        try:
            estimate = parse_estimate(t.get("estimate", "")) if t.get("estimate") else 0
        except ValueError:
            estimate = 0
        # Time tracked under this title while this task existed, so an older
        # note with the same title doesn't count twice.
        tracked = sum(sec for start, sec in by_title.get(t["description"], [])
                      if created <= start <= done)
        notes.append({
            "title": t["description"],
            "done": done.astimezone(),
            "estimate": estimate,
            "tracked": tracked,
        })
    notes.sort(key=lambda n: n["done"], reverse=True)
    return notes


def by_day(notes):
    """[(date, [notes])], newest day first."""
    days = defaultdict(list)
    for n in notes:
        days[n["done"].date()].append(n)
    return sorted(days.items(), reverse=True)
