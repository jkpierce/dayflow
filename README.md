# Dayflow

A task-timer that reads tasks from a text file, tracks them with **Taskwarrior** + **Timewarrior**, and notifies you with desktop popups and sounds at each task transition.

## Features

- **Reads tasks from a plain text file** — no manual taskwarrior commands needed
- **Live terminal dashboard** — shows current task, elapsed/remaining time, and upcoming queue
- **Desktop notifications** — combined popup at each transition shows what finished and what's next
- **Sound alerts** — Star Trek computer alarm plays when a task completes
- **Keyboard controls** — `p` to pause/resume, `q` to quit
- **Auto-advance** — tasks run one after the other automatically
- **Time tracking** — time is logged in Timewarrior

## Dayflow Board (kanban + timer)

A desktop window with three columns of post-it notes:
**To Do** (pink) → **Doing** (yellow) → **Done** (blue).
Notes are big when a column has room and shrink into 2–4 per row as it fills up.
Each note lands at a slightly random angle and offset whenever you move it.

```bash
./board.sh            # run it
./install-board.sh    # optional: add "Dayflow Board" to the GNOME app grid
```

- **Add a note**: type `30min | Write documentation` in the box and press Enter
  (no `|` and estimate means 25 minutes). Each note also becomes a Taskwarrior task tagged `+dayflow`.
- **Drag a note into Doing** to start its timer and Timewarrior tracking. Only one
  note runs at a time; starting another pauses the first. ▶ on a note does the same.
- **When the estimate is reached** you get a notification and the alarm sound; the
  note keeps counting into overtime (in red) until you finish it. `+5 min` gives it more time.
- **Drag a note into Done** (or press ✓) to stop tracking and mark the task completed.
  Dragging it back out of Done reopens the task.
- The **⋮** menu on a note edits, moves, or deletes it. The header menu imports
  `tasks.txt`, pulls existing `+today` tasks from Taskwarrior, or clears the Done column.
- **Edit as text**: `./edit-board.sh` opens the board in your editor (`$EDITOR`, else nano)
  as `estimate | title` lines under `## To Do`, `## Doing`, `## Done` headings. Edit, move,
  add or delete lines, then save and close; the board and Taskwarrior are updated, and an
  open board window reloads by itself.
- Closing the window pauses the running note so Timewarrior doesn't track overnight.
  The board is saved in `~/.local/share/dayflow/board.json`.

Needs GTK 4 + libadwaita for the system Python (preinstalled on Ubuntu 25.10;
otherwise `sudo apt install python3-gi gir1.2-adw-1`). Ubuntu doesn't ship Comic Sans,
so the notes use Comic Neue (`sudo apt install fonts-comic-neue`).
On Wayland, use GNOME's window menu → *Always on Top* to keep it above other windows.

## Dependencies

Tested on **Ubuntu 25.10** (GNOME Shell 49).

```bash
sudo apt install taskwarrior timewarrior libnotify-bin pulseaudio-utils zenity python3-pip jq
pip install rich
```

Configure Taskwarrior's estimate field (if not already set):

```bash
task config uda.estimate.type duration
task config uda.estimate.label estimate
```

## Installation

```bash
git clone https://github.com/jkpierce/dayflow.git ~/dayflow
cd ~/dayflow
```

## Usage

### 1. Write your tasks

Edit `tasks.txt`:

```
# Dayflow Task List
# Format: estimate | task description

30min | Write documentation
1h    | Review pull requests
15min | Check email
```

Supported estimates: `30min`, `1h`, `1h30min`, `1h30`, `90m`, `15min`, `30sec`, `10s`, `1.5h`, etc.
A bare number means minutes. Lines that can't be parsed are reported and skipped.

### 2. Run it

```bash
cd ~/dayflow
./start.sh
```

### What happens

1. A "Starting Dayflow" popup shows the first task
2. Each task runs through its countdown on the live dashboard
3. At each transition: a combined notification pops up (with sound) showing what finished and what's next
4. After the last task: a quiet "Sequence Complete" popup appears

### Keyboard controls (during a task)

| Key | Action |
|-----|--------|
| `p` | Pause / resume the timer |
| `q` / Ctrl+C | Abort the entire sequence |

### What happens to Taskwarrior?

- Each run first clears pending tasks that a previous Dayflow run added
  (`+today +dayflow`); your other `+today` tasks are left alone
- Tasks are marked **completed** as you finish them
- Tracked time is saved in **Timewarrior** (`timew summary` to view)
- No stale tasks left behind after a run

### Custom sounds

Replace `sounds/alarm.oga` with any `.oga` file to change the alert sound.
