"""Edit the Dayflow Board as a plain text file (the `dayflow-edit` command).

Writes the board out as text, opens it in your editor, and when you save
and close applies the changes back to the board and to Taskwarrior:

    ## To Do
    25m | Check email
    ## Doing
    1h30m | Write the methods section
    ## Done
    10m | Sell off stocks

- Edit a line to change a note's estimate or title.
- Move a line under another heading to move the note.
- Add a line to add a note; delete a line to delete it.

A running board window picks the changes up by itself.

Run: python3 -m lib.boardtext   (or ./edit-board.sh)
"""

import os
import shlex
import subprocess
import sys
import tempfile
import time

from lib import tasks, tracker
from lib.boardstate import (COLUMNS, DEFAULT_ESTIMATE, STATE_PATH, Board,
                            new_card, random_pose)
from lib.tasklist import parse_line
from lib.timer import human_duration, to_iso_duration


HEADER = """\
# Dayflow Board. Edit, then save and close to apply.
#   estimate | title       e.g.  30min | Write documentation
#   Move a line under another heading to move the note.
#   Delete a line to delete the note (and its unfinished Taskwarrior task).
#   A line without "|" gets 30 minutes. Lines starting with # are ignored.
"""

FOLDER_PREFIX = "Folder: "


def sections(board):
    """[(key, heading)]: each column, then the folders in it."""
    out = []
    for key, title in COLUMNS:
        out.append((key, title))
        out += [(f["id"], FOLDER_PREFIX + f["name"]) for f in board.folders_in(key)]
    return out


def headings(board):
    """Heading (lower case) -> column or folder id. A folder also answers
    to its bare name unless a column has that name."""
    by = {}
    for f in board.folders:
        by.setdefault(f["name"].lower(), f["id"])
        by[(FOLDER_PREFIX + f["name"]).lower()] = f["id"]
    by.update({title.lower(): key for key, title in COLUMNS})
    by.update({"todo": "todo", "to-do": "todo", "in progress": "doing"})
    return by


def board_to_text(board):
    out = [HEADER]
    for key, title in sections(board):
        out.append(f"## {title}")
        for c in board.column(key):
            out.append(f"{human_duration(c['estimate'])} | {c['title']}")
        out.append("")
    return "\n".join(out)


def parse_text(text, board):
    """Return (entries, errors). entries: [(column, seconds, title)]."""
    by_heading = headings(board)
    entries, errors = [], []
    col = "todo"
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("##"):
            name = line.lstrip("#").strip().lower()
            if name not in by_heading:
                errors.append((n, line, "unknown heading; use To Do, Doing, Done "
                                        "or a folder's name"))
            else:
                col = by_heading[name]
            continue
        if line.startswith("#"):
            continue
        try:
            if "|" in line:
                seconds, title = parse_line(line)
            else:
                seconds, title = DEFAULT_ESTIMATE, line
        except ValueError as e:
            errors.append((n, line, str(e)))
            continue
        entries.append((col, seconds, title))
    return entries, errors


def apply_entries(board, entries, now=None):
    """Make `board` match `entries`, keeping timers and task links of notes
    that are still there. Returns a short summary of what changed."""
    now = now or time.time()
    unused = list(board.cards)
    result = []
    added = moved = edited = 0

    for col, seconds, title in entries:
        # Same title: prefer one already in this column, else any column.
        match = next((c for c in unused if c["title"] == title and c["column"] == col), None)
        match = match or next((c for c in unused if c["title"] == title), None)
        if match is None:
            card = new_card(title, seconds, column=col)
            card["uuid"] = tasks.add_task(title, to_iso_duration(seconds))
            if board.home(col) == "done":
                card["done_at"] = now
                tasks.mark_done(card["uuid"])
            result.append(card)
            added += 1
            continue

        unused.remove(match)
        card = match
        if card["estimate"] != seconds:
            card["estimate"] = seconds
            if Board.elapsed(card, now) < Board.target(card):
                card["alerted"] = False
            if card.get("uuid"):
                tasks.modify_task(card["uuid"], estimate_iso=to_iso_duration(seconds))
            edited += 1

        old = card["column"]
        if col != old:
            was_done, now_done = board.home(old) == "done", board.home(col) == "done"
            if card.get("running_since") and col != "doing":
                card["spent"] = Board.elapsed(card, now)
                card["running_since"] = None
                tracker.stop_tracking()
            if now_done and not was_done:
                card["done_at"] = now
                if card.get("uuid"):
                    tasks.mark_done(card["uuid"])
            elif was_done and not now_done:
                card["done_at"] = None
                if card.get("uuid"):
                    tasks.mark_pending(card["uuid"])
            card["column"] = col
            card.update(random_pose())
            moved += 1
        result.append(card)

    removed = 0
    for card in unused:  # lines that were deleted
        if card.get("running_since"):
            tracker.stop_tracking()
        if board.home(card["column"]) != "done" and card.get("uuid"):
            tasks.delete_task(card["uuid"])
        removed += 1

    board.cards = result
    parts = [f"{n} {what}" for n, what in
             ((added, "added"), (edited, "re-estimated"), (moved, "moved"),
              (removed, "removed")) if n]
    return ", ".join(parts) or "no changes"


def run_editor(path):
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
    subprocess.run([*shlex.split(editor), path])


ERROR_PREFIX = "# ERROR "


def main():
    board = Board(STATE_PATH)
    original_text = board_to_text(board)
    text = original_text

    fd, path = tempfile.mkstemp(prefix="dayflow-board-", suffix=".txt")
    os.close(fd)
    try:
        while True:
            with open(path, "w") as f:
                f.write(text)
            run_editor(path)
            with open(path) as f:
                text = "\n".join(l for l in f.read().splitlines()
                                 if not l.startswith(ERROR_PREFIX))
            entries, errors = parse_text(text, board)
            if not errors:
                break
            for n, line, reason in errors:
                print(f"line {n}: {line!r}: {reason}", file=sys.stderr)
            if input("Fix it in the editor? [Y/n] ").strip().lower() in ("n", "no"):
                print("Nothing changed.")
                return 1
            notes = [f"{ERROR_PREFIX}{line!r}: {reason}" for _, line, reason in errors]
            text = "\n".join(notes) + "\n" + text

        if text.strip() == original_text.strip():
            print("No changes.")
            return 0

        # Re-read in case the board window saved while you were editing.
        board = Board(STATE_PATH)
        summary = apply_entries(board, entries)
        board.save()
        print(f"Board updated: {summary}.")
        return 0
    finally:
        os.unlink(path)


if __name__ == "__main__":
    sys.exit(main())
