#!/usr/bin/env bash
# Dayflow terminal timer: runs through the board's To Do / Doing notes.
# Edit the notes with ./edit-board.sh (the dayflow-edit command).
set -e
cd "$(dirname "$0")"

# Use a Python that has `rich` (conda/venv pythons often do; the system one
# may not).
for py in python3 python /usr/bin/python3; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c "import rich" 2>/dev/null; then
        exec "$py" -m lib.scheduler "$@"
    fi
done

echo "Dayflow needs the Python package 'rich':  pip install rich" >&2
echo "  (or on Ubuntu:  sudo apt install python3-rich)" >&2
exit 1
