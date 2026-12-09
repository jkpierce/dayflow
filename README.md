# Dayflow

A task timer with two faces that share one task list:

- **Dayflow Board**: a desktop kanban board of post-it notes (To Do → Doing → Done)
  where dragging a note into Doing starts its timer.
- **Terminal timer**: a live terminal dashboard that runs through the same notes
  one after another.

Edit the list as plain text with `./edit-board.sh`, from the board window, or both.
Time is tracked in **Timewarrior**, tasks live in **Taskwarrior**, and you get desktop
notifications and an alarm sound when a note's time is up.

## Commands

| Script | Suggested alias | What it does |
|--------|-----------------|--------------|
| `./board.sh` | `dayflow` | Open the kanban board |
| `./edit-board.sh` | `dayflow-edit` | Edit the notes as text in your editor |
| `./start.sh` | `dayflow-timer` | Run the notes in the terminal timer |
| `./install-board.sh` | | Add "Dayflow Board" to the GNOME app grid |
| `./telegram-setup.sh` | | Add notes by messaging a Telegram bot |

## Editing the notes (`dayflow-edit`)

Opens the notes in your editor (`$VISUAL`, `$EDITOR`, else nano):

```
## To Do
30min | Write documentation
1h    | Review pull requests
## Doing
15min | Check email
## Done
10min | Sell off stocks
```

- Change a line to change the estimate. Move a line under another heading to move the note.
- Add a line to add a note (no `|` and estimate means 30 minutes). Delete a line to delete
  the note; its Taskwarrior task is deleted too unless it was already completed.
- Notes are matched by title, so renaming a title counts as delete + add.
- Save and close to apply. Typos are reported and the editor reopens.
- An open board window, or a running terminal timer, picks up the change within seconds.

Estimates: `30min`, `1h`, `1h30min`, `1h30`, `90m`, `15min`, `30sec`, `10s`, `1.5h`, etc.
A bare number means minutes.

## Dayflow Board

Notes are pink in To Do, yellow in Doing and blue in Done. They're big when a column has
room and shrink into 2–4 per row as it fills up, and each lands at a slightly random angle
whenever you move it.

- **Add a note**: type `30min | Write documentation` in the box and press Enter.
- **Drag a note into Doing** (or press ▶) to start its timer and Timewarrior tracking.
  Only one note runs at a time; starting another pauses the first.
- **Top panel**: the current note's countdown with pause/resume, **reset** (start the
  countdown over at the full estimate, running or paused), **+5 min** and done.
- **When the estimate is reached** you get a notification and a phone-style timer alarm
  that **keeps ringing until you stop it**: press the pulsing **Stop alarm** button or
  Esc, or pause, reset, +5 min, or move the note. The note keeps counting into overtime
  (in red) until you finish it.
- **Drag a note into Done** (or press ✓) to stop tracking and mark the task completed.
  Dragging it back out reopens the task.
- **Right-click a note** (or use its **⋮** menu) to edit, reset, move or delete it, or
  **Change time and restart**: enter a new time and the note starts over from zero
  with it, moving to Doing if it isn't there already. The trash button clears the
  whole board (it asks first). The main menu imports a `tasks.txt`-style file, pulls
  existing `+today` tasks from Taskwarrior, or clears the Done column.
- **Top bar**: while the board is open, the current note's countdown and the first few
  words of its title show in the GNOME top bar (`▶ 24:13  Write the Conclusion`; ⏸ when
  paused, ⏰ while the alarm rings, `+` in overtime). Click it for a menu: show the board,
  pause/resume, +5 min, reset, done, stop alarm. It uses Ubuntu's AppIndicator extension
  (on by default); on other desktops, enable an AppIndicator/KStatusNotifierItem extension.
- Closing the window pauses the running note so Timewarrior doesn't track overnight.

On Wayland, use GNOME's window menu → *Always on Top* to keep it above other windows.

## Add notes from your phone (Telegram)

Message a private Telegram bot and the notes land in To Do, whether or not the board
is open.

```
45min | Email Tanguy about the draft
45min Email Tanguy about the draft
buy printer paper
```

One note per line; the `|` is optional, and no time means 30 minutes. The bot replies
`✓ Added: …` for each note. `/list` shows what's in To Do and Doing.

**Setup (once):**

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, pick a name and a
   username ending in `bot`. It gives you a token like `123456789:AAE…`.
2. Run `./telegram-setup.sh`, paste the token, then send the `/start <code>` it shows
   you to your new bot from your phone.

That pairs your phone (the bot ignores everyone else) and starts a background service,
`kanban-telegram`, that runs whenever you're logged in. The token and your chat id are
saved in `~/.config/dayflow/telegram.json`, readable only by you.

- Status / logs: `systemctl --user status kanban-telegram`,
  `journalctl --user -u kanban-telegram`
- Re-pair or change the token: run `./telegram-setup.sh` again.
- Remove: `./telegram-setup.sh --remove`

Messages sent while your computer is off arrive when it's back (Telegram keeps them
for 24 hours).

## Terminal timer

```bash
./start.sh
```

Runs whatever is in Doing first, then To Do from the top. Each note moves to Doing while
it runs and to Done when its time is up, then the next one starts automatically, with a
notification and the alarm at each change.

| Key | Action |
|-----|--------|
| `p` | Pause / resume |
| `d` | Done now, move on to the next note |
| `+` | 5 more minutes |
| `r` | Reset the timer to the full estimate |
| `q` / Ctrl+C | Pause and quit (the note stays in Doing) |

Use the board or the terminal timer at one time, not both at once, or you'll get two
alarms for the same note.

## Where things are stored

- Notes: `~/.local/share/dayflow/board.json` (set `DAYFLOW_BOARD` to use another file).
- Each note is a Taskwarrior task tagged `+dayflow`, completed when the note reaches Done.
- Time is tracked in Timewarrior with the note's title and the `dayflow` tag
  (`timew summary :week dayflow`).

## Dependencies

Tested on **Ubuntu 25.10** (GNOME Shell 49).

```bash
sudo apt install taskwarrior timewarrior libnotify-bin pulseaudio-utils \
    python3-gi gir1.2-adw-1 fonts-comic-neue
pip install rich      # for the terminal timer
```

The board runs with the system Python (`/usr/bin/python3`), which has GTK 4 and
libadwaita. Ubuntu doesn't ship Comic Sans, so the notes use Comic Neue.

Configure Taskwarrior's estimate field (if not already set):

```bash
task config uda.estimate.type duration
task config uda.estimate.label estimate
```

### Custom sounds

- `sounds/timer.wav` is the board's repeating alarm (four quick beeps and a pause). Rebuild
  it with `python3 sounds/make_timer_sound.py` after tweaking the pitch or timing there,
  or replace it with any `.wav`/`.oga` you like (delete it to fall back to `alarm.oga`).
- `sounds/alarm.oga` is the one-shot sound the terminal timer plays between notes.
