"""Parse tasks.txt and load it into Taskwarrior.

Line format:   estimate | description
Blank lines and lines starting with # are ignored.

Run as `python -m lib.tasklist tasks.txt` (used by start.sh).
"""

import sys

from lib.timer import parse_estimate, to_iso_duration


def parse_line(line):
    """Return (seconds, description) or raise ValueError."""
    if "|" not in line:
        raise ValueError("missing '|' between estimate and description")

    estimate, desc = line.split("|", 1)
    desc = desc.strip()
    if not desc:
        raise ValueError("empty description")

    seconds = parse_estimate(estimate)
    if seconds <= 0:
        raise ValueError("estimate must be more than zero")

    return seconds, desc


def parse_task_file(path):
    """Return (tasks, problems).

    tasks:    list of (seconds, description)
    problems: list of (line_number, line, reason) for lines that were skipped
    """
    tasks, problems = [], []

    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            try:
                tasks.append(parse_line(line))
            except ValueError as e:
                problems.append((n, line, str(e)))

    return tasks, problems


def main(argv):
    from lib.tasks import add_task, clear_dayflow_today, DAYFLOW_TAG

    path = argv[1] if len(argv) > 1 else "tasks.txt"
    tasks, problems = parse_task_file(path)

    for n, line, reason in problems:
        print(f"  skipping line {n}: {line!r} ({reason})", file=sys.stderr)

    if not tasks:
        print(f"No valid tasks found in {path}", file=sys.stderr)
        return 1

    clear_dayflow_today()
    for seconds, desc in tasks:
        add_task(desc, to_iso_duration(seconds), tags=("today", DAYFLOW_TAG))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
