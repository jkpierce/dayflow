#!/usr/bin/env bash
# Edit the Dayflow Board as a text file (estimate | title, under headings).
cd "$(dirname "$0")"
exec /usr/bin/python3 -m lib.boardtext "$@"
