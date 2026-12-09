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

# The board's GApplication id; DAYFLOW_APP_ID lets a second, separate board
# run (e.g. for testing). The Telegram bot uses it to find an open board.
APP_ID = os.environ.get("DAYFLOW_APP_ID", "io.github.jkpierce.DayflowBoard")

COLUMNS = [
    ("todo", "To Do"),
    ("doing", "Doing"),
    ("done", "Done"),
]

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
        self.last_text = None  # what we last read or wrote
        self.load()

    def load(self):
        try:
            text = self.path.read_text()
            self.last_text = text
            data = json.loads(text)
            self.cards = data.get("cards", [])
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
        text = json.dumps({"version": 1, "cards": self.cards}, indent=2)
        tmp.write_text(text)
        os.replace(tmp, self.path)
        self.last_text = text

    def changed_on_disk(self):
        """True if someone else (e.g. dayflow-edit) rewrote the file."""
        try:
            return self.path.read_text() != self.last_text
        except OSError:
            return False

    def get(self, card_id):
        return next((c for c in self.cards if c["id"] == card_id), None)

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
