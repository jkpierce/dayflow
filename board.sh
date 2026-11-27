#!/usr/bin/env bash
# Launch the Dayflow kanban board.
# Uses the system Python because GTK 4 / libadwaita (PyGObject) live there,
# not in conda/virtualenv Pythons.
cd "$(dirname "$0")"
exec /usr/bin/python3 -m lib.board "$@"
