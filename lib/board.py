"""Dayflow Board: a three-column kanban board with Dayflow's task timer.

    To Do  ->  Doing  ->  Done

Drag cards into Doing to line them up; press ▶ on one to start its timer
(and Timewarrior tracking). Only one card runs at a time; starting another
pauses the first. With nothing running, the board nudges you to start one.
When a card reaches its estimate you get a notification and an alarm
that rings until you stop it (Stop alarm / Esc, or pause, +5 min, reset
or move the card). The card keeps counting into overtime until you drag
it to Done, which marks the Taskwarrior task completed.

Run with the system Python (it needs PyGObject / GTK 4 / libadwaita):
    ./board.sh
"""

import datetime
import os
import queue
import signal
import sys
from pathlib import Path
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Graphene, Gtk  # noqa: E402

from lib import history, notify, tasks, topbar, tracker  # noqa: E402
from lib.boardstate import (  # noqa: E402
    APP_ID,
    COLUMNS,
    DEFAULT_ESTIMATE,
    MAX_SHIFT,
    MAX_TILT,
    STATE_PATH,
    TIMEW_TAG,
    Board,
    new_card,
    pause_stale,
    random_pose,
)
from lib.tasklist import parse_line, parse_task_file  # noqa: E402
from lib.timer import (  # noqa: E402
    format_seconds,
    human_duration,
    parse_estimate,
    to_iso_duration,
)


EXTEND_STEP = 5 * 60
# Notes are square. They stay big in a single stack and shrink into more
# notes per row only when a column gets too full to show them all.
NOTE_MAX = 200  # px, roomy column
NOTE_MIN = 72  # px, never smaller than this (the column scrolls instead)
NOTE_MAX_PER_ROW = 4
NOTE_GAP = 8

CSS = """
.column {
    background-color: alpha(var(--window-fg-color), 0.04);
    border-radius: 14px;
    padding: 10px;
    border: 2px solid transparent;
    transition: border-color 150ms, background-color 150ms;
}
.column:drop(active) {
    border-color: var(--accent-bg-color);
    background-color: alpha(var(--accent-bg-color), 0.10);
}
.column-title { font-weight: 800; font-size: 1.05em; }
.folder-tile { padding: 4px 10px; border-radius: 10px; }
.folder-tile.drop-hover { background-color: alpha(var(--accent-bg-color), 0.25); }
.folder-name { font-weight: 700; }
.column-head.drop-hover { background-color: alpha(var(--accent-bg-color), 0.25);
  border-radius: 10px; }
.column-dot { min-width: 10px; min-height: 10px; border-radius: 5px; }
.dot-todo  { background-color: var(--light-5, #9a9996); }
.dot-doing { background-color: var(--accent-bg-color); }
.dot-done  { background-color: var(--success-bg-color, #2ec27e); }

/* Post-it notes in the classic neon colours: pink in To Do, yellow in
   Doing, blue in Done. To keep the eye on Doing, the other two columns are
   dimmed (Done more than To Do); hovering a dimmed note brings it back. */
.kcard {
    border-radius: 2px;
    padding: 7px 6px 5px 8px;
    color: #161616;
    font-family: "Comic Sans MS", "Comic Neue", "Comic Sans", cursive;
    font-weight: 700;
    box-shadow: 0 8px 12px -6px alpha(black, 0.45), 0 1px 2px alpha(black, 0.25);
    transition: transform 150ms ease-out, box-shadow 150ms;
}
.kcard.col-todo  { background-color: #ff7eb9; opacity: 0.55; }
.kcard.col-doing { background-color: #fff740; }
.kcard.col-done  { background-color: #7afcff; opacity: 0.3; }
.kcard.col-doing.in-folder { opacity: 0.55; }
.kcard.col-todo:hover, .kcard.col-done:hover, .kcard.in-folder:hover { opacity: 1; }
@TILT_RULES@
.kcard:hover {
    transform: rotate(0deg) scale(1.03);
    box-shadow: 0 14px 18px -8px alpha(black, 0.5), 0 1px 2px alpha(black, 0.25);
}
.kcard.running {
    box-shadow: 0 0 0 3px #161616, 0 8px 12px -6px alpha(black, 0.5);
}
.kcard.dragging { opacity: 0.35; }
.kcard label, .kcard button { color: #161616; }
.kcard .card-title { font-size: 0.95em; font-weight: 700; }
.kcard entry.inline-edit {
    min-height: 0;
    padding: 0 3px;
    border-radius: 3px;
    background-color: alpha(white, 0.6);
    color: #161616;
    font-family: inherit;
    font-weight: 700;
    font-size: 0.95em;
    box-shadow: inset 0 0 0 1px alpha(#161616, 0.35);
}
/* Position badge in the top-left corner: 1 is the next note to do. */
.kcard .card-rank {
    font-family: sans-serif;
    font-size: 0.72em;
    font-weight: 800;
    min-width: 1.5em;
    min-height: 1.5em;
    border-radius: 999px;
    background-color: alpha(#161616, 0.12);
    color: alpha(#161616, 0.75);
}
.kcard.note-medium .card-rank { font-size: 0.78em; }
.kcard.note-big .card-rank { font-size: 0.85em; }
.kcard .card-meta { font-size: 0.75em; font-weight: 700; opacity: 0.8; }
.kcard button { min-width: 18px; min-height: 18px; padding: 0; margin: 0; }
.kcard button image { -gtk-icon-size: 11px; }
.kcard.note-medium { padding: 10px 8px 7px 10px; }
.kcard.note-medium .card-title { font-size: 1.1em; }
.kcard.note-medium .card-meta { font-size: 0.85em; }
.kcard.note-medium button { min-width: 22px; min-height: 22px; }
.kcard.note-medium button image { -gtk-icon-size: 13px; }
.kcard.note-big { padding: 14px 12px 10px 14px; }
.kcard.note-big .card-title { font-size: 1.35em; }
.kcard.note-big .card-meta { font-size: 0.95em; }
.kcard.note-big button { min-width: 28px; min-height: 28px; }
.kcard.note-big button image { -gtk-icon-size: 16px; }
/* hover zoom: the note at full size, drawn over the original */
.note-zoom { padding: 16px 16px 18px 16px; border-radius: 2px; color: #161616;
    box-shadow: 0 10px 18px -8px alpha(black, 0.6), 0 1px 2px alpha(black, 0.25); }
.note-zoom.col-todo { background-color: #ff7eb9; }
.note-zoom.col-doing { background-color: #fff740; }
.note-zoom.col-done { background-color: #7afcff; }
.note-zoom label { color: #161616; font-size: 1.35em; font-weight: 700;
    font-family: "Comic Sans MS", "Comic Neue", "Comic Sans", cursive; }
.kcard.done .card-title { text-decoration-line: line-through; opacity: 0.7; }
.kcard button:hover { background-color: alpha(#161616, 0.12); }
/* Click a progress bar to set how much is done; padding makes it easier to hit. */
progressbar.seekable { padding: 5px 0; }
/* GTK's progress bar wants 150px; let it shrink with small notes. */
.kcard progressbar, .kcard progressbar > trough { min-width: 0; }
.kcard progressbar > trough { background-color: alpha(#161616, 0.15); min-height: 4px; border-radius: 2px; }
.kcard progressbar > trough > progress { background-color: #161616; min-height: 4px; border-radius: 2px; }
.kcard .overtime { color: #c00018; }
.kcard progressbar.overtime > trough > progress { background-color: #c00018; }
.overtime { color: var(--error-color, #e01b24); font-weight: 700; }
@keyframes alarm-pulse { from { opacity: 1; } to { opacity: 0.45; } }
.alarm-stop { animation: alarm-pulse 0.5s ease-in-out infinite alternate; }
progressbar.overtime > trough > progress { background-color: var(--error-bg-color, #e01b24); }

.now {
    background-color: alpha(var(--accent-bg-color), 0.10);
    border-radius: 14px;
    padding: 12px 16px;
}
.now.idle { background-color: alpha(var(--window-fg-color), 0.04); }
.now-nudge { color: var(--error-color, #e01b24); font-weight: 700; }
@keyframes play-nudge {
    from { box-shadow: 0 0 0 0 alpha(var(--accent-bg-color), 0.7); }
    to   { box-shadow: 0 0 0 10px alpha(var(--accent-bg-color), 0); }
}
.now.waiting .now-play { animation: play-nudge 1.6s ease-out infinite; }
.now-clock { font-size: 2.2em; font-weight: 800; }
.wip-over { color: var(--error-color, #e01b24); font-weight: 800; }
"""


CSS = CSS.replace("@TILT_RULES@", "\n".join(
    f".kcard.tilt-{i + MAX_TILT} {{ transform: rotate({i * 0.25}deg); }}"
    for i in range(-MAX_TILT, MAX_TILT + 1)
))


# ---------------------------------------------------------------------------
# Background worker: Taskwarrior / Timewarrior / sound calls run here, in
# order, so the window never freezes waiting on a subprocess.
# ---------------------------------------------------------------------------

class Worker:
    def __init__(self, on_error):
        self._q = queue.Queue()
        self._on_error = on_error
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, fn, *args):
        self._q.put((fn, args))

    def _run(self):
        while True:
            job = self._q.get()
            if job is None:
                return
            fn, args = job
            try:
                fn(*args)
            except Exception as e:  # report, never kill the worker
                GLib.idle_add(self._on_error, str(e))

    def shutdown(self, timeout=10):
        self._q.put(None)
        self._thread.join(timeout)


def _send_alert(title, message, sound=True):
    try:
        notify.send_notification(title, message, urgency="critical", timeout=8000,
                                 sound=sound)
    except Exception as e:
        print(f"dayflow: notification failed: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Widgets
# ---------------------------------------------------------------------------

def short_clock(seconds):
    """MM:SS under an hour, H:MM:SS above; fits on a small note."""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"


def seekable(bar, on_seek):
    """Clicking `bar` calls on_seek(fraction of its width clicked)."""
    bar.add_css_class("seekable")
    bar.set_cursor_from_name("pointer")
    bar.set_tooltip_text("Click to move the timer forward to here "
                         "(for time you forgot to record)")
    click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)

    def on_click(gesture, n_press, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        width = bar.get_width()
        if width > 0:
            on_seek(min(1.0, max(0.0, x / width)))

    click.connect("released", on_click)
    bar.add_controller(click)


class InlineEdit(Gtk.Stack):
    """Shows `label`; a click (or `presses` clicks) on it swaps in a text box.
    Enter or clicking away saves (calls on_commit(text)), Esc cancels."""

    def __init__(self, label, on_commit, width_chars=None, digits=False, tooltip=None,
                 presses=1, start_text=None):
        super().__init__(transition_type=Gtk.StackTransitionType.NONE,
                         hhomogeneous=False, vhomogeneous=False,
                         hexpand=label.get_hexpand(), valign=label.get_valign())
        self.label = label
        self.on_commit = on_commit
        self.presses = presses
        # What the text box starts with, if not the label's text.
        self.start_text = start_text or label.get_text
        self.entry = Gtk.Entry(valign=Gtk.Align.START)
        self.entry.add_css_class("inline-edit")
        if width_chars:
            self.entry.set_width_chars(width_chars)
            self.entry.set_max_width_chars(width_chars)
        if digits:
            self.entry.set_input_purpose(Gtk.InputPurpose.DIGITS)
            self.entry.set_alignment(0.5)
        self.add_named(label, "label")
        self.add_named(self.entry, "edit")
        label.set_cursor_from_name("text" if not digits else "pointer")
        if tooltip:
            label.set_tooltip_text(tooltip)
        self._editing = False

        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("released", self._on_click)
        label.add_controller(click)
        self.entry.connect("activate", lambda *_: self.finish(True))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.entry.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: self.finish(True))
        self.entry.add_controller(focus)

    def _on_click(self, gesture, n_press, x, y):
        if n_press < self.presses:
            return  # e.g. the first click of a double-click
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._editing = True
        self._start = self.start_text()
        self.entry.set_text(self._start)
        self.set_visible_child_name("edit")
        self.entry.grab_focus()  # selects all, so typing replaces it

    def _on_key(self, ctrl, keyval, keycode, state):
        if keyval == Gdk.KEY_Escape:
            self.finish(False)
            return True
        return False

    def finish(self, save):
        if not self._editing:
            return
        self._editing = False
        text = self.entry.get_text().strip()
        self.set_visible_child_name("label")
        if save and text and text != self._start:
            # After this event: saving re-renders the board, replacing us.
            GLib.idle_add(lambda: (self.on_commit(text), False)[1])


class CardWidget(Gtk.Box):
    def __init__(self, win, card):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.win = win
        self.card_id = card["id"]
        self.add_css_class("kcard")
        home = win.board.home(card["column"])
        self.add_css_class(f"col-{home}")
        if home != card["column"]:
            self.add_css_class("in-folder")
        if "tilt" not in card:  # boards saved before notes had a pose
            card.update(random_pose())
        self.add_css_class(f"tilt-{card['tilt'] + MAX_TILT}")
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        # Shift off the grid spot; the opposite margins keep cells equal size.
        self.set_margin_start(card["dx"])
        self.set_margin_end(MAX_SHIFT - card["dx"])
        self.set_margin_top(card["dy"])
        self.set_margin_bottom(MAX_SHIFT - card["dy"])
        self.set_vexpand(False)  # stay square even when alone in a column

        top = Gtk.Box(spacing=4)
        # Position in the column, in reading order (set by Column._place).
        self.rank = Gtk.Label(valign=Gtk.Align.START)
        self.rank.add_css_class("card-rank")
        self.rank.add_css_class("numeric")
        # Click the number and type a new one to move the note there.
        top.append(InlineEdit(self.rank, lambda t: win.set_rank(self.card_id, t),
                              width_chars=2, digits=True,
                              tooltip="Click to type a new position"))
        self.title = Gtk.Label(
            label=card["title"], xalign=0, yalign=0, wrap=True, hexpand=True,
            wrap_mode=2,  # WORD_CHAR
            max_width_chars=1,  # wrap to the note's width, don't widen it
            lines=3, ellipsize=3,  # Pango.EllipsizeMode.END
        )
        top.set_vexpand(True)
        self.title.add_css_class("card-title")
        # Double-click the text to edit it in place.
        top.append(InlineEdit(self.title, lambda t: win.rename(self.card_id, t),
                              tooltip="Double-click to edit", presses=2))
        self.set_note_size(NOTE_MAX)

        menu = Gio.Menu()
        menu.append("Change time and restart…", f"win.card-retime::{card['id']}")
        menu.append("Edit…", f"win.card-edit::{card['id']}")
        if home != "done":
            menu.append("Reset timer", f"win.card-reset::{card['id']}")
        if card["column"] != "todo":
            menu.append("Move to To Do", f"win.card-move::{card['id']}:todo")
        if card["column"] != "doing":
            menu.append("Move to Doing", f"win.card-move::{card['id']}:doing")
        if card["column"] != "done":
            menu.append("Move to Done", f"win.card-move::{card['id']}:done")
        menu.append("Delete…", f"win.card-delete::{card['id']}")
        more = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=menu,
                              valign=Gtk.Align.START, tooltip_text="Card actions")
        more.add_css_class("flat")
        more.add_css_class("circular")
        top.append(more)
        self.append(top)

        # Rest the pointer on the note's text to see a big copy of it.
        hover = Gtk.EventControllerMotion()
        hover.connect("enter", lambda *_: win.zoom_soon(self))
        hover.connect("leave", lambda *_: win.zoom_hide(self))
        self.title.add_controller(hover)
        press = Gtk.GestureClick(button=0)  # any click hides it, to see the note
        press.connect("pressed", lambda *_: win.zoom_hide(self))
        press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.add_controller(press)

        # Right-click anywhere on the note opens the same menu at the pointer.
        self._menu = menu
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right.connect("pressed", self._on_right_click)
        self.add_controller(right)

        bottom = Gtk.Box(spacing=2)
        self.meta = Gtk.Label(xalign=0, hexpand=True, max_width_chars=1,
                              ellipsize=3)
        self.meta.add_css_class("card-meta")
        # Double-click the time to change the note's estimate.
        bottom.append(InlineEdit(
            self.meta, lambda t: win.set_estimate(self.card_id, t),
            width_chars=6, tooltip="Double-click to change the time", presses=2,
            start_text=lambda: human_duration(
                (win.board.get(self.card_id) or {}).get("estimate", 0))))

        self.play = None
        if card["column"] in ("todo", "doing"):
            self.play = Gtk.Button()
            self.play.add_css_class("flat")
            self.play.add_css_class("circular")
            self.play.connect("clicked", lambda *_: win.toggle(self.card_id))
            bottom.append(self.play)
        if card["column"] == "doing":
            done = Gtk.Button(icon_name="object-select-symbolic",
                              tooltip_text="Mark done")
            done.add_css_class("flat")
            done.add_css_class("circular")
            done.connect("clicked", lambda *_: win.move(self.card_id, "done"))
            bottom.append(done)
        self.append(bottom)

        self.progress = Gtk.ProgressBar()
        seekable(self.progress, lambda f: win.advance_to(self.card_id, f))
        self.progress.set_visible(card["column"] == "doing")
        self.append(self.progress)

        if home == "done":
            self.add_css_class("done")

        # Drag source
        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", self._on_prepare)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        self.refresh(card)

    def set_rank(self, n):
        self.rank.set_label(str(n))

    def set_note_size(self, size):
        self.set_size_request(size, size)
        tier = "big" if size >= 160 else "medium" if size >= 110 else "small"
        for t in ("big", "medium", "small"):
            if t == tier:
                self.add_css_class(f"note-{t}")
            else:
                self.remove_css_class(f"note-{t}")
        self.title.set_lines({"big": 6, "medium": 4, "small": 3}[tier])

    def _on_right_click(self, gesture, n_press, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        # Made per click and unparented on close, so a note that is rebuilt
        # (every render) never leaves a popover behind.
        pop = Gtk.PopoverMenu(menu_model=self._menu, has_arrow=False,
                              halign=Gtk.Align.START)
        pop.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _on_prepare(self, source, x, y):
        self._hot = (x, y)
        return Gdk.ContentProvider.new_for_value(self.card_id)

    def _on_drag_begin(self, source, drag):
        x, y = getattr(self, "_hot", (0, 0))
        source.set_icon(Gtk.WidgetPaintable.new(self), int(x), int(y))
        self.add_css_class("dragging")
        self.win.zoom_hide(self)

    def _on_drag_end(self, source, drag, delete_data):
        self.remove_css_class("dragging")

    def refresh(self, card, now=None):
        elapsed = Board.elapsed(card, now)
        target = Board.target(card)
        running = bool(card.get("running_since"))
        over = elapsed > target

        if running:
            self.add_css_class("running")
        else:
            self.remove_css_class("running")

        est = human_duration(card["estimate"])
        if card.get("extended"):
            est += f" +{human_duration(card['extended'])}"

        done = self.win.board.home(card["column"]) == "done"
        if done:
            short = human_duration(elapsed) if elapsed else est
            text = (f"took {human_duration(elapsed)} · est {est}" if elapsed
                    else f"est {est}")
        elif elapsed or running:
            if over:
                short = "+" + short_clock(elapsed - target)
                text = f"{short} over · est {est}"
            else:
                short = short_clock(target - elapsed)
                text = f"{short} left · est {est}"
        else:
            short = human_duration(card["estimate"])
            text = f"est {est}"
        self.meta.set_label(short)
        self.set_tooltip_text(f"{card['title']}\n{text}")

        if over and not done:
            self.meta.add_css_class("overtime")
            self.progress.add_css_class("overtime")
        else:
            self.meta.remove_css_class("overtime")
            self.progress.remove_css_class("overtime")

        self.progress.set_fraction(min(1.0, elapsed / target) if target else 1.0)

        if self.play:
            if running:
                self.play.set_icon_name("media-playback-pause-symbolic")
                self.play.set_tooltip_text("Pause")
            else:
                self.play.set_icon_name("media-playback-start-symbolic")
                self.play.set_tooltip_text("Start" if card["column"] == "todo"
                                           else "Resume")


# The blue Ubuntu (Yaru) folder, whatever icon theme is in use; the theme's
# own folder icon if Yaru-blue isn't installed.
YARU_BLUE = Path("/usr/share/icons/Yaru-blue/48x48@2x/places")


def folder_picture(name="folder"):
    path = YARU_BLUE / f"{name}.png"
    if path.exists():
        pic = Gtk.Picture.new_for_filename(str(path))
        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        pic.set_can_shrink(True)
        pic.set_size_request(48, 48)
        return pic
    return Gtk.Image(icon_name="folder-open" if name == "folder-open" else "folder",
                     pixel_size=48)


class FolderTile(Gtk.Box):
    """A folder at the bottom of a column. Drop notes on it and they go
    inside (out of sight); click it to open it in its column."""

    def __init__(self, column, folder):
        super().__init__(spacing=10, halign=Gtk.Align.START, margin_top=4)
        self.column = column
        self.fid = folder["id"]
        self.add_css_class("folder-tile")
        self.set_cursor_from_name("pointer")
        self.icon = Gtk.Stack()
        self.icon.add_named(folder_picture("folder"), "closed")
        self.icon.add_named(folder_picture("folder-open"), "open")
        self.append(self.icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                       valign=Gtk.Align.CENTER)
        self.name = Gtk.Label(xalign=0)
        self.name.add_css_class("folder-name")
        self.count = Gtk.Label(xalign=0)
        self.count.add_css_class("dim-label")
        self.count.add_css_class("caption")
        text.append(self.name)
        text.append(self.count)
        self.append(text)

        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("released", lambda *_: column.open_folder(self.fid))
        self.add_controller(click)
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right.connect("pressed", self._on_right_click)
        self.add_controller(right)

        drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop.connect("drop", self._on_drop)
        drop.connect("enter", self._on_enter)
        drop.connect("leave", lambda *_: self._hover(False))
        self.add_controller(drop)

    def _on_right_click(self, gesture, n_press, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        menu = Gio.Menu()
        menu.append("Delete folder…", f"win.delete-folder::{self.fid}")
        pop = Gtk.PopoverMenu(menu_model=menu, has_arrow=False,
                              halign=Gtk.Align.START)
        pop.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _hover(self, on):
        self.icon.set_visible_child_name("open" if on else "closed")
        (self.add_css_class if on else self.remove_css_class)("drop-hover")

    def _on_enter(self, *_):
        self._hover(True)
        return Gdk.DragAction.MOVE

    def _on_drop(self, target, card_id, x, y):
        self._hover(False)
        GLib.idle_add(self.column.win.move, card_id, self.fid)
        return True

    def update(self, name, n):
        self.name.set_label(name)
        self.count.set_label("empty" if not n else f"{n} note{'s' if n != 1 else ''}")
        self.set_tooltip_text(f"Drop notes here to put them in “{name}”; click to open it")


class Column(Gtk.Box):
    def __init__(self, win, col, title):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                         hexpand=True)
        self.win = win
        self.col = col
        self.add_css_class("column")

        head = Gtk.Box(spacing=8, margin_start=4, margin_end=4)
        head.add_css_class("column-head")
        head.set_size_request(-1, 34)
        self.head = head
        dot = Gtk.Box(valign=Gtk.Align.CENTER)
        dot.add_css_class("column-dot")
        dot.add_css_class(f"dot-{col}")
        head.append(dot)
        self.title_label = Gtk.Label(label=title, xalign=0)
        self.title_label.add_css_class("column-title")
        head.append(self.title_label)
        self.title = title
        self.inside = None  # the id of the folder shown in this column, if any
        self.back = Gtk.Button(icon_name="go-previous-symbolic",
                               tooltip_text=f"Back to {title}", visible=False)
        self.back.add_css_class("flat")
        self.back.add_css_class("circular")
        self.back.connect("clicked", lambda *_: self.open_folder(None))
        head.insert_child_after(self.back, dot)
        self.folder_label = Gtk.Label(xalign=0)
        self.folder_label.add_css_class("column-title")
        self.folder_edit = InlineEdit(
            self.folder_label, lambda name: win.rename_folder(self.inside, name),
            tooltip="Double-click to rename the folder", presses=2)
        self.folder_edit.set_visible(False)
        head.insert_child_after(self.folder_edit, self.title_label)
        # A note dropped on the heading goes onto the column itself: the way
        # out of an open folder.
        head_drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        head_drop.connect("drop", self._on_head_drop)
        head_drop.connect("enter", lambda *_: self._head_hover(True) or Gdk.DragAction.MOVE)
        head_drop.connect("leave", lambda *_: self._head_hover(False))
        head.add_controller(head_drop)
        self.summary = Gtk.Label(xalign=1, hexpand=True)
        self.summary.add_css_class("dim-label")
        self.summary.add_css_class("numeric")
        head.append(self.summary)
        if col == "done":
            clear = Gtk.Button(icon_name="edit-clear-all-symbolic",
                               tooltip_text="Clear Done cards from the board "
                                            "(they stay completed in Taskwarrior)")
            clear.add_css_class("flat")
            clear.add_css_class("circular")
            clear.connect("clicked", lambda *_: win.clear_done())
            head.append(clear)
        self.append(head)

        self.list = Gtk.Grid(column_spacing=NOTE_GAP, row_spacing=NOTE_GAP,
                             column_homogeneous=True,
                             halign=Gtk.Align.CENTER,
                             margin_top=6, margin_bottom=12)
        self._cards = []
        self._layout = (NOTE_MAX, 1)  # (note size, notes per row)
        self.empty_text = {"todo": "Add a card above",
                           "doing": "Drag a card here to start its timer",
                           "done": "Drag finished cards here"}[col]
        self.placeholder = Gtk.Label(
            label=self.empty_text,
            wrap=True, justify=Gtk.Justification.CENTER,
            margin_top=24, margin_bottom=24,
        )
        self.placeholder.add_css_class("dim-label")
        # EXTERNAL: the notes never force the column (and window) wider;
        # the column picks a note size that fits its width instead.
        self.scroller = Gtk.ScrolledWindow(
            vexpand=True, hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        self.scroller.set_child(self.list)
        self.append(self.scroller)

        drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

        self.folders = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE,
                                   max_children_per_line=4, row_spacing=4,
                                   column_spacing=4, homogeneous=False)
        self.append(self.folders)

        menu = Gio.Menu()
        menu.append("New folder…", f"win.new-folder::{col}")
        self._menu = menu
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right.connect("pressed", self._on_right_click)
        self.add_controller(right)

    def _on_right_click(self, gesture, n_press, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        pop = Gtk.PopoverMenu(menu_model=self._menu, has_arrow=False,
                              halign=Gtk.Align.START)
        pop.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _head_hover(self, on):
        (self.head.add_css_class if on else self.head.remove_css_class)("drop-hover")

    def _on_head_drop(self, target, card_id, x, y):
        self._head_hover(False)
        GLib.idle_add(self.win.move, card_id, self.col)
        return True

    def set_folders(self, folders, board):
        self.folders.remove_all()
        for f in folders:
            tile = FolderTile(self, f)
            tile.update(f["name"], len(board.column(f["id"])))
            self.folders.append(tile)
        self.folders.set_visible(bool(folders) and not self.inside)

    def _on_drop(self, target, card_id, x, y):
        # Reading order: a note goes before the first note that is in a lower
        # row than the drop point, or in the same row but right of it.
        index = 0
        for child in self._card_children():
            if child.card_id == card_id:
                continue
            ok, rect = child.compute_bounds(self)
            if ok:
                top = rect.origin.y
                bottom = top + rect.size.height
                mid_x = rect.origin.x + rect.size.width / 2
                if y < top or (y <= bottom and x < mid_x):
                    break
            index += 1
        # Rebuild after the drag has finished, not inside the drop handler.
        GLib.idle_add(self.win.move, card_id, self.inside or self.col, index)
        return True

    def open_folder(self, fid):
        """Show a folder's notes in this column, or (None) the column again."""
        self.inside = fid
        self.back.set_visible(bool(fid))
        self.folder_edit.set_visible(bool(fid))
        self.title_label.set_visible(not fid)
        self.win.render()

    def _card_children(self):
        return list(self._cards)

    # ----- adaptive note size -------------------------------------------

    def _pick_layout(self):
        """Biggest notes that let every note in this column show at once.

        Returns (size, per_row), or None before the column has a size.
        """
        width = self.scroller.get_width() - 6
        height = self.scroller.get_height() - 26  # grid margins + tilt overhang
        if width <= 0 or height <= 0:
            return None
        n = max(1, len(self._cards))
        jitter = MAX_SHIFT  # notes reserve room for their random offset
        best = None  # biggest layout where every note is visible
        widest = None  # fallback when even the smallest notes overflow
        for per_row in range(1, min(NOTE_MAX_PER_ROW, n) + 1):
            rows = -(-n // per_row)
            by_width = (width - (per_row - 1) * NOTE_GAP) // per_row - jitter
            by_height = (height - (rows - 1) * NOTE_GAP) // rows - jitter
            if by_width >= NOTE_MIN:
                widest = (min(NOTE_MAX, by_width), per_row)
            size = min(NOTE_MAX, by_width, by_height)
            if size >= NOTE_MIN and (best is None or size > best[0]):
                best = (size, per_row)
        # Nothing fits: smallest notes, as many per row as allowed, and scroll.
        return best or widest or (NOTE_MIN, 1)

    def _place(self):
        while (child := self.list.get_first_child()):
            self.list.remove(child)
        size, per_row = self._layout
        if not self._cards:
            self.list.attach(self.placeholder, 0, 0, 1, 1)
        for i, w in enumerate(self._cards):
            w.set_note_size(size)
            w.set_rank(i + 1)
            self.list.attach(w, i % per_row, i // per_row, 1, 1)

    # GtkBox sizes itself through a layout manager, so a Python
    # do_size_allocate override is never called. The window calls this
    # instead after every layout pass (and on its 1 s tick).
    def check_layout(self):
        """Re-pick the note size if the column's size changed. Returns
        False while the column has no size yet."""
        layout = self._pick_layout()
        if layout is None:
            return False
        if layout != self._layout:
            self._layout = layout
            self._place()
        return True

    def set_cards(self, cards, widgets):
        self._cards = []
        for card in cards:
            w = CardWidget(self.win, card)
            widgets[card["id"]] = w
            self._cards.append(w)
        self._layout = self._pick_layout() or self._layout
        self.placeholder.set_label(
            "This folder is empty. Drop a note on the heading above to take it out"
            if self.inside else self.empty_text)
        self._place()
        total = sum(c["estimate"] for c in cards)
        limit = (self.win.board.wip_limit
                 if self.col == "doing" and not self.inside else 0)
        if limit:
            # WIP limit: "1/2 · 45m", red when over it.
            text = f"{len(cards)}/{limit}"
            if cards:
                text += f" · {human_duration(total)}"
            self.summary.set_tooltip_text(
                f"WIP limit: at most {limit} note{'s' if limit != 1 else ''} in Doing")
        else:
            text = f"{len(cards)} · {human_duration(total)}" if cards else ""
        self.summary.set_label(text)
        over = bool(limit) and len(cards) > limit
        if over:
            self.summary.remove_css_class("dim-label")
            self.summary.add_css_class("wip-over")
        else:
            self.summary.add_css_class("dim-label")
            self.summary.remove_css_class("wip-over")


def _minutes(seconds):
    """Rounded to minutes for the history: '1h 05m', '12m', '<1m'."""
    m = int(round(seconds / 60))
    if seconds and m == 0:
        return "<1m"
    h, m = divmod(m, 60)
    return f"{h}h {m:02}m" if h else f"{m}m"


def _day_name(day):
    today = datetime.date.today()
    if day == today:
        return "Today"
    if day == today - datetime.timedelta(days=1):
        return "Yesterday"
    fmt = "%A %-d %B" if day.year == today.year else "%A %-d %B %Y"
    return day.strftime(fmt)


class HistoryDialog(Adw.Dialog):
    """Completed notes by day, from Taskwarrior and Timewarrior."""

    def __init__(self, win):
        super().__init__(title="History", content_width=520, content_height=640)
        self.view = Adw.ToolbarView()
        self.view.add_top_bar(Adw.HeaderBar())
        spinner = Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                              width_request=32, height_request=32)
        self.view.set_content(spinner)
        self.set_child(self.view)
        win.worker.submit(self._load)  # after any queued Taskwarrior writes

    def _load(self):
        try:
            notes = history.load()
        except Exception as e:
            GLib.idle_add(self._show_error, str(e))
            return
        GLib.idle_add(self._fill, notes)

    def _show_error(self, text):
        self.view.set_content(Adw.StatusPage(
            icon_name="dialog-warning-symbolic", title="Couldn't load history",
            description=GLib.markup_escape_text(text)))
        return False

    def _fill(self, notes):
        if not notes:
            self.view.set_content(Adw.StatusPage(
                icon_name="document-open-recent-symbolic", title="Nothing finished yet",
                description="Notes you move to Done show up here, by day."))
            return False
        page = Adw.PreferencesPage()
        total = sum(n["tracked"] for n in notes)
        summary = Adw.PreferencesGroup(
            description=f"{len(notes)} notes finished · {_minutes(total)} tracked in all")
        page.add(summary)
        for day, items in history.by_day(notes):
            tracked = sum(n["tracked"] for n in items)
            group = Adw.PreferencesGroup(
                title=_day_name(day),
                description=f"{len(items)} done · {_minutes(tracked)} tracked")
            for n in items:
                sub = n["done"].strftime("%H:%M")
                if n["estimate"]:
                    sub += f" · estimate {_minutes(n['estimate'])}"
                row = Adw.ActionRow(title=n["title"], subtitle=sub, use_markup=False)
                row.set_title_lines(2)
                time_label = Gtk.Label(label=_minutes(n["tracked"]) if n["tracked"] else "–")
                time_label.add_css_class("numeric")
                if n["estimate"] and n["tracked"] > n["estimate"] * 1.25:
                    time_label.add_css_class("warning")  # well over the estimate
                row.add_suffix(time_label)
                group.add(row)
            page.add(group)
        self.view.set_content(page)
        return False


# Shown in the top panel (in red) whenever nothing is running.
NUDGE_TEXT = "All tasks stopped. Start a task."


def nudge_for(card):
    return NUDGE_TEXT


class NowPanel(Gtk.Box):
    """The big 'what am I doing right now' strip above the board."""

    def __init__(self, win):
        super().__init__(spacing=16)
        self.win = win
        self.add_css_class("now")

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                       valign=Gtk.Align.CENTER, spacing=4)
        self.caption = Gtk.Label(xalign=0)
        self.caption.add_css_class("caption-heading")
        self.caption.add_css_class("dim-label")
        self.title = Gtk.Label(xalign=0, wrap=True)
        self.title.add_css_class("title-3")
        self.progress = Gtk.ProgressBar(margin_top=4)
        seekable(self.progress, lambda f: self.card_id and win.advance_to(self.card_id, f))
        self.nudge = Gtk.Label(xalign=0, wrap=True)
        self.nudge.add_css_class("now-nudge")
        text.append(self.caption)
        text.append(self.title)
        text.append(self.nudge)
        text.append(self.progress)
        self.append(text)

        self.clock = Gtk.Label(valign=Gtk.Align.CENTER)
        self.clock.add_css_class("now-clock")
        self.clock.add_css_class("numeric")
        self.append(self.clock)

        buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        self.play = Gtk.Button()
        self.play.add_css_class("circular")
        self.play.add_css_class("suggested-action")
        self.play.add_css_class("now-play")
        self.play.connect("clicked", lambda *_: self._act("toggle"))
        self.reset = Gtk.Button(icon_name="view-refresh-symbolic",
                                tooltip_text="Reset timer to the full estimate")
        self.reset.add_css_class("circular")
        self.reset.connect("clicked", lambda *_: self._act("reset"))
        self.extend = Gtk.Button(label="+5 min",
                                 tooltip_text="Give this card 5 more minutes")
        self.extend.add_css_class("pill")
        self.extend.connect("clicked", lambda *_: self._act("extend"))
        self.done = Gtk.Button(icon_name="object-select-symbolic",
                               tooltip_text="Mark done")
        self.done.add_css_class("circular")
        self.done.connect("clicked", lambda *_: self._act("done"))
        self.stop_alarm = Gtk.Button(tooltip_text="Stop the alarm (Esc)")
        self.stop_alarm.set_child(Adw.ButtonContent(icon_name="alarm-symbolic",
                                                    label="Stop alarm"))
        self.stop_alarm.add_css_class("pill")
        self.stop_alarm.add_css_class("destructive-action")
        self.stop_alarm.add_css_class("alarm-stop")
        self.stop_alarm.set_visible(False)
        self.stop_alarm.connect("clicked", lambda *_: self.win.stop_alarm())
        for b in (self.stop_alarm, self.play, self.reset, self.extend, self.done):
            buttons.append(b)
        self.append(buttons)

        self.card_id = None

    def _act(self, what):
        if not self.card_id:
            nxt = self.win.board.column("todo")
            if what == "toggle" and nxt:
                self.win.toggle(nxt[0]["id"])
            return
        if what == "toggle":
            self.win.toggle(self.card_id)
        elif what == "reset":
            self.win.reset_timer(self.card_id)
        elif what == "extend":
            self.win.extend(self.card_id)
        elif what == "done":
            self.win.move(self.card_id, "done")

    def refresh(self, board, now=None):
        card = self.win.current_card()
        self.card_id = card["id"] if card else None
        self.stop_alarm.set_visible(self.win.alarm.ringing)

        running = bool(card and card.get("running_since"))
        if running:
            self.remove_css_class("waiting")
            self.nudge.set_visible(False)
        else:
            # Nothing is running: invite a start (the ▶ button pulses).
            nxt = card or next(iter(board.column("todo")), None)
            if nxt:
                self.add_css_class("waiting")
            else:
                self.remove_css_class("waiting")
            self.nudge.set_visible(bool(nxt))
            if nxt:
                self.nudge.set_label(nudge_for(nxt))

        if not card:
            self.add_css_class("idle")
            nxt = board.column("todo")
            self.caption.set_label("NOTHING RUNNING")
            if nxt:
                self.title.set_label(f"Up next: {nxt[0]['title']}")
                self.play.set_sensitive(True)
                self.play.set_tooltip_text("Start the next note")
            else:
                self.title.set_label("Add a note to get going")
                self.play.set_sensitive(False)
            self.play.set_icon_name("media-playback-start-symbolic")
            self.clock.set_label("")
            self.progress.set_visible(False)
            self.reset.set_visible(False)
            self.extend.set_visible(False)
            self.done.set_visible(False)
            return

        self.remove_css_class("idle")
        elapsed = Board.elapsed(card, now)
        target = Board.target(card)
        over = elapsed > target

        if running:
            caption = "NOW"
        elif elapsed > 0:
            caption = "PAUSED · NOTHING RUNNING"
        else:
            caption = "READY TO START · NOTHING RUNNING"
        self.caption.set_label(caption)
        self.title.set_label(card["title"])
        self.play.set_sensitive(True)
        self.play.set_icon_name("media-playback-pause-symbolic" if running
                                else "media-playback-start-symbolic")
        self.play.set_tooltip_text("Pause" if running else
                                   "Resume" if elapsed > 0 else "Start")
        if over:
            self.clock.set_label("+" + format_seconds(int(elapsed - target)))
            self.clock.add_css_class("overtime")
            self.progress.add_css_class("overtime")
        else:
            self.clock.set_label(format_seconds(int(target - elapsed)))
            self.clock.remove_css_class("overtime")
            self.progress.remove_css_class("overtime")
        self.progress.set_visible(True)
        self.progress.set_fraction(min(1.0, elapsed / target) if target else 1.0)
        self.reset.set_visible(True)
        self.extend.set_visible(True)
        self.done.set_visible(True)


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------

class BoardWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Kanban")
        self.set_default_size(1000, 680)
        self.set_size_request(600, 420)

        self.board = Board(STATE_PATH)
        self.worker = Worker(self.show_error)
        self.widgets = {}
        self._last_save = time.time()
        self.alarm = notify.Alarm()
        self.alarm_card = None  # id of the note whose alarm is ringing

        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()

        menu = Gio.Menu()
        menu.append("Import tasks.txt…", "win.import-file")
        menu.append("Pull +today tasks from Taskwarrior", "win.pull-today")
        menu.append("Clear Done column", "win.clear-done")
        menu.append("History", "win.history")
        menu.append("Doing limit (WIP)…", "win.wip-limit")
        menu.append("Clear all notes…", "win.clear-all")
        menu.append("Open board file location", "win.open-folder")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic",
                                       menu_model=menu, tooltip_text="Menu"))
        clear_all = Gtk.Button(icon_name="user-trash-symbolic",
                               tooltip_text="Clear all notes…",
                               action_name="win.clear-all")
        self.sound_btn = Gtk.ToggleButton(active=self.board.sound)
        self._show_sound_state()
        self.sound_btn.connect("toggled", self._on_sound_toggled)
        header.pack_end(self.sound_btn)
        header.pack_end(clear_all)
        header.pack_end(Gtk.Button(icon_name="document-open-recent-symbolic",
                                   tooltip_text="History of finished notes (Ctrl+H)",
                                   action_name="win.history"))
        view.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=6, margin_bottom=12,
                       margin_start=12, margin_end=12)

        self.now = NowPanel(self)
        body.append(self.now)

        add_row = Gtk.Box(spacing=6)
        self.entry = Gtk.Entry(
            hexpand=True,
            placeholder_text="30min | Write documentation   (no estimate = 30min)",
        )
        self.entry.connect("activate", lambda *_: self.add_from_entry())
        add_btn = Gtk.Button(label="Add", tooltip_text="Add card to To Do")
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", lambda *_: self.add_from_entry())
        add_row.append(self.entry)
        add_row.append(add_btn)
        body.append(add_row)

        cols = Gtk.Box(spacing=12, homogeneous=True, vexpand=True)
        self.columns = {}
        for key, title in COLUMNS:
            c = Column(self, key, title)
            self.columns[key] = c
            cols.append(c)
        body.append(cols)

        # The hover zoom sits on top of everything and never takes the mouse,
        # so the note under it still gets clicks, drags and hover.
        self.zoom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, can_target=False,
                            halign=Gtk.Align.START, valign=Gtk.Align.START,
                            visible=False)
        self.zoom.add_css_class("note-zoom")
        self.zoom_label = Gtk.Label(wrap=True, wrap_mode=2, xalign=0, yalign=0,
                                    max_width_chars=1, valign=Gtk.Align.START)
        self.zoom.append(self.zoom_label)
        self._zoom_for = None  # the note the zoom is (about to be) showing
        self._zoom_wait = None
        overlay = Gtk.Overlay(child=body)
        overlay.add_overlay(self.zoom)
        self._overlay = overlay
        view.set_content(overlay)
        self.toasts.set_child(view)
        self.set_content(self.toasts)

        self._install_actions()
        self.connect("close-request", self._on_close)

        # Countdown + a few words of the note in the GNOME top bar.
        self.topbar = None
        try:
            self.topbar = topbar.TopBarTimer(app.get_dbus_connection(), {
                "show": self._show_from_topbar,
                "toggle": lambda: self.now._act("toggle"),
                "extend": lambda: self.now._act("extend"),
                "reset": lambda: self.now._act("reset"),
                "done": lambda: self.now._act("done"),
                "stop-alarm": self.stop_alarm,
            }, app_id=APP_ID)
        except Exception as e:  # no session bus, etc.: the board still works
            print(f"dayflow: no top-bar timer: {e}", file=sys.stderr)

        self.render()
        self._last_tick = time.time()
        GLib.timeout_add(1000, self._tick)
        GLib.idle_add(self._pause_left_running)
        self._watch_sleep()
        # Re-pick note sizes right after every layout pass (first show,
        # resizes, maximize); it's only arithmetic unless a size changed.
        self.connect("realize", lambda *_: self.get_frame_clock().connect(
            "layout", lambda *_: self._check_layouts()))

    # ----- actions -------------------------------------------------------

    def _install_actions(self):
        def add(name, cb, param=None):
            a = Gio.SimpleAction.new(name, GLib.VariantType.new(param) if param else None)
            a.connect("activate", cb)
            self.add_action(a)
            return a

        add("card-edit", lambda a, p: self.edit_dialog(p.get_string()), "s")
        add("card-reset", lambda a, p: self.reset_timer(p.get_string()), "s")
        add("card-retime", lambda a, p: self.retime_dialog(p.get_string()), "s")
        add("card-delete", lambda a, p: self.delete_dialog(p.get_string()), "s")
        add("card-move", lambda a, p: self.move(*p.get_string().split(":")), "s")
        add("new-folder", lambda a, p: self.new_folder_dialog(p.get_string()), "s")
        add("delete-folder", lambda a, p: self.delete_folder_dialog(p.get_string()), "s")
        add("import-file", lambda *_: self.import_dialog())
        add("pull-today", lambda *_: self.pull_today())
        add("clear-done", lambda *_: self.clear_done())
        add("clear-all", lambda *_: self.clear_all_dialog())
        add("history", lambda *_: HistoryDialog(self).present(self))
        add("wip-limit", lambda *_: self.wip_dialog())
        self.get_application().set_accels_for_action("win.history", ["<Ctrl>h"])
        # Disabled unless ringing, so Esc still closes dialogs normally.
        self._stop_action = add("stop-alarm", lambda *_: self.stop_alarm())
        self._stop_action.set_enabled(False)
        self.get_application().set_accels_for_action("win.stop-alarm", ["Escape"])
        add("open-folder", lambda *_: Gtk.FileLauncher.new(
            Gio.File.new_for_path(str(STATE_PATH.parent))).launch(self, None, None))

    # ----- rendering -----------------------------------------------------

    def _show_from_topbar(self, token=None):
        if token:
            self.set_startup_id(token)  # lets Wayland raise the window
        self.present()

    def _update_topbar(self, now=None):
        if not self.topbar:
            return
        card = self.current_card()
        if card is None:
            nxt = self.board.column("todo")
            self.topbar.update(None, ("Start next", bool(nxt), False, False))
            return
        running = bool(card.get("running_since"))
        elapsed = Board.elapsed(card, now)
        target = Board.target(card)
        clock = ("+" + short_clock(elapsed - target) if elapsed > target
                 else short_clock(target - elapsed))
        ringing = self.alarm.ringing
        if running or ringing or elapsed > 0:
            mark = "⏰" if ringing else "▶" if running else "⏸"
            label = f"{mark} {clock}  {topbar.short_title(card['title'])}"
        else:
            label = f"☐ Ready: {topbar.short_title(card['title'])}"
        toggle = "Pause" if running else "Resume" if elapsed > 0 else "Start"
        self.topbar.update(label, (toggle, True, True, ringing))

    def render(self):
        self.zoom_hide()  # its note is about to be rebuilt
        self.widgets = {}
        for key, column in self.columns.items():
            folder = self.board.folder(column.inside)
            if column.inside and (folder is None or folder["column"] != key):
                column.open_folder(None)  # it went away (board edited elsewhere)
                return
            column.set_cards(self.board.column(column.inside or key), self.widgets)
            column.set_folders(self.board.folders_in(key), self.board)
            if folder:
                column.folder_label.set_label(folder["name"])
        self.now.refresh(self.board)
        running = self.board.running()
        self.set_title(f"▶ {running['title']} — Kanban" if running
                       else "Kanban")
        self._update_topbar()

    def _pause_left_running(self):
        """A note still 'running' from a board that died without pausing it
        (crash, power cut): pause it as of that board's last save."""
        for card, stopped_at in pause_stale(self.board):
            self.worker.submit(tracker.stop_tracking_at, card["title"], stopped_at)
            when = time.strftime("%H:%M on %a %-d %b", time.localtime(stopped_at))
            self.toast(f"Paused “{card['title']}”: the board stopped at {when} "
                       "without pausing it", timeout=10)
        self._commit()
        return False

    def pause_now(self):
        """Pause the running note and save, right away (no worker thread):
        for logout, shutdown and termination signals."""
        self.stop_alarm()
        card = self.board.running()
        if card:
            self._pause(card, stop_timew=False)
            try:
                tracker.stop_tracking()
            except Exception as e:
                print(f"dayflow: couldn't stop Timewarrior: {e}", file=sys.stderr)
        self.save()

    # ----- computer sleep ----------------------------------------------

    def _watch_sleep(self):
        """Pause the running note when the computer goes to sleep. logind
        sends PrepareForSleep(true) first; a "delay" inhibitor lock makes it
        wait (a few seconds at most) until the note is paused and saved."""
        self._sleep_fd = None
        try:
            self._logind = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None,
                "org.freedesktop.login1", "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager", None)
        except GLib.Error as e:  # no logind: the tick's catch-up still pauses
            print(f"dayflow: can't watch for sleep: {e.message}", file=sys.stderr)
            self._logind = None
            return
        self._logind.connect("g-signal", self._on_logind_signal)
        self._take_sleep_lock()

    def _take_sleep_lock(self):
        try:
            _, fds = self._logind.call_with_unix_fd_list_sync(
                "Inhibit", GLib.Variant("(ssss)", (
                    "sleep", "Kanban", "Pause the running timer", "delay")),
                Gio.DBusCallFlags.NONE, -1, None, None)
            self._sleep_fd = fds.steal_fds()[0]
        except GLib.Error as e:
            print(f"dayflow: no sleep lock: {e.message}", file=sys.stderr)

    def _release_sleep_lock(self):
        if self._sleep_fd is not None:
            os.close(self._sleep_fd)
            self._sleep_fd = None

    def _on_logind_signal(self, proxy, sender, signal, params):
        if signal != "PrepareForSleep":
            return
        if params.unpack()[0]:  # going to sleep
            card = self.board.running()
            self.pause_now()
            if card:
                self.render()
                self.toast(f"Paused “{card['title']}”: the computer went to sleep",
                           timeout=10)
            self._release_sleep_lock()
        else:  # woke up
            self._last_tick = time.time()
            self._take_sleep_lock()

    def _caught_up_after_sleep(self, now):
        """If the 1 s tick stopped for a while (the computer slept without
        the signal reaching us), pause the running note as of the last tick."""
        last, self._last_tick = self._last_tick, now
        card = self.board.running()
        if not card or now - last < 60:
            return
        card["spent"] = card.get("spent", 0.0) + max(0.0, last - card["running_since"])
        card["running_since"] = None
        self.worker.submit(tracker.stop_tracking_at, card["title"], last)
        self.stop_alarm()
        self._commit()
        when = time.strftime("%H:%M", time.localtime(last))
        self.toast(f"Paused “{card['title']}” at {when}: the computer was asleep",
                   timeout=10)

    def _check_layouts(self):
        ok = True
        for column in self.columns.values():
            ok = column.check_layout() and ok
        return ok

    def _tick(self):
        now = time.time()
        self._caught_up_after_sleep(now)
        self._check_layouts()
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self._ticks % 2 == 0 and self.board.changed_on_disk():
            # dayflow-edit (or another tool) rewrote the board file.
            self.board.load()
            self.sound_btn.set_active(self.board.sound)
            self.render()
            self.toast("Board updated from dayflow-edit")
        card = self.board.running()
        if self.alarm.ringing and not (
                card and card["id"] == self.alarm_card
                and Board.elapsed(card, now) >= Board.target(card)):
            self.stop_alarm()  # paused, finished or re-estimated elsewhere
        if card:
            w = self.widgets.get(card["id"])
            if w:
                w.refresh(card, now)
            if not card.get("alerted") and Board.elapsed(card, now) >= Board.target(card):
                card["alerted"] = True
                self._alert_time_up(card)
                self.save()
            if now - self._last_save > 15:
                self.save()
        self._maybe_nudge(card, now)
        self.now.refresh(self.board, now)
        self._update_topbar(now)
        return True

    NUDGE_AFTER = 10 * 60   # first reminder after this long with nothing running
    NUDGE_EVERY = 30 * 60   # and then at most this often

    def _maybe_nudge(self, running, now):
        if running:
            self._idle_since = None
            self._last_nudge = None
            return
        if getattr(self, "_idle_since", None) is None:
            self._idle_since = now
            return
        target = self.current_card() or next(iter(self.board.column("todo")), None)
        if target is None or now - self._idle_since < self.NUDGE_AFTER:
            return
        last = getattr(self, "_last_nudge", None)
        if last is not None and now - last < self.NUDGE_EVERY:
            return
        self._last_nudge = now
        msg = f"Ready when you are: {target['title']}\n\n{nudge_for(target)}"
        threading.Thread(target=notify.send_notification,
                         args=("Nothing running", msg),
                         kwargs={"urgency": "low", "timeout": 8000},
                         daemon=True).start()

    def _alert_time_up(self, card):
        nxt = self.board.column("todo")
        msg = f"{card['title']} reached its {human_duration(Board.target(card))} estimate."
        msg += f"\n\n→ Next: {nxt[0]['title']}" if nxt else "\n\nNothing left in To Do."
        threading.Thread(target=_send_alert, args=("Time's up", msg, self.board.sound),
                         daemon=True).start()
        if not self.board.sound:
            self.present()
            return
        self.alarm_card = card["id"]
        self.alarm.start()
        self._stop_action.set_enabled(True)
        self.now.stop_alarm.set_visible(True)
        self.present()  # bring the board forward so the Stop button is at hand

    def _show_sound_state(self):
        on = self.sound_btn.get_active()
        self.sound_btn.set_icon_name("audio-volume-high-symbolic" if on
                                     else "audio-volume-muted-symbolic")
        self.sound_btn.set_tooltip_text("Sound on (click to mute)" if on
                                        else "Sound off (click to unmute)")

    def _on_sound_toggled(self, btn):
        self.board.sound = btn.get_active()
        self._show_sound_state()
        if not self.board.sound:
            self.stop_alarm()
        self.save()

    # ----- hover zoom ----------------------------------------------------

    ZOOM_DELAY = 1000  # ms of resting on a note's text before the big note shows

    def zoom_soon(self, w):
        self.zoom_hide()
        self._zoom_for = w
        self._zoom_wait = GLib.timeout_add(self.ZOOM_DELAY, self._zoom_show)

    def zoom_hide(self, w=None):
        if w is not None and w is not self._zoom_for:
            return  # leaving a note that isn't the zoomed one
        if self._zoom_wait:
            GLib.source_remove(self._zoom_wait)
            self._zoom_wait = None
        self._zoom_for = None
        self.zoom.set_visible(False)

    def _zoom_show(self):
        self._zoom_wait = None
        w = self._zoom_for
        card = self.board.get(w.card_id) if w else None
        if card is None or not w.get_mapped() or w.has_css_class("dragging"):
            return False
        for col in ("todo", "doing", "done"):
            self.zoom.remove_css_class(f"col-{col}")
        self.zoom.add_css_class(f"col-{self.board.home(card['column'])}")
        self.zoom_label.set_label(card["title"])
        size = int(NOTE_MAX * 1.25)
        self.zoom_label.set_size_request(size - 32, -1)
        self.zoom.set_size_request(size, size)
        # Centre it on the note, kept inside the window.
        ok, pt = w.compute_point(self._overlay, Graphene.Point().init(0, 0))
        if not ok:
            return False
        _, nat = self.zoom.get_preferred_size()
        width, height = max(size, nat.width), max(size, nat.height)
        x = pt.x + (w.get_width() - width) / 2
        y = pt.y + (w.get_height() - height) / 2
        x = min(max(4, x), self._overlay.get_width() - width - 4)
        y = min(max(4, y), self._overlay.get_height() - height - 4)
        self.zoom.set_margin_start(int(max(0, x)))
        self.zoom.set_margin_top(int(max(0, y)))
        self.zoom.set_visible(True)
        return False

    def stop_alarm(self):
        """Silence the time's-up alarm (the note keeps counting overtime)."""
        self.alarm.stop()
        self.alarm_card = None
        self._stop_action.set_enabled(False)
        self.now.stop_alarm.set_visible(False)

    def save(self):
        try:
            self.board.save()
            self._last_save = time.time()
        except OSError as e:
            self.show_error(f"Could not save board: {e}")

    def show_error(self, text):
        print(f"dayflow: {text}", file=sys.stderr)
        self.toast(text.splitlines()[0][:160] if text else "Error")
        return False

    def toast_action(self, text, label, callback, timeout=6):
        toast = Adw.Toast(title=GLib.markup_escape_text(text), timeout=timeout,
                          button_label=label)
        toast.connect("button-clicked", lambda *_: callback())
        self.toasts.add_toast(toast)

    def toast(self, text, timeout=4):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text),
                                        timeout=timeout))

    # ----- timer / tracking ---------------------------------------------

    def _pause(self, card, stop_timew=True):
        if not card.get("running_since"):
            return
        card["spent"] = Board.elapsed(card)
        card["running_since"] = None
        if stop_timew:
            self.worker.submit(tracker.stop_tracking)

    def current_card(self):
        """The note the Now panel and top bar show: the running one, else the
        one that ran last (if still in Doing), else the first in Doing."""
        card = self.board.running()
        if card:
            self._last_card_id = card["id"]
            return card
        last = self.board.get(getattr(self, "_last_card_id", None))
        if last and last["column"] == "doing":
            return last
        return next(iter(self.board.column("doing")), None)

    def _start(self, card):
        self._last_card_id = card["id"]
        current = self.board.running()
        if current is card:
            return
        if current:
            self._pause(current, stop_timew=False)  # timew start replaces it
        card["running_since"] = time.time()
        if Board.elapsed(card) < Board.target(card):
            card["alerted"] = False
        self.worker.submit(tracker.start_tracking, card["title"], TIMEW_TAG)

    def toggle(self, card_id, force=False):
        card = self.board.get(card_id)
        if not card:
            return
        if not card.get("running_since") and not force and self._over_wip(
                card, lambda: self.toggle(card_id, force=True), "Start anyway"):
            return
        if card_id == self.alarm_card:
            self.stop_alarm()
        if card.get("running_since"):
            self._pause(card)
            self._commit()
        else:
            if card["column"] != "doing":
                self.move(card_id, "doing", force=True)
            self._start(card)
            self._commit()

    def reset_timer(self, card_id):
        """Start the note's countdown over at its full estimate.

        A running timer keeps running from zero; a paused one stays paused.
        Time already tracked in Timewarrior is kept.
        """
        if card_id == self.alarm_card:
            self.stop_alarm()
        card = self.board.get(card_id)
        if not card:
            return
        card["spent"] = 0.0
        card["extended"] = 0
        card["alerted"] = False
        if card.get("running_since"):
            card["running_since"] = time.time()
        self._commit()

    def advance_to(self, card_id, fraction):
        """Move the note's timer forward to `fraction` of its estimate, for
        time worked but not recorded. Never moves it back."""
        card = self.board.get(card_id)
        if not card:
            return
        now = time.time()
        elapsed = Board.elapsed(card, now)
        new = fraction * Board.target(card)
        added = new - elapsed
        if added < 1:
            self.toast("Click further along the bar to add time")
            return
        card["spent"] = card.get("spent", 0.0) + added
        if new >= Board.target(card):
            card["alerted"] = True  # set by hand: no time's-up alarm for it
        # Timewarrior: the missed time ends where the open timer (this note's
        # or another's) started, or now if nothing is running.
        running = self.board.running()
        end = (running or {}).get("running_since") or now
        title = card["title"]

        def record():
            if not tracker.add_interval(title, end - added, end, TIMEW_TAG):
                GLib.idle_add(self.toast, "Timer moved forward; not added to "
                              "Timewarrior (it overlaps other tracked time)")

        self.worker.submit(record)
        self._commit()
        self.toast(f"Added {human_duration(int(added))} to {title}")

    def extend(self, card_id):
        if card_id == self.alarm_card:
            self.stop_alarm()
        card = self.board.get(card_id)
        if not card:
            return
        card["extended"] = card.get("extended", 0) + EXTEND_STEP
        if Board.elapsed(card) < Board.target(card):
            card["alerted"] = False
        self._commit()

    def _over_wip(self, card, retry, label):
        """If `card` would push Doing past its WIP limit, say so (with a
        button to do it anyway, which calls `retry`) and return True."""
        if card["column"] == "doing" or not self.board.doing_full():
            return False
        n = self.board.wip_limit
        self.toast_action(f"Doing is full ({n}/{n}). Finish one or move it back first.",
                          label, retry)
        return True

    def move(self, card_id, col, index=None, force=False):
        card = self.board.get(card_id)
        if not card or (col not in self.columns and not self.board.folder(col)):
            return False
        if col == "doing" and not force and self._over_wip(
                card, lambda: self.move(card_id, col, index, force=True), "Add anyway"):
            self.render()  # put a dragged note back where it was
            return False
        if card_id == self.alarm_card:
            self.stop_alarm()
        old = card["column"]
        doing_was_empty = not [c for c in self.board.column("doing") if c is not card]
        self.board.place(card, col, index)
        card.update(random_pose())  # every move lands at a new little angle

        if col != old:
            if col != "doing":
                self._pause(card)
            elif doing_was_empty:
                self._start(card)  # the only note in Doing starts at once
            # Into a Doing that already has notes, it's only parked; ▶ starts it.

            was_done = self.board.home(old) == "done"
            now_done = self.board.home(col) == "done"
            if now_done and not was_done:
                card["done_at"] = time.time()
                self.worker.submit(self._tw, tasks.mark_done, card)
                nxt = self.board.column("todo")
                if nxt and not self.board.running():
                    self.toast(f"Done: {card['title']} · next up: {nxt[0]['title']}")
            elif was_done and not now_done:
                card["done_at"] = None
                self.worker.submit(self._tw, tasks.mark_pending, card)

        self._commit()
        return False  # also used as a GLib.idle_add callback

    def _commit(self):
        self.save()
        self.render()

    @staticmethod
    def _tw(fn, card, *args):
        """Run a Taskwarrior call for a card once its task UUID exists."""
        if card.get("uuid"):
            fn(card["uuid"], *args)

    # ----- adding / editing ---------------------------------------------

    def _parse_entry(self, text):
        text = text.strip()
        if not text:
            raise ValueError("type a card title")
        if "|" in text:
            return parse_line(text)
        return DEFAULT_ESTIMATE, text

    def add_from_entry(self):
        try:
            seconds, title = self._parse_entry(self.entry.get_text())
        except ValueError as e:
            self.toast(f"Couldn't add card: {e}")
            return
        self.entry.set_text("")
        self.add_cards([(seconds, title)])

    def add_cards(self, items):
        for seconds, title in items:
            card = new_card(title, seconds)
            self.board.cards.append(card)
            self.board.place(card, "todo", None)
            self.worker.submit(self._create_task, card)
        self._commit()

    def _create_task(self, card):
        # Runs on the worker thread. Setting the uuid here (not via idle_add)
        # means later queued jobs for this card already see it.
        card["uuid"] = tasks.add_task(card["title"], to_iso_duration(card["estimate"]))
        if self.board.home(card["column"]) == "done":
            tasks.mark_done(card["uuid"])
        GLib.idle_add(self.save)

    def set_estimate(self, card_id, text):
        card = self.board.get(card_id)
        if not card:
            return
        try:
            seconds = parse_estimate(text)
        except ValueError:
            self.toast(f"Not a time: {text} (try 45m, 1h or 1h30)")
            return
        if seconds <= 0 or seconds == card["estimate"]:
            return
        card["estimate"] = seconds
        if Board.elapsed(card) < Board.target(card):
            card["alerted"] = False
            if card_id == self.alarm_card:
                self.stop_alarm()
        self.worker.submit(self._tw, tasks.modify_task, card, card["title"],
                           to_iso_duration(seconds))
        self._commit()

    def edit_dialog(self, card_id):
        card = self.board.get(card_id)
        if not card:
            return
        entry = Gtk.Entry(text=f"{human_duration(card['estimate'])} | {card['title']}",
                          activates_default=True)
        dlg = Adw.AlertDialog(heading="Edit card",
                              body="Format: estimate | title")
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("save", "Save")
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("save")

        def on_response(d, response):
            if response != "save":
                return
            try:
                seconds, title = self._parse_entry(entry.get_text())
            except ValueError as e:
                self.toast(f"Not saved: {e}")
                return
            card["title"], card["estimate"] = title, seconds
            if Board.elapsed(card) < Board.target(card):
                card["alerted"] = False
            self.worker.submit(self._tw, tasks.modify_task, card, title,
                               to_iso_duration(seconds))
            self._commit()

        dlg.connect("response", on_response)
        dlg.present(self)

    def wip_dialog(self):
        spin = Gtk.SpinButton.new_with_range(0, 9, 1)
        spin.set_value(self.board.wip_limit)
        spin.set_halign(Gtk.Align.CENTER)
        dlg = Adw.AlertDialog(
            heading="Doing limit",
            body="The most notes allowed in Doing at once (its WIP limit). "
                 "0 means no limit.")
        dlg.set_extra_child(spin)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("save", "Save")
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("save")
        dlg.set_close_response("cancel")

        def on_response(d, response):
            if response == "save":
                self.board.wip_limit = int(spin.get_value())
                self._commit()

        dlg.connect("response", on_response)
        dlg.present(self)

    def set_rank(self, card_id, text):
        """Move a note to position `text` (1 = first) in its own column."""
        card = self.board.get(card_id)
        if not card:
            return
        try:
            n = int(text)
        except ValueError:
            self.toast(f"“{text}” isn't a number")
            self.render()
            return
        count = len(self.board.column(card["column"]))
        n = max(1, min(n, count))
        self.move(card_id, card["column"], n - 1)

    def rename_folder(self, fid, name):
        folder = self.board.folder(fid)
        name = " ".join(name.split())
        if folder and name and name != folder["name"]:
            folder["name"] = name
            self._commit()

    def new_folder_dialog(self, col):
        title = dict(COLUMNS)[col]
        entry = Gtk.Entry(placeholder_text="Folder name", activates_default=True)
        d = Adw.AlertDialog(heading="New folder", body=f"At the bottom of {title}.")
        d.set_extra_child(entry)
        d.add_response("cancel", "Cancel")
        d.add_response("create", "Create")
        d.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)
        d.set_default_response("create")
        d.set_close_response("cancel")

        def on_response(d, response):
            name = " ".join(entry.get_text().split())
            if response == "create":
                self.new_folder(col, name or "New folder")
        d.connect("response", on_response)
        d.present(self)

    def new_folder(self, col, name):
        self.board.add_folder(name, col)
        self._commit()

    def delete_folder_dialog(self, fid):
        folder = self.board.folder(fid)
        if not folder:
            return
        n = len(self.board.column(fid))
        if not n:
            self.delete_folder(fid)
            return
        title = dict(COLUMNS)[folder["column"]]
        d = Adw.AlertDialog(
            heading=f"Delete “{folder['name']}”?",
            body=(f"Its note goes back to {title}." if n == 1 else
                  f"Its {n} notes go back to {title}.")
                 + " Only the folder is deleted.")
        d.add_response("cancel", "Cancel")
        d.add_response("delete", "Delete folder")
        d.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        d.set_default_response("cancel")
        d.set_close_response("cancel")
        d.connect("response", lambda d, r: r == "delete" and self.delete_folder(fid))
        d.present(self)

    def delete_folder(self, fid):
        """Remove a folder; its notes go onto its column, after the others."""
        folder = self.board.folder(fid)
        if not folder:
            return
        for card in self.board.column(fid):
            self.board.place(card, folder["column"], None)
        self.board.folders.remove(folder)
        self.toast(f"Deleted folder “{folder['name']}”")
        self._commit()

    def rename(self, card_id, title):
        card = self.board.get(card_id)
        title = " ".join(title.split())
        if not card or not title or title == card["title"]:
            return
        old = card["title"]
        card["title"] = title
        self.worker.submit(self._tw, tasks.modify_task, card, title, None)
        if card.get("running_since"):
            self.worker.submit(tracker.retitle_active, old, title, TIMEW_TAG)
        self._commit()

    def retime_dialog(self, card_id):
        """Ask for a new time, then start the note over from zero with it."""
        card = self.board.get(card_id)
        if not card:
            return
        entry = Gtk.Entry(text=human_duration(card["estimate"]),
                          activates_default=True)
        dlg = Adw.AlertDialog(
            heading="Change time and restart",
            body=f"“{card['title']}” starts over from zero with this time "
                 "(e.g. 30min, 1h, 1h30, 90).")
        dlg.set_extra_child(entry)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("restart", "Restart")
        dlg.set_response_appearance("restart", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_default_response("restart")
        dlg.set_close_response("cancel")

        def on_response(d, response):
            if response != "restart":
                return
            try:
                seconds = parse_estimate(entry.get_text())
            except ValueError as e:
                self.toast(f"Not restarted: {e}")
                return
            self.retime(card_id, seconds)

        dlg.connect("response", on_response)
        dlg.present(self)
        entry.grab_focus()

    def retime(self, card_id, seconds, force=False):
        """Set a note's time and run it from zero (moving it to Doing)."""
        card = self.board.get(card_id)
        if not card or seconds <= 0:
            return
        if not force and self._over_wip(
                card, lambda: self.retime(card_id, seconds, force=True), "Restart anyway"):
            return
        if card_id == self.alarm_card:
            self.stop_alarm()
        card["estimate"] = seconds
        card["spent"] = 0.0
        card["extended"] = 0
        card["alerted"] = False
        self.worker.submit(self._tw, tasks.modify_task, card, card["title"],
                           to_iso_duration(seconds))
        if card["column"] != "doing":
            self.move(card_id, "doing", 0, force=True)
            self._start(card)
            self._commit()
        elif card.get("running_since"):
            card["running_since"] = time.time()
            self._commit()
        else:
            self._start(card)
            self._commit()
        self.toast(f"Restarted “{card['title']}” with {human_duration(seconds)}")

    def delete_dialog(self, card_id):
        card = self.board.get(card_id)
        if not card:
            return
        if self.board.home(card["column"]) == "done":
            body = "Removes the card from the board. The task stays completed in Taskwarrior."
        else:
            body = "Removes the card and deletes its Taskwarrior task. Time already tracked in Timewarrior is kept."
        dlg = Adw.AlertDialog(heading=f"Delete “{card['title']}”?", body=body)
        dlg.add_response("cancel", "Cancel")
        dlg.add_response("delete", "Delete")
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_close_response("cancel")

        def on_response(d, response):
            if response != "delete":
                return
            self._pause(card)
            if self.board.home(card["column"]) != "done":
                self.worker.submit(self._tw, tasks.delete_task, card)
            self.board.cards.remove(card)
            self._commit()

        dlg.connect("response", on_response)
        dlg.present(self)

    def clear_done(self):
        done = self.board.column("done")
        if not done:
            return
        for c in done:
            self.board.cards.remove(c)
        self._commit()
        self.toast(f"Cleared {len(done)} done card{'s' if len(done) != 1 else ''}")

    def clear_all_dialog(self):
        cards = list(self.board.cards)
        if not cards:
            self.toast("The board is already empty")
            return
        open_count = sum(1 for c in cards if self.board.home(c["column"]) != "done")
        n = len(cards)
        body = f"This removes all {n} note{'s' if n != 1 else ''} from the board."
        if open_count:
            body += (f" The {open_count} unfinished task"
                     f"{'s' if open_count != 1 else ''} in To Do and Doing will be "
                     "deleted from Taskwarrior.")
        body += (" Completed tasks and time already tracked in Timewarrior are kept."
                 " This can't be undone.")
        dlg = Adw.AlertDialog(heading="Are you sure?", body=body)
        dlg.add_response("cancel", "No")
        dlg.add_response("clear", "Yes")
        dlg.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        def on_response(d, response):
            if response == "clear":
                self.clear_all()

        dlg.connect("response", on_response)
        dlg.present(self)

    def clear_all(self):
        self.stop_alarm()
        running = self.board.running()
        if running:
            self._pause(running)  # stops Timewarrior, keeps the tracked time
        cards = list(self.board.cards)
        for c in cards:
            if self.board.home(c["column"]) != "done":
                self.worker.submit(self._tw, tasks.delete_task, c)
        self.board.cards.clear()
        self._commit()
        self.toast(f"Cleared {len(cards)} note{'s' if len(cards) != 1 else ''}")

    # ----- import --------------------------------------------------------

    def import_dialog(self):
        dlg = Gtk.FileDialog(title="Import tasks.txt")
        default = Path(__file__).resolve().parent.parent / "tasks.txt"
        if default.exists():
            dlg.set_initial_file(Gio.File.new_for_path(str(default)))

        def done(d, result):
            try:
                f = d.open_finish(result)
            except GLib.Error:
                return  # cancelled
            items, problems = parse_task_file(f.get_path())
            self.add_cards(items)
            msg = f"Imported {len(items)} card{'s' if len(items) != 1 else ''}"
            if problems:
                msg += f", skipped {len(problems)} bad line{'s' if len(problems) != 1 else ''}"
                for n, line, reason in problems:
                    print(f"dayflow: skipped line {n}: {line!r} ({reason})", file=sys.stderr)
            self.toast(msg)

        dlg.open(self, None, done)

    def pull_today(self):
        def fetch():
            found = tasks.get_pending_tasks()
            GLib.idle_add(self._add_pulled, found)

        self.worker.submit(fetch)

    def _add_pulled(self, found):
        known = {c.get("uuid") for c in self.board.cards}
        added = 0
        for t in found:
            if t["uuid"] in known:
                continue
            try:
                seconds = parse_estimate(t["estimate"]) or DEFAULT_ESTIMATE
            except ValueError:
                seconds = DEFAULT_ESTIMATE
            card = new_card(t["description"], seconds, task_uuid=t["uuid"])
            self.board.cards.append(card)
            self.board.place(card, "todo", None)
            added += 1
        self._commit()
        self.toast(f"Pulled {added} new +today task{'s' if added != 1 else ''}"
                   if added else "No new +today tasks")
        return False

    # ----- shutdown -----------------------------------------------------

    def _on_close(self, *_):
        self.stop_alarm()
        if self.topbar:
            self.topbar.close()
            self.topbar = None
        # Pause on close so Timewarrior doesn't keep tracking overnight.
        card = self.board.running()
        if card:
            self._pause(card)
        self.save()
        self.worker.shutdown()
        return False


class BoardApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.connect("activate", self._on_activate)
        # Pause the running note when the session ends (logout, shutdown) or
        # the process is told to stop, not only when the window is closed.
        self.set_property("register-session", True)
        self.connect("query-end", lambda *_: self._pause_all())
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self._on_signal)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self._quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Ctrl>q"])
        self.set_accels_for_action("window.close", ["<Ctrl>w"])

    def _pause_all(self):
        for w in self.get_windows():
            if isinstance(w, BoardWindow):
                w.pause_now()

    def _on_signal(self):
        self._pause_all()
        self._quit()
        self.quit()
        return GLib.SOURCE_REMOVE

    def _quit(self):
        for w in self.get_windows():
            w.close()

    def _on_activate(self, app):
        win = self.get_active_window()
        if win:
            # `kanban` run again while the board is open. The terminal gives
            # us no activation token, so on Wayland present() alone would only
            # flash a "Kanban is ready" notice. Re-mapping the window makes
            # GNOME treat it as newly opened, which brings it to the front on
            # the current workspace.
            win.unminimize()
            win.set_visible(False)
            GLib.idle_add(lambda: (win.present(), False)[1])
            return
        if not win:
            provider = Gtk.CssProvider()
            provider.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            # The post-it icon (installed by install-board.sh, or from icons/).
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            theme.add_search_path(str(Path(__file__).resolve().parent.parent / "icons"))
            Gtk.Window.set_default_icon_name(APP_ID)
            win = BoardWindow(self)
        win.present()


def main():
    return BoardApp().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
