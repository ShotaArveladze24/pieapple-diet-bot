#!/usr/bin/env bash
# Install (or update) the web app as a service of the Pi user, on 127.0.0.1:8001.
# Pineapple Hub (mini-pineapple/hub) puts it on the public address and does the login.
# Run from the project folder:  bash deploy/install-web.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${WEB_PORT:-8001}"
UNIT_DIR="$HOME/.config/systemd/user"

echo "==> Python packages"
"$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP_DIR/requirements-web.txt"

echo "==> Installing the pieapple-diet-web user service (port $PORT)"
mkdir -p "$UNIT_DIR"
sed -e "s|__DIR__|$APP_DIR|g" -e "s|__PORT__|$PORT|g" "$APP_DIR/deploy/pieapple-diet-web.service" > "$UNIT_DIR/pieapple-diet-web.service"
systemctl --user daemon-reload
systemctl --user enable pieapple-diet-web >/dev/null
systemctl --user restart pieapple-diet-web
sleep 3
systemctl --user is-active --quiet pieapple-diet-web && echo "==> Web app running on 127.0.0.1:$PORT" \
  || { echo "!! It did not start: journalctl --user -u pieapple-diet-web -n 50"; exit 1; }

if systemctl cat pieappledietbot-web >/dev/null 2>&1 && systemctl is-enabled --quiet pieappledietbot-web 2>/dev/null; then
  echo "!! The old system service pieappledietbot-web (port 8000) is still enabled and keeps failing."
  echo "   Turn it off once with:  sudo systemctl disable --now pieappledietbot-web"
fi
