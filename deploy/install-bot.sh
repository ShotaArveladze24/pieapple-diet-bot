#!/usr/bin/env bash
# Install (or update) the Telegram bot as a service of the Pi user, replacing the old system
# service pieappledietbot. Run from the project folder:  bash deploy/install-bot.sh
# Only one copy of the bot may poll Telegram, so the user service starts only once the old
# system service is off.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"

mkdir -p "$UNIT_DIR"
sed -e "s|__DIR__|$APP_DIR|g" "$APP_DIR/deploy/pieapple-diet-bot.service" > "$UNIT_DIR/pieapple-diet-bot.service"
systemctl --user daemon-reload

# Not even enabled while the old one runs: after a reboot both would poll Telegram.
if systemctl is-active --quiet pieappledietbot 2>/dev/null || systemctl is-enabled --quiet pieappledietbot 2>/dev/null; then
  echo "!! The old system service pieappledietbot is still on. Turn it off, then run this again:"
  echo "   sudo systemctl disable --now pieappledietbot && bash deploy/install-bot.sh"
  exit 0
fi
systemctl --user enable pieapple-diet-bot >/dev/null
systemctl --user restart pieapple-diet-bot
sleep 3
systemctl --user is-active --quiet pieapple-diet-bot && echo "==> Bot running as the pieapple-diet-bot user service" \
  || { echo "!! It did not start: journalctl --user -u pieapple-diet-bot -n 50"; exit 1; }
