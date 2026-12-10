"""Configurazione PieappleDietBot."""

import os

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")

OWNER_TELEGRAM_ID = int(os.environ["OWNER_TELEGRAM_ID"]) if os.environ.get("OWNER_TELEGRAM_ID") else None

ALLOWED_TELEGRAM_IDS: set[int] = {OWNER_TELEGRAM_ID} if OWNER_TELEGRAM_ID else set()
for _raw_id in os.environ.get("EXTRA_TELEGRAM_IDS", "").split(","):
    _raw_id = _raw_id.strip()
    if _raw_id:
        ALLOWED_TELEGRAM_IDS.add(int(_raw_id))

DATABASE_PATH = os.environ.get("DATABASE_PATH", "data/pieapple.db")

# Where PDF-extraction and recipe-scan requests/responses are exchanged with the
# external Claude Code consumer (see ai_queue/SPEC.md) instead of calling the
# Anthropic API directly - no API key involved.
AI_QUEUE_DIR = os.environ.get("AI_QUEUE_DIR", "data/ai_queue")

# Where /upload_photo saves meal photos locally, one subfolder per Telegram user id -
# kept even if the Telegram message is later deleted.
MEAL_PHOTOS_DIR = os.environ.get("MEAL_PHOTOS_DIR", "data/meal_photos")

TIMEZONE = os.environ.get("TIMEZONE", "Europe/Rome")

# --- Web app (see web/) ---------------------------------------------------------------
# Username (without @) of the bot, used by the Telegram Login button on the login page.
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "PieappleDietBot")

# Secret used to sign the web session cookie. If unset it is derived from the bot token,
# which is stable across restarts but changes if the token is rotated.
WEB_SESSION_SECRET = os.environ.get("WEB_SESSION_SECRET")

# The cookie is marked Secure (HTTPS only). Leave on behind Tailscale Funnel; set to 0
# only for plain-HTTP local testing.
WEB_COOKIE_SECURE = os.environ.get("WEB_COOKIE_SECURE", "1") != "0"

# How long a login lasts, in days.
WEB_SESSION_DAYS = int(os.environ.get("WEB_SESSION_DAYS", "30"))

# --- Pineapple Hub (mini-pineapple/hub) ------------------------------------------------
# Written into .env by the hub's Admin menu. When set, the web app accepts only requests
# that come through the hub (which has already logged the user in with their Telegram ID)
# and the Telegram Login button is not used. Remove it to go back to the stand-alone login.
HUB_SECRET = os.environ.get("HUB_SECRET", "").strip()
# Where the bot asks Pineapple Hub who may use it (access_control.py), and this app's name there.
HUB_URL = os.environ.get("HUB_URL", "http://127.0.0.1:8100").strip()
HUB_APP_SLUG = os.environ.get("HUB_APP_SLUG", "diet").strip()
