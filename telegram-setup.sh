#!/usr/bin/env bash
# Set up the Kanban Telegram bot: pair your phone, then run the bot in the
# background (a systemd user service that starts when you log in).
#
#   ./telegram-setup.sh            set up (or re-pair) and start the service
#   ./telegram-setup.sh --remove   stop and remove the service
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
UNIT="$HOME/.config/systemd/user/kanban-telegram.service"

if [ "$1" = "--remove" ]; then
    systemctl --user disable --now kanban-telegram.service 2>/dev/null || true
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "Removed the kanban-telegram service."
    echo "Your token is still in ~/.config/dayflow/telegram.json; delete that file to forget it."
    exit 0
fi

# Stop a running bot first so it doesn't swallow the pairing message.
systemctl --user stop kanban-telegram.service 2>/dev/null || true

/usr/bin/python3 -m lib.telegram_bot setup

mkdir -p "$(dirname "$UNIT")"
cat > "$UNIT" <<EOF
[Unit]
Description=Kanban: add notes from Telegram
After=network-online.target

[Service]
WorkingDirectory=$DIR
ExecStart=/usr/bin/python3 -m lib.telegram_bot run
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now kanban-telegram.service
echo
echo "The bot is running and will start again whenever you log in."
echo "Check on it with:  systemctl --user status kanban-telegram"
