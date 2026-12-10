"""Who may use the bot.

Allowed: the IDs in .env (OWNER_TELEGRAM_ID, EXTRA_TELEGRAM_IDS) and, behind Pineapple Hub
(HUB_SECRET set), everyone the hub's Admin menu gives access to this app. The hub's list is
fetched every minute (refresh_from_hub, a job in bot.py), so a change in the Admin menu
reaches the bot within a minute without a restart. If the hub cannot be reached, the last
list is kept.

`allowed_filter` guards the command and message handlers; CallbackQueryHandler doesn't take
filters, so callback handlers use the `owner_only` decorator instead.
"""

import functools
import logging

import httpx
from telegram import Update
from telegram.ext import ContextTypes, filters

import config

logger = logging.getLogger(__name__)

HUB_REFRESH_SECONDS = 60
_hub_ids: set[int] = set()


def is_allowed(user_id: int | None) -> bool:
    if user_id is None:
        return False
    if not config.ALLOWED_TELEGRAM_IDS and not config.HUB_SECRET:
        return True  # not set up yet: /start tells the person their ID
    return user_id in config.ALLOWED_TELEGRAM_IDS or user_id in _hub_ids


def allowed_ids() -> set[int]:
    return set(config.ALLOWED_TELEGRAM_IDS) | _hub_ids


async def refresh_from_hub(context: ContextTypes.DEFAULT_TYPE | None = None) -> None:
    """Job: fetch the people the hub allows to use this app."""
    global _hub_ids
    if not config.HUB_SECRET:
        return
    url = f"{config.HUB_URL.rstrip('/')}/hub/api/apps/{config.HUB_APP_SLUG}/telegram-ids"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url, headers={"X-Hub-Secret": config.HUB_SECRET})
        response.raise_for_status()
        ids = {int(i) for i in response.json()["telegram_ids"]}
    except Exception as exc:  # keep the last list
        logger.warning("Could not read the allowed people from Pineapple Hub: %s", exc)
        return
    if ids != _hub_ids:
        logger.info("Pineapple Hub allows %d people to use the bot", len(ids))
    _hub_ids = ids


class _AllowedFilter(filters.UpdateFilter):
    def filter(self, update: Update) -> bool:
        user = update.effective_user
        return is_allowed(user.id if user else None)


allowed_filter = _AllowedFilter(name="allowed_filter")


def owner_only(handler):
    @functools.wraps(handler)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_allowed(update.effective_user.id if update.effective_user else None):
            if update.callback_query:
                await update.callback_query.answer()
            return
        await handler(update, context)

    return wrapper
