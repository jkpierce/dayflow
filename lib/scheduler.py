"""Dayflow terminal timer.

Works through the same notes as the Dayflow Board, in order: whatever is in
Doing first, then To Do from the top. Each note moves to Doing while its
timer runs and to Done when its time is up (or when you press d), so the
board, the terminal timer and `dayflow-edit` always share one task list.

Keys:  p pause/resume   d done now   + 5 more minutes   r reset timer   q quit

Edits made with `dayflow-edit` (or in the board window) while this runs are
picked up within a second.
"""

import sys
import time

from rich.align import Align
from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table

from lib import tasks, tracker
from lib.boardstate import STATE_PATH, TIMEW_TAG, Board, pause_stale, random_pose
from lib.notify import alert, send_notification
from lib.timer import (
    format_seconds,
    human_duration,
    read_key,
    restore_terminal,
    setup_terminal,
)


EXTEND_STEP = 5 * 60
HEARTBEAT = 30  # seconds between saves while a note runs (see STALE_AFTER)
TICK = 0.2  # seconds between screen refreshes / key checks

console = Console()


def warn(message):
    console.print(f"[yellow]{message}[/yellow]")


class Runner:
    """Starts, pauses and finishes board notes, keeping Taskwarrior,
    Timewarrior and the board file in step."""

    def __init__(self, path=STATE_PATH):
        self.board = Board(path)

    # ----- board file -----

    def save(self):
        self.board.save()

    def sync(self):
        """Reload if dayflow-edit or the board window changed the file."""
        if self.board.changed_on_disk():
            self.board.load()
            return True
        return False

    def queue(self):
        return self.board.column("doing") + self.board.column("todo")

    # ----- timer actions -----

    def _track(self, card):
        try:
            tracker.start_tracking(card["title"], TIMEW_TAG)
        except Exception as e:
            warn(f"Timewarrior didn't start tracking: {e}")

    def _untrack(self):
        try:
            tracker.stop_tracking()
        except Exception as e:
            warn(f"Timewarrior didn't stop tracking: {e}")

    def start(self, card):
        if card["column"] != "doing":
            self.board.place(card, "doing", 0)
            card.update(random_pose())
        # Only one note runs at a time, as on the board.
        for other in self.board.cards:
            if other is not card and other.get("running_since"):
                other["spent"] = Board.elapsed(other)
                other["running_since"] = None
        if not card.get("running_since"):
            card["running_since"] = time.time()
            self._track(card)
        if Board.elapsed(card) < Board.target(card):
            card["alerted"] = False
        self.save()

    def pause(self, card):
        if card.get("running_since"):
            card["spent"] = Board.elapsed(card)
            card["running_since"] = None
            self._untrack()
            self.save()

    def resume(self, card):
        if not card.get("running_since"):
            card["running_since"] = time.time()
            self._track(card)
            self.save()

    def reset(self, card):
        card["spent"] = 0.0
        card["extended"] = 0
        card["alerted"] = False
        if card.get("running_since"):
            card["running_since"] = time.time()
        self.save()

    def extend(self, card):
        card["extended"] = card.get("extended", 0) + EXTEND_STEP
        card["alerted"] = False
        self.save()

    def finish(self, card):
        if card.get("running_since"):
            card["spent"] = Board.elapsed(card)
            card["running_since"] = None
            self._untrack()
        self.board.place(card, "done", None)
        card.update(random_pose())
        card["done_at"] = time.time()
        card["alerted"] = True
        if card.get("uuid"):
            try:
                tasks.mark_done(card["uuid"])
            except Exception as e:
                warn(f"Taskwarrior didn't mark it done: {e}")
        self.save()


def build_dashboard(card, elapsed, target, running, upcoming):
    remaining = target - elapsed
    if running:
        status, style = "ACTIVE", "bold green"
    else:
        status, style = "⏸  PAUSED", "bold yellow"

    est = human_duration(card["estimate"])
    if card.get("extended"):
        est += f" +{human_duration(card['extended'])}"

    text = (
        f"\n[bold cyan]{card['title']}[/bold cyan]\n\n"
        f"Status: [{style}]{status}[/{style}]\n\n"
        f"Elapsed:   {format_seconds(elapsed)}\n"
        f"Remaining: {format_seconds(max(0, remaining))}   (estimate {est})\n"
    )

    grid = Table.grid(expand=True)
    grid.add_row(Panel(Align.center(text), title="Dayflow", border_style="green"))

    if upcoming:
        lines = [f"- {c['title']} ({human_duration(Board.target(c))})"
                 for c in upcoming[:5]]
        if len(upcoming) > 5:
            lines.append(f"  … and {len(upcoming) - 5} more")
        queue_text = "\n".join(lines)
    else:
        queue_text = "No more notes after this one"
    grid.add_row(Panel(queue_text, title="Up next", border_style="blue"))

    grid.add_row(Align.center(
        "[dim][bold]p[/bold] pause/resume   [bold]d[/bold] done now   "
        "[bold]+[/bold] 5 more min   [bold]r[/bold] reset   [bold]q[/bold] quit[/dim]"
    ))
    return grid


def run_card(runner, card_id, live):
    """Run one note until it's done. Returns 'done', 'quit' or 'changed'
    (the note was moved or deleted elsewhere)."""

    while True:
        if runner.sync():
            card = runner.board.get(card_id)
            if card is None or card["column"] != "doing":
                return "changed"
        card = runner.board.get(card_id)

        key = (read_key() or "").lower()
        if key == "p":
            if card.get("running_since"):
                runner.pause(card)
            else:
                runner.resume(card)
        elif key == "d":
            runner.finish(card)
            return "done"
        elif key in ("+", "="):
            runner.extend(card)
        elif key == "r":
            runner.reset(card)
        elif key == "q":
            runner.pause(card)
            return "quit"

        running = bool(card.get("running_since"))
        elapsed = Board.elapsed(card)
        target = Board.target(card)

        if running and elapsed >= target:
            runner.finish(card)
            return "done"

        # Heartbeat, so a board opened later knows this timer is alive.
        if running and time.time() - (runner.board.saved_at or 0) > HEARTBEAT:
            runner.save()

        upcoming = [c for c in runner.queue() if c["id"] != card_id]
        live.update(build_dashboard(card, int(elapsed), target, running, upcoming))
        time.sleep(TICK)


def announce_done(card, next_card, sound=True):
    if next_card:
        msg = (f"✓ {card['title']}\n\n"
               f"→ Next: {next_card['title']} ({human_duration(Board.target(next_card))})")
    else:
        msg = f"✓ {card['title']}\n\nThat was the last one."
    alert("Task Complete", msg, urgency="normal", sound=sound)


def main():
    runner = Runner()
    for card, stopped_at in pause_stale(runner.board):
        tracker.stop_tracking_at(card["title"], stopped_at)
        when = time.strftime("%H:%M on %a %-d %b", time.localtime(stopped_at))
        console.print(f"[yellow]Paused “{card['title']}”: it was left running "
                      f"when Dayflow stopped at {when}.[/yellow]")
        runner.save()
    queue = runner.queue()

    if not queue:
        console.print("[bold red]Nothing to do:[/bold red] the board has no notes "
                      "in To Do or Doing. Add some with [bold]dayflow-edit[/bold].")
        return 1

    console.print("\n[bold green]Starting Dayflow...[/bold green]\n")
    console.print("[bold]Today's notes:[/bold]")
    for c in queue:
        console.print(f"  • {c['title']} ({human_duration(Board.target(c))})")
    console.print()

    old = setup_terminal()
    current = None
    finished = 0
    try:
        send_notification(
            "Starting Dayflow",
            f"First up: {queue[0]['title']} ({human_duration(Board.target(queue[0]))})",
        )
        with Live(console=console, refresh_per_second=1 / TICK,
                  transient=False) as live:
            while True:
                runner.sync()
                queue = runner.queue()
                if not queue:
                    break
                current = queue[0]
                runner.start(current)
                result = run_card(runner, current["id"], live)
                if result == "quit":
                    current = None
                    console.print("\n[bold yellow]Paused and quit.[/bold yellow] "
                                  "The note stays in Doing; run dayflow-timer "
                                  "or open the board to carry on.\n")
                    return 0
                if result == "done":
                    finished += 1
                    nxt = next(iter(runner.queue()), None)
                    announce_done(current, nxt, runner.board.sound)
                current = None

        time.sleep(1)  # let the last completion sound finish
        send_notification("Sequence Complete", "All notes finished")
        console.print(f"\n[bold cyan]Dayflow complete: {finished} "
                      f"note{'s' if finished != 1 else ''} done.[/bold cyan]\n")
        return 0

    except KeyboardInterrupt:
        # Ctrl+C: pause whatever was running so no time is lost or overcounted.
        if current is not None:
            card = runner.board.get(current["id"])
            if card:
                runner.pause(card)
        console.print("\n[bold yellow]Dayflow stopped.[/bold yellow] "
                      "The note stays in Doing.\n")
        return 130

    finally:
        restore_terminal(old)


if __name__ == "__main__":
    sys.exit(main())
