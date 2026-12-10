import subprocess


def start_tracking(task_description, *extra_tags):
    """
    Start Timewarrior tracking for a task.
    Stops any currently running timer first.
    """

    stop_tracking()

    cmd = [
        "timew",
        "start",
        task_description,
        *extra_tags
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never hang on a timew prompt
        text=True
    )

    if result.returncode != 0:
        raise Exception(
            f"Failed to start tracking:\n{result.stderr}"
        )

    return result.stdout.strip()


def stop_tracking():
    """
    Stop current Timewarrior tracking session.
    Safe to call even if nothing is running.
    """

    cmd = [
        "timew",
        "stop"
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never hang on a timew prompt
        text=True
    )

    # Timewarrior returns non-zero if nothing active.
    # Ignore that case.

    return result.stdout.strip()


def get_active_tracking():
    """
    Returns currently tracked task text,
    or None if nothing is active.
    """

    cmd = [
        "timew",
        "get",
        "dom.active.tag"
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never hang on a timew prompt
        text=True
    )

    if result.returncode != 0:
        return None

    active = result.stdout.strip()

    if active == "":
        return None

    return active


def is_tracking():
    """
    Returns True if Timewarrior is active.
    """

    cmd = [
        "timew"
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never hang on a timew prompt
        text=True
    )

    output = result.stdout.lower()

    return "tracking" in output


def get_current_elapsed():
    """
    Returns elapsed tracked time for current task.
    Example:
        "0:32:14"
    """

    cmd = [
        "timew"
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        stdin=subprocess.DEVNULL,  # never hang on a timew prompt
        text=True
    )

    lines = result.stdout.splitlines()

    for line in lines:

        if "Total" in line:
            return line.strip()

    return None


def stop_tracking_at(task_description, when):
    """End the open Timewarrior interval at `when` (epoch seconds), if the
    interval being tracked is this note's. Returns True if it did."""
    import json
    from datetime import datetime, timezone

    result = subprocess.run(["timew", "get", "dom.active.json"],
                            capture_output=True, stdin=subprocess.DEVNULL, text=True)
    try:
        active = json.loads(result.stdout)
    except ValueError:
        return False  # nothing is being tracked
    if task_description not in active.get("tags", []):
        return False  # tracking moved on to something else since
    stamp = datetime.fromtimestamp(when, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    started = active.get("start", "")
    if stamp <= started:
        stamp = started  # never end before it began
    result = subprocess.run(["timew", "stop", stamp], capture_output=True,
                            stdin=subprocess.DEVNULL, text=True)
    return result.returncode == 0


def retitle_active(old_title, new_title, *extra_tags):
    """If the open interval is tracking `old_title`, retag it to `new_title`
    (keeping `extra_tags`), so a renamed note's time stays under its name."""
    import json

    result = subprocess.run(["timew", "get", "dom.active.json"],
                            capture_output=True, stdin=subprocess.DEVNULL, text=True)
    try:
        active = json.loads(result.stdout)
    except ValueError:
        return False
    if old_title not in active.get("tags", []):
        return False
    result = subprocess.run(["timew", "retag", f"@{active.get('id', 1)}",
                             new_title, *extra_tags],
                            capture_output=True, stdin=subprocess.DEVNULL, text=True)
    return result.returncode == 0


def add_interval(task_description, start, end, *extra_tags):
    """Record already-finished time (epoch seconds start..end) under the
    note's title. Refuses, rather than overwrite, if it overlaps other
    tracked time. Returns True if it was recorded."""
    from datetime import datetime, timezone

    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    result = subprocess.run(["timew", "track", stamp(start), "-", stamp(end),
                             task_description, *extra_tags],
                            capture_output=True, stdin=subprocess.DEVNULL, text=True)
    return result.returncode == 0
