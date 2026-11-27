#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

TASKS_FILE="${1:-tasks.txt}"

if [ ! -f "$TASKS_FILE" ]; then
    echo "Error: $TASKS_FILE not found in $(pwd)"
    exit 1
fi

# Parse tasks.txt and load it into Taskwarrior. Malformed lines are reported
# and skipped. Only tasks a previous Dayflow run added (+today +dayflow) are
# cleared first; your other +today tasks are left alone.
python -m lib.tasklist "$TASKS_FILE"

python -m lib.scheduler
