"""Dayflow Board data: the notes, saved as JSON. No GUI code here, so the
board window and the `dayflow-edit` command can both use it."""

import json
import os
import random
import sys
import time
import uuid as uuidlib
from pathlib import Path


DEFAULT_ESTIMATE = 30 * 60
MAX_TILT = 12  # in quarter degrees: notes tilt up to +/-3 degrees
MAX_SHIFT = 6  # pixels a note may sit off its grid spot
TIMEW_TAG = "dayflow"
DEFAULT_WIP_LIMIT = 2  # most notes allowed in Doing at once (0 = no limit)

# The board's GApplication id; DAYFLOW_APP_ID lets a second, separate board
# run (e.g. for testing).
APP_ID = os.environ.get("DAYFLOW_APP_ID", "io.github.jkpierce.DayflowBoard")

COLUMNS = [
    ("todo", "To Do"),
    ("doing", "Doing"),
    ("done", "Done"),
]

# Folders hold notes out of sight at the bottom of a column. A note in a
# folder has the folder's id as its "column"; the folder says which column
# it sits in. "later" is the first folder, under To Do.
DEFAULT_FOLDER = {"id": "later", "name": "Later", "column": "todo"}

STATE_PATH = Path(
    os.environ.get(
        "DAYFLOW_BOARD",
        Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "dayflow"
        / "board.json",
    )
)


class Board:
    """Cards live in one ordered list; a column's order is their order here."""

    def __init__(self, path):
        self.path = path
        self.cards = []
        self.saved_at = None  # when a board/timer last saved (a heartbeat)
        self.wip_limit = DEFAULT_WIP_LIMIT
        self.sound = True  # the header's sound on/off button
        self.folders = [dict(DEFAULT_FOLDER)]
        self.last_text = None  # what we last read or wrote
        self.load()

    def load(self):
        try:
            text = self.path.read_text()
            self.last_text = text
            data = json.loads(text)
            self.cards = data.get("cards", [])
            self.saved_at = data.get("saved_at")
            self.wip_limit = int(data.get("wip_limit", DEFAULT_WIP_LIMIT))
            self.sound = bool(data.get("sound", True))
            # Boards from before there were several folders had one, "Later".
            self.folders = data["folders"] if "folders" in data else [
                dict(DEFAULT_FOLDER, name=data.get("folder_name") or "Later")]
        except FileNotFoundError:
            self.cards = []
        except (OSError, ValueError) as e:
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")
            print(f"dayflow: could not read {self.path} ({e}); "
                  f"moving it to {backup}", file=sys.stderr)
            try:
                self.path.rename(backup)
            except OSError:
                pass
            self.cards = []

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        self.saved_at = time.time()
        text = json.dumps({"version": 1, "saved_at": self.saved_at,
                           "wip_limit": self.wip_limit,
                           "sound": self.sound,
                           "folders": self.folders,
                           "cards": self.cards}, indent=2)
        tmp.write_text(text)
        os.replace(tmp, self.path)
        self.last_text = text

    def changed_on_disk(self):
        """True if someone else (e.g. dayflow-edit) rewrote the file."""
        try:
            return self.path.read_text() != self.last_text
        except OSError:
            return False

    def doing_full(self):
        """True when Doing already holds its WIP limit of notes."""
        return bool(self.wip_limit) and len(self.column("doing")) >= self.wip_limit

    def get(self, card_id):
        return next((c for c in self.cards if c["id"] == card_id), None)

    def folder(self, fid):
        return next((f for f in self.folders if f["id"] == fid), None)

    def folders_in(self, col):
        return [f for f in self.folders if f["column"] == col]

    def home(self, col):
        """The board column a note is in: its folder's column if in a folder."""
        f = self.folder(col)
        return f["column"] if f else col

    def add_folder(self, name, col):
        f = {"id": "f" + uuidlib.uuid4().hex[:12], "name": name, "column": col}
        self.folders.append(f)
        return f

    def column(self, col):
        return [c for c in self.cards if c["column"] == col]

    def running(self):
        return next((c for c in self.cards if c.get("running_since")), None)

    @staticmethod
    def elapsed(card, now=None):
        spent = card.get("spent", 0.0)
        if card.get("running_since"):
            spent += (now or time.time()) - card["running_since"]
        return max(0.0, spent)

    @staticmethod
    def target(card):
        return card["estimate"] + card.get("extended", 0)

    def place(self, card, col, index):
        """Move card to column `col` at position `index` within that column."""
        self.cards.remove(card)
        card["column"] = col
        others = self.column(col)
        if index is None or index >= len(others):
            if others:
                pos = self.cards.index(others[-1]) + 1
            else:
                pos = len(self.cards)
        else:
            pos = self.cards.index(others[max(0, index)])
        self.cards.insert(pos, card)


# While a note runs, the board saves every 15 s and the terminal timer every
# 30 s. A running note with an older save than this was left behind by a
# board that stopped without pausing it (crash, power cut, killed process).
STALE_AFTER = 120


def pause_stale(board, now=None):
    """Pause notes left running by a board/timer that stopped without pausing
    them, as of the last save. Returns [(card, stopped_at)]; the caller ends
    the Timewarrior interval at stopped_at."""
    now = now or time.time()
    last = board.saved_at
    if last is None or now - last < STALE_AFTER:
        return []
    paused = []
    for card in board.cards:
        since = card.get("running_since")
        if since:
            stopped_at = max(since, last)
            card["spent"] = card.get("spent", 0.0) + (stopped_at - since)
            card["running_since"] = None
            paused.append((card, stopped_at))
    return paused


def new_card(title, estimate, column="todo", task_uuid=None):
    return {
        "id": uuidlib.uuid4().hex,
        "title": title,
        "estimate": int(estimate),
        "extended": 0,
        "column": column,
        "uuid": task_uuid,
        "spent": 0.0,
        "running_since": None,
        "alerted": False,
        "created": time.time(),
        "done_at": None,
        **random_pose(),
    }


def random_pose():
    """A fresh slightly-off angle and offset, so notes look hand-placed."""
    return {
        "tilt": random.randint(-MAX_TILT, MAX_TILT),
        "dx": random.randint(0, MAX_SHIFT),
        "dy": random.randint(0, MAX_SHIFT),
    }
