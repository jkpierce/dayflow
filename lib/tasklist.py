"""Parse task lines like `30min | Write documentation` (used by the board's
"Import tasks.txt" and by dayflow-edit).

Line format:   estimate | description
Blank lines and lines starting with # are ignored.
"""

from lib.timer import parse_estimate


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
