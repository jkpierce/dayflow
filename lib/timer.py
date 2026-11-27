import os
import re
import sys
import select
import termios
import tty


def read_key():
    """
    Return one pressed key without blocking, or None.

    Reads straight from the file descriptor: going through sys.stdin's
    buffer can swallow a second quick keypress until another key arrives.
    """
    if not sys.stdin.isatty():
        return None

    fd = sys.stdin.fileno()
    if select.select([fd], [], [], 0)[0]:
        data = os.read(fd, 1)
        return data.decode(errors="ignore") or None

    return None


def setup_terminal():
    """Set stdin to cbreak mode for single-key reading. Returns old settings."""
    if not sys.stdin.isatty():
        return None
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    return old


def restore_terminal(old):
    """Restore terminal to previous settings."""
    if old is not None and sys.stdin.isatty():
        fd = sys.stdin.fileno()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


_UNITS = {
    "d": 86400, "day": 86400, "days": 86400,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
}

_ISO_RE = re.compile(
    r"p(?:(\d+)d)?(?:t(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?)?"
)


def parse_estimate(estimate_str):
    """
    Convert an estimate string into seconds.

    Accepts ISO 8601 durations as stored by Taskwarrior (PT1H30M, PT45S)
    and human forms: 30min, 1h, 1h30min, 1h30, 90m, 10s, 30sec, 1.5h.
    A bare number means minutes.

    Raises ValueError for anything it cannot understand, instead of
    silently returning 0 (which used to make a task end instantly).
    """

    s = str(estimate_str).strip().lower().replace(" ", "")

    if not s:
        raise ValueError("empty estimate")

    if s.startswith("p"):
        m = _ISO_RE.fullmatch(s)
        if not m or s in ("p", "pt"):
            raise ValueError(f"bad ISO duration: {estimate_str!r}")
        d, h, mi, sec = m.groups()
        return int(
            int(d or 0) * 86400
            + int(h or 0) * 3600
            + int(mi or 0) * 60
            + float(sec or 0)
        )

    if re.fullmatch(r"\d+(\.\d+)?", s):
        return int(float(s) * 60)

    parts = re.findall(r"(\d+(?:\.\d+)?)([a-z]*)", s)

    if not parts or "".join(n + u for n, u in parts) != s:
        raise ValueError(f"bad estimate: {estimate_str!r}")

    total = 0.0
    prev = None

    for num, unit in parts:
        if unit == "":
            # "1h30" -> 30 minutes, "5m30" -> 30 seconds
            factor = {3600: 60, 60: 1}.get(prev)
            if factor is None:
                raise ValueError(f"bad estimate: {estimate_str!r}")
        elif unit in _UNITS:
            factor = _UNITS[unit]
        else:
            raise ValueError(f"unknown unit {unit!r} in {estimate_str!r}")
        total += float(num) * factor
        prev = factor

    return int(total)


def to_iso_duration(seconds):
    """Seconds -> ISO 8601 duration Taskwarrior understands (PT1H30M)."""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    out = "PT"
    if h:
        out += f"{h}H"
    if m:
        out += f"{m}M"
    if s or out == "PT":
        out += f"{s}S"
    return out


def human_duration(seconds):
    """Seconds -> short label like 1h30m, 15m, 45s."""
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    out = ""
    if h:
        out += f"{h}h"
    if m:
        out += f"{m}m"
    if s or not out:
        out += f"{s}s"
    return out


def format_seconds(seconds):
    """
    Convert seconds into HH:MM:SS
    """

    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    return f"{hours:02}:{minutes:02}:{secs:02}"
