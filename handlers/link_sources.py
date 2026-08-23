"""/link_sources: choose whether the AI's missing-recipe-link search (part of
scan_recipe, see ai_queue/SPEC.md) may search any website, or only the two domains
most commonly seen (per language) across the saved recipe library - trades some
coverage for a much narrower, cheaper web search."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import settings_service
from access_control import owner_only

_MODE_LABELS = {"any": "Any website", "restricted": "Top domains only"}


def _keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Any website", callback_data="linksrc_any"),
        InlineKeyboardButton("Top domains only", callback_data="linksrc_restricted"),
    ]])


@owner_only
async def link_sources_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    current = settings_service.get_link_search_mode(conn)
    await update.message.reply_text(
        f"Current setting: {_MODE_LABELS[current]}.\n\n"
        "When searching the web for a missing recipe link, should I search any "
        "website, or only the domains you already use most (per language, "
        "recomputed at most once a day)?",
        reply_markup=_keyboard(),
    )


@owner_only
async def handle_set_link_source(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    mode = query.data.split("_", 1)[1]
    conn = context.bot_data["conn"]
    settings_service.set_link_search_mode(conn, mode)
    await query.answer()
    await query.edit_message_text(f"Link search set to: {_MODE_LABELS[mode]}.")
