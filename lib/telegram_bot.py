"""Add Kanban notes by messaging a Telegram bot from your phone.

    python3 -m lib.telegram_bot setup   # once: bot token + pair your phone
    python3 -m lib.telegram_bot run     # the service (systemd runs this)

Message the bot one note per line, like the board's add box:

    45min | Email Tanguy about the draft
    45min Email Tanguy about the draft      (the | is optional)
    buy printer paper                       (no time: 30 minutes)

Commands: /list shows To Do and Doing, /help shows this.

Only the chat paired during setup is listened to; anything else is ignored.
If the board window is open the notes go straight into it (over D-Bus, so
the two never write the board file at once); otherwise they're written to
the board file and Taskwarrior directly.

The bot token and your chat id live in ~/.config/dayflow/telegram.json
(readable only by you), never in this repository.
"""

import getpass
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from lib import tasks
from lib.boardstate import APP_ID, DEFAULT_ESTIMATE, STATE_PATH, Board, new_card
from lib.tasklist import parse_line
from lib.timer import human_duration, parse_estimate, to_iso_duration

CONFIG_PATH = Path(os.environ.get(
    "DAYFLOW_TELEGRAM_CONFIG",
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "dayflow" / "telegram.json"))
# Overridable so tests can point at a fake server.
API_BASE = os.environ.get("DAYFLOW_TELEGRAM_API", "https://api.telegram.org")
POLL_TIMEOUT = 50  # seconds Telegram holds a getUpdates call open

# A time written before the title without a "|": "45min", "1h", "1h30", "90m".
LEADING_TIME = re.compile(
    r"^\d+(\.\d+)?(h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs)"
    r"(\d+(m|min|mins)?)?$", re.IGNORECASE)

HELP = (
    "Send one note per line:\n"
    "  45min | Email Tanguy\n"
    "  45min Email Tanguy\n"
    "  buy printer paper   (30 min)\n\n"
    "/list shows To Do and Doing."
)


def log(msg):
    print(f"kanban-telegram: {msg}", file=sys.stderr, flush=True)


# ----- parsing --------------------------------------------------------------

def parse_note(line):
    """'45min | title', '45min title' or 'title' -> (seconds, title).
    Raises ValueError for a bad time."""
    line = line.strip()
    if "|" in line:
        return parse_line(line)
    first, _, rest = line.partition(" ")
    if rest.strip() and LEADING_TIME.match(first):
        seconds = parse_estimate(first)
        if seconds > 0:
            return seconds, rest.strip()
    return DEFAULT_ESTIMATE, line


def parse_message(text):
    """Return (notes, errors) for a message of one note per line."""
    notes, errors = [], []
    for line in text.splitlines():
        line = line.strip().lstrip("-•* ").strip()
        if not line:
            continue
        try:
            notes.append(parse_note(line))
        except ValueError as e:
            errors.append(f"{line}: {e}")
    return notes, errors


# ----- adding notes ---------------------------------------------------------

def _session_bus():
    try:
        from gi.repository import Gio
        return Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except Exception:
        return None


def add_to_open_board(notes):
    """Hand the notes to a running board window. False if none is open."""
    bus = _session_bus()
    if bus is None:
        return False
    from gi.repository import Gio, GLib
    try:
        owned = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", (APP_ID,)), None,
            Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
        if not owned:
            return False
        bus.call_sync(
            APP_ID, "/" + APP_ID.replace(".", "/"), "org.gtk.Actions", "Activate",
            GLib.Variant("(sava{sv})", ("add-notes",
                                       [GLib.Variant("s", json.dumps(notes))], {})),
            None, Gio.DBusCallFlags.NONE, 5000, None)
        return True
    except Exception as e:
        log(f"couldn't reach the open board, writing the file instead: {e}")
        return False


def add_to_board_file(notes, path=STATE_PATH):
    board = Board(path)
    for seconds, title in notes:
        card = new_card(title, seconds)
        try:
            card["uuid"] = tasks.add_task(title, to_iso_duration(seconds))
        except Exception as e:
            log(f"Taskwarrior didn't add {title!r}: {e}")
        board.cards.append(card)
        board.place(card, "todo", None)
    board.save()


def add_notes(notes):
    if not add_to_open_board(notes):
        add_to_board_file(notes)


def board_summary(path=STATE_PATH):
    board = Board(path)
    lines = []
    for key, name in (("doing", "Doing"), ("todo", "To Do")):
        cards = board.column(key)
        if not cards:
            continue
        lines.append(f"{name}:")
        for c in cards:
            mark = "▶ " if c.get("running_since") else ""
            lines.append(f"  {mark}{human_duration(Board.target(c))} | {c['title']}")
    return "\n".join(lines) or "The board has nothing in To Do or Doing."


# ----- Telegram -------------------------------------------------------------

class Telegram:
    def __init__(self, token, base=API_BASE):
        self.url = f"{base}/bot{token}/"

    def call(self, method, http_timeout=15, **params):
        data = urllib.parse.urlencode(
            {k: json.dumps(v) if isinstance(v, (dict, list)) else v
             for k, v in params.items()}).encode()
        with urllib.request.urlopen(self.url + method, data,
                                    timeout=http_timeout) as r:
            reply = json.load(r)
        if not reply.get("ok"):
            raise RuntimeError(reply.get("description", "Telegram error"))
        return reply["result"]

    def updates(self, offset, wait=POLL_TIMEOUT):
        """Long-poll: returns as soon as a message arrives, or after `wait` s."""
        return self.call("getUpdates", http_timeout=wait + 10, offset=offset,
                         timeout=wait, allowed_updates=["message"])

    def send(self, chat_id, text):
        try:
            self.call("sendMessage", chat_id=chat_id, text=text[:4000])
        except Exception as e:
            log(f"couldn't reply: {e}")


def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


def handle(bot, chat_id, text):
    """React to one message from the paired chat."""
    cmd = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
    if cmd in ("/start", "/help"):
        bot.send(chat_id, HELP)
        return
    if cmd == "/list":
        bot.send(chat_id, board_summary())
        return
    notes, errors = parse_message(text)
    if notes:
        add_notes(notes)
    reply = [f"✓ Added: {title} ({human_duration(s)})" for s, title in notes]
    reply += [f"✗ Not added, {e}" for e in errors]
    bot.send(chat_id, "\n".join(reply) or HELP)


def run():
    cfg = load_config()
    if not cfg.get("token") or not cfg.get("chat_id"):
        log(f"not set up yet: run  python3 -m lib.telegram_bot setup  ({CONFIG_PATH})")
        return 1
    bot = Telegram(cfg["token"])
    offset = cfg.get("offset", 0)
    log("listening")
    delay = 5
    while True:
        try:
            updates = bot.updates(offset)
            delay = 5
        except (urllib.error.URLError, OSError, RuntimeError, ValueError) as e:
            log(f"Telegram unreachable ({e}); retrying in {delay}s")
            time.sleep(delay)
            delay = min(delay * 2, 300)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = msg.get("chat", {}).get("id")
            text = msg.get("text")
            if chat != cfg["chat_id"]:
                if chat is not None:
                    log(f"ignored a message from another chat ({chat})")
                continue
            if text:
                try:
                    handle(bot, chat, text)
                except Exception as e:  # never let one message kill the service
                    log(f"failed on a message: {e}")
                    bot.send(chat, f"Something went wrong: {e}")
        if updates:
            cfg["offset"] = offset
            save_config(cfg)


def setup():
    print("Kanban Telegram bot setup\n")
    print("1. In Telegram, open a chat with @BotFather, send /newbot and follow")
    print("   the steps. It gives you a token like 123456789:AAE...\n")
    cfg = load_config()
    token = getpass.getpass("2. Paste the bot token (hidden): ").strip()
    if not token and cfg.get("token"):
        token = cfg["token"]
        print("   (keeping the saved token)")
    bot = Telegram(token)
    try:
        me = bot.call("getMe")
    except Exception as e:
        print(f"\nThat token didn't work: {e}")
        return 1
    print(f"   OK, your bot is @{me['username']}\n")

    code = f"{secrets.randbelow(10**6):06d}"
    print(f"3. On your phone, open https://t.me/{me['username']} and send:\n")
    print(f"       /start {code}\n")
    print("   Waiting for it (Ctrl+C to give up)...")
    offset = 0
    # Skip anything sent before now.
    try:
        old = bot.call("getUpdates", offset=-1, timeout=0)  # newest only
        if old:
            offset = old[-1]["update_id"] + 1
    except Exception:
        pass
    while True:
        try:
            updates = bot.updates(offset, wait=30)
        except Exception as e:
            print(f"   (network problem: {e}; retrying)")
            time.sleep(3)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            if (msg.get("text") or "").strip() == f"/start {code}":
                chat_id = msg["chat"]["id"]
                save_config({"token": token, "chat_id": chat_id, "offset": offset})
                bot.send(chat_id, "Paired with your Kanban board.\n\n" + HELP)
                print(f"\nPaired. Settings saved to {CONFIG_PATH} (only you can read it).")
                return 0


def main(argv):
    if len(argv) > 1 and argv[1] == "setup":
        return setup()
    if len(argv) > 1 and argv[1] == "run":
        return run()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
