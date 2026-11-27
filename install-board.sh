#!/usr/bin/env bash
# Add "Dayflow Board" to the GNOME app grid / dash.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$APPS"
cat > "$APPS/io.github.jkpierce.DayflowBoard.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Dayflow Board
Comment=Kanban board with a task timer
Exec=$DIR/board.sh
Path=$DIR
Icon=alarm-symbolic
Terminal=false
Categories=Utility;Office;
StartupWMClass=io.github.jkpierce.DayflowBoard
DESKTOP
update-desktop-database "$APPS" 2>/dev/null || true
echo "Installed: $APPS/io.github.jkpierce.DayflowBoard.desktop"
echo "Search for 'Dayflow Board' in Activities; right-click it in the dash to pin."
