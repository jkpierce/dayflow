# Telegram bot (removed): implementation notes

An earlier version let you add Kanban notes by messaging a private Telegram bot from
your phone. It was removed from `main` as unneeded. The full working code is kept on the
branch **`backup/telegram-bot`** (commit `9672dd5`).

## Restoring it

```bash
git checkout backup/telegram-bot -- lib/telegram_bot.py telegram-setup.sh
```

Then re-add the board's `add-notes` action (below) and the README section, both in
commit `9672dd5`. Or cherry-pick the whole commit: `git cherry-pick 9672dd5`. That
commit also changed the 30-minute default in `lib/boardtext.py`, which `main` already
has, and moved `APP_ID` into `lib/boardstate.py`, which `main` also already has.

## What it did

- You message the bot one note per line: `45min | title`, `45min title` (the `|` is
  optional, for phone keyboards) or just `title` (30 minutes). It adds them to To Do
  and replies `✓ Added: title (45m)`, or `✗ Not added, …` for a bad time.
- `/list` replied with To Do and Doing; `/start` and `/help` showed the format.
- Messages sent while the computer was off were picked up later (Telegram keeps
  undelivered updates for 24 hours).

## How it worked

**`lib/telegram_bot.py`** (standard library only, plus `gi` for D-Bus):

- *Transport.* Long-polling the Bot API with `urllib`: `getUpdates` with
  `timeout=50` (the HTTP timeout is 10 s longer), `allowed_updates=["message"]`.
  The last `update_id + 1` was saved as `offset` in the config after each batch, so
  nothing was handled twice across restarts. Network errors backed off 5 s → 300 s.
  No webhook, so no open ports or public address.
  - Note: Telegram's `getUpdates` takes a `timeout` parameter, so the HTTP timeout
    argument of the `call()` helper had to be named something else (`http_timeout`).
- *Security.* The bot token and the paired `chat_id` lived in
  `~/.config/dayflow/telegram.json`, created with mode `0600` and written atomically
  (`os.open(..., 0o600)` then `os.replace`). Every update from any other chat was
  ignored and logged. The token was never in the repo.
- *Pairing* (`setup`): read the token with `getpass`, checked it with `getMe`,
  skipped any old updates (`getUpdates offset=-1`), printed a random 6-digit code,
  and waited for exactly `/start <code>`; that chat's id became the only allowed one.
- *Parsing* (`parse_message`): one note per line, leading `-`, `•`, `*` stripped.
  `|` lines go through `lib.tasklist.parse_line`. Without `|`, the first word counts
  as a time only if it has a unit (`45min`, `1h`, `1h30`, `90m`); bare numbers stay in
  the title, so `2 papers to read` and `3d variance figure` are titles.
- *Adding notes:*
  - **Board open:** checked `NameHasOwner(APP_ID)` on the session bus, then called
    `org.gtk.Actions.Activate("add-notes", [json], {})` on the app's object path
    (`/` + `APP_ID` with dots as slashes). The board added the cards itself, so the
    board process and the bot never both wrote `board.json` (the board saves its
    in-memory state every 15 s while a note runs, which could overwrite an outside
    write made between its 2-second reload checks).
  - **Board closed** (or the D-Bus call failed): load `board.json`, append
    `new_card(...)` placed in To Do, create the Taskwarrior task with
    `tasks.add_task`, save.

**Board side (`lib/board.py`, `BoardApp.__init__`):** an app action

```python
add_notes = Gio.SimpleAction.new("add-notes", GLib.VariantType.new("s"))
add_notes.connect("activate", self._on_add_notes)
self.add_action(add_notes)
```

whose handler decoded `[[seconds, title], ...]`, called `win.add_cards(notes)` (the
same path as the add box, which also creates the Taskwarrior tasks on the worker
thread) and showed a toast "From your phone: …". GApplication exports app actions on
D-Bus automatically, so nothing else was needed.

**`telegram-setup.sh`:** stopped any running bot (so it couldn't swallow the pairing
message), ran `python3 -m lib.telegram_bot setup`, then wrote and enabled a systemd
user unit `~/.config/systemd/user/kanban-telegram.service`
(`ExecStart=/usr/bin/python3 -m lib.telegram_bot run`, `Restart=always`,
`WantedBy=default.target`). `--remove` disabled and deleted the unit.

## How it was tested

Against a small fake Bot API server (`getMe`, `getUpdates` with offsets,
`sendMessage`, plus test-only endpoints to queue messages and read replies), with:

- `DAYFLOW_TELEGRAM_API` pointing the bot at the fake server,
- `DAYFLOW_TELEGRAM_CONFIG` and `DAYFLOW_BOARD` pointing at scratch files,
- `TASKRC` pointing Taskwarrior at a scratch database,
- `DAYFLOW_APP_ID` giving the test board its own D-Bus name.

Covered: pairing (an old message and a wrong code ignored), several notes in one
message, a bad time reported, another chat ignored, `/list`, adding with the board
closed (file + Taskwarrior) and open (D-Bus). It never ran against the real Telegram.

## Alternatives considered

- **ntfy** (push-notification app + a listener): simplest, no account, but messages
  pass through a public server, protected only by the topic name unless you set up
  access control.
- **Real SMS** via Twilio: costs money and needs a public webhook.
- **Email** (IMAP polling): needs an email password stored locally.
- **GSConnect / KDE Connect:** same Wi-Fi only.
