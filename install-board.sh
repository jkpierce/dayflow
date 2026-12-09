#!/usr/bin/env bash
# Add "Kanban" (the Dayflow board) to the GNOME app grid with its post-it icon.
# Click it there, or right-click it in the dash and "Pin to Dash".
#
#   ./install-board.sh            install / update the launcher and icon
#   ./install-board.sh --remove   remove them
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APP_ID="io.github.jkpierce.DayflowBoard"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS="$DATA/applications"
ICONS="$DATA/icons/hicolor"

if [ "$1" = "--remove" ]; then
    rm -f "$APPS/$APP_ID.desktop" "$ICONS/scalable/apps/$APP_ID.svg"
    update-desktop-database "$APPS" 2>/dev/null || true
    gtk-update-icon-cache -q -t -f "$ICONS" 2>/dev/null || true
    echo "Removed the Kanban launcher and icon."
    exit 0
fi

mkdir -p "$APPS" "$ICONS/scalable/apps"
cp "$DIR/icons/$APP_ID.svg" "$ICONS/scalable/apps/$APP_ID.svg"

# The file name matches the app id, so GNOME also shows this icon in the dock
# and window switcher while the board is open.
cat > "$APPS/$APP_ID.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Kanban
GenericName=Kanban board
Comment=Post-it kanban board with a task timer
Exec=$DIR/board.sh
Path=$DIR
Icon=$APP_ID
Terminal=false
Categories=Office;ProjectManagement;
Keywords=kanban;todo;tasks;timer;post-it;dayflow;
StartupWMClass=$APP_ID
StartupNotify=true
DESKTOP

update-desktop-database "$APPS" 2>/dev/null || true
gtk-update-icon-cache -q -t -f "$ICONS" 2>/dev/null || true
echo "Installed: $APPS/$APP_ID.desktop"
echo "Find \"Kanban\" in Show Apps; right-click it there or in the dash to pin it."
