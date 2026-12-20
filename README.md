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
| `./install-board.sh` | | Add "Kanban" with its post-it icon to the GNOME app grid (`--remove` to undo) |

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

Notes are classic neon post-its: pink in To Do, yellow in Doing and blue in Done. To keep
your eye on what you're working on, To Do notes are dimmed a little and Done notes more
(hover over one to see it at full colour). They're big when a column has
room and shrink into 2–4 per row as it fills up, and each lands at a slightly random angle
whenever you move it.
Each note has a small number in its top-left corner: its place in the column, counted
from the top left in reading order, so 1 in To Do is what's next. **Click the number** and
type a new one to move the note there, and **rest the pointer on a note's text** for a second to see a bigger copy (1.25× the largest note size) with all its text; it hides when you move off or click, **double-click its text** or **its time** (bottom left) to edit it in place
(Enter or clicking away saves, Esc cancels).

- **Add a note**: type `30min | Write documentation` in the box and press Enter.
- **Drag a note into an empty Doing** and its timer starts right away. Notes dragged into
  Doing while other notes are already there wait without starting. **Press ▶** on a note (or in the top panel) to start its timer and Timewarrior
  tracking. Only one note runs at a time; starting another pauses the first.
- **WIP limit**: Doing holds at most 2 notes (its work-in-progress limit), shown in its
  header as `1/2`. Adding a third is refused with a reminder to finish or move one back
  first, and an **Add anyway** button for when you really mean it; the count turns red
  while Doing is over its limit. Change it (or set 0 for no limit) in the main menu under
  **Doing limit (WIP)…**.
- **When nothing is running**, the top panel shows the note that's ready with a short
  nudge to start it, and its ▶ pulses. After 10 minutes with nothing running you get a
  quiet reminder notification, at most every 30 minutes.
- **Top panel**: the current note's countdown with pause/resume, **reset** (start the
  countdown over at the full estimate, running or paused), **+5 min** and done.
- **When the estimate is reached** you get a notification and a phone-style timer alarm
  that **keeps ringing until you stop it**: press the pulsing **Stop alarm** button or
  Esc, or pause, reset, +5 min, or move the note. The note keeps counting into overtime
  (in red) until you finish it.
- **Sound on/off**: the speaker button at the top right mutes the alarm (and asks the
  notification not to make a sound), e.g. at night. The notification still shows. It's
  remembered in the board file, and the terminal timer follows it too.
- **Folders**: blue folders at the bottom of a column hold notes out of sight. To Do
  starts with one ("Later"); right-click an empty part of any column → **New folder…**
  to add another there. Drop a note on a folder and it goes inside. Click a folder to
  open it in its column; **← Back** returns. Double-click the folder's name (inside it)
  to rename it; right-click a folder → **Delete folder…** to remove it (its notes go
  back onto the column). To take a note out, drag it onto any column's heading (its own column's
  heading puts it back on the main board) or onto another column, or right-click it →
  Move to…. A note in a Done folder stays done. In `dayflow-edit` each folder is a
  `## Folder: name` heading under its column.
- **Computer sleep**: when the computer goes to sleep (lid closed, suspend), the board
  pauses the running note first, so the time asleep isn't counted, in the board or in
  Timewarrior. Press ▶ when you're back. If the sleep signal is ever missed, the board
  notices the gap when it wakes and pauses the note as of the moment it went quiet.
- **Forgot to start the timer?** Click a note's progress bar (or the big one in the top
  panel) to move its timer forward to that point, e.g. halfway on a 30-minute note = 15
  minutes done. It only moves forward. The added time also goes into Timewarrior, just
  before the running timer started (or before now if nothing runs); if that would
  overlap other tracked time, the board says so and leaves Timewarrior alone.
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
- **History** (the clock button, the main menu, or Ctrl+H): every note you've finished,
  by day, with when you finished it, its estimate and the time tracked on it (amber
  when well over the estimate), plus daily totals. It's read from Taskwarrior's
  completed `+dayflow` tasks and Timewarrior, so clearing the Done column doesn't lose
  anything.
- Closing the window pauses the running note so Timewarrior doesn't track overnight, and
  so do logging out and shutting down. If the board ever stops without pausing (a
  crash, a power cut), the next time the board or terminal timer starts it pauses the
  note as of the moment it stopped and ends the Timewarrior interval there.

On Wayland, use GNOME's window menu → *Always on Top* to keep it above other windows.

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
