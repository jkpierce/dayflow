"""Thin wrapper around the Taskwarrior CLI.

Tasks are always addressed by UUID: Taskwarrior's short numeric IDs get
renumbered, so a stored ID can end up pointing at a different task.
"""

import json
import re
import subprocess


DAYFLOW_TAG = "dayflow"

# Never prompt, keep output quiet and machine-friendly.
_RC = ["rc.confirmation=no", "rc.bulk=0", "rc.verbose=new-uuid"]


class TaskwarriorError(Exception):
    pass


def _task(*args, check=True):
    try:
        result = subprocess.run(
            ["task", *_RC, *args],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except FileNotFoundError:
        raise TaskwarriorError("taskwarrior ('task') is not installed")
    except subprocess.TimeoutExpired:
        raise TaskwarriorError("taskwarrior timed out")

    if check and result.returncode != 0:
        raise TaskwarriorError(result.stderr.strip() or result.stdout.strip())

    return result


def get_pending_tasks():
    """
    Fetch pending tasks tagged +today, in the order they were added.
    """

    result = _task("+today", "status:pending", "export")
    tasks = json.loads(result.stdout or "[]")
    tasks.sort(key=lambda t: (t.get("entry", ""), t.get("id", 0)))

    return [
        {
            "id": t.get("id"),
            "uuid": t["uuid"],
            "description": t["description"],
            "estimate": t.get("estimate", "PT0S"),
        }
        for t in tasks
    ]


def add_task(description, estimate_iso, tags=(DAYFLOW_TAG,)):
    """
    Add a task and return its UUID.

    The description goes after `--` so words like "project:x" or "+tag"
    inside it are kept literally instead of being parsed as attributes.
    """

    args = ["add", f"estimate:{estimate_iso}"]
    args += [f"+{t}" for t in tags]
    args += ["--", description]

    result = _task(*args)
    m = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                  result.stdout)
    if not m:
        raise TaskwarriorError(f"could not read new task UUID: {result.stdout!r}")

    return m.group(0)


def mark_done(task_uuid):
    _task(str(task_uuid), "done", check=False)


def mark_pending(task_uuid):
    _task(str(task_uuid), "modify", "status:pending", check=False)


def delete_task(task_uuid):
    _task(str(task_uuid), "delete", check=False)


def modify_task(task_uuid, description=None, estimate_iso=None):
    args = [str(task_uuid), "modify"]
    if estimate_iso:
        args.append(f"estimate:{estimate_iso}")
    if description:
        args += ["--", description]
    _task(*args, check=False)


def clear_dayflow_today():
    """Delete pending tasks that a previous Dayflow run added (+today +dayflow).

    Only tasks Dayflow created are touched; other +today tasks are left alone.
    """
    result = _task("+today", f"+{DAYFLOW_TAG}", "status:pending", "export")
    for t in json.loads(result.stdout or "[]"):
        delete_task(t["uuid"])
