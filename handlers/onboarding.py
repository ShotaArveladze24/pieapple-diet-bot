"""/start and /help commands. /start is not filtered so the owner can discover
their Telegram user id during initial setup. On first use, /start also asks which
language Claude-generated recipe content (substitutions, details, nutrition) should use;
the fixed bot UI text itself always stays English."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import access_control
import config
import settings_service
from access_control import owner_only
from config import ALLOWED_TELEGRAM_IDS

LANGUAGE_NAMES = {"en": "English", "it": "Italiano", "es": "Espanol"}

HELP_TEXT = (
    "Available commands:\n"
    "/today - today's meals\n"
    "/tomorrow - tomorrow's meals\n"
    "/week - this week's plan\n"
    "/agenda - the next 7 days as a calendar view (BRE/LUN/DIN buttons per day); tap a "
    "filled slot for its recipe details plus Calendar/Remove/Replace buttons\n"
    "/recipes - alphabetical list of saved recipes with their id\n"
    "/recipe_details - names, links, per-100g nutrition, cooking info and rating for a "
    "recipe (asks for the id)\n"
    "/add_link <id> <it|es|en> - add or overwrite a recipe's link for a language\n"
    "/edit_recipe - view/edit a recipe's per-language names, links, per-100g nutrition "
    "and notes, with a Scan action to auto-fill what's missing (asks for the id)\n"
    "/scan <id> - run Scan directly on one recipe, without going through /edit_recipe\n"
    "/scan_week - run Scan on every recipe in this week's plan that's missing something\n"
    "/scan_all - run Scan on every saved recipe that's missing something\n"
    "/scan_ingredienti_IT - scrape Italian ingredients+quantities from each recipe's "
    "Italian link, for every recipe that's missing them\n"
    "/all_ingredients_IT - list every saved Italian ingredient, how many recipes use it, "
    "and the highest recipe ids among them\n"
    "/replace_recipe - swap an existing library recipe into a date/meal slot\n"
    "/reschedule - move a planned meal to a different day\n"
    "/remove <id> - delete a scheduled meal (id shown in /agenda)\n"
    "/addrecipe - add a recipe manually\n"
    "/upload_photo - log a photo of a meal you're about to eat, with date/time and "
    "(optionally) a shared location, saved locally per Telegram user id\n"
    "/clean_titles - strip a stray 'VER LINK' PDF-extraction artifact from meal/recipe titles\n"
    "/dayoff - mark a day as off-plan (pick a quick date or type any other day)\n"
    "/dayon - put a day back on the plan (pick from currently marked-off days)\n"
    "/clear_past - delete past days' recipes\n"
    "/clear_future - delete future days' recipes\n"
    "/todo - open tasks, tap one to mark it done\n"
    "/todo_add title | date | time | notes - add a task (a dated task sends a reminder)\n"
    "/prep - meal-prep ideas for your next meals (defrost, soak, marinate), added as tasks on request\n"
    "/grocery [next] - this week's (or next week's) shopping list, merged across meals\n"
    "/grocery_tick <number> - tick or untick a grocery item\n"
    "/language - change the recipe content language (EN/IT/ES)\n"
    "/link_sources - restrict the AI's missing-link web search to your most-used "
    "domains per language, or allow any website\n"
    "/report - adherence since the start of last week, with a 1-10 rating prompt "
    "for meals you stuck to the plan for\n\n"
    "Use /addrecipe to add meals manually.\n"
    "Just write what you ate to log it."
)


def _language_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("English", callback_data="setlang_en"),
        InlineKeyboardButton("Italiano", callback_data="setlang_it"),
        InlineKeyboardButton("Espanol", callback_data="setlang_es"),
    ]])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not ALLOWED_TELEGRAM_IDS and not config.HUB_SECRET:
        await update.message.reply_text(
            f"Your Telegram user id is {user_id}.\n"
            "Set it as OWNER_TELEGRAM_ID in the .env file and restart the bot."
        )
        return
    if not access_control.is_allowed(user_id):
        await update.message.reply_text("This bot is private.")
        return

    conn = context.bot_data["conn"]
    if settings_service.get_content_language(conn) is None:
        await update.message.reply_text(
            "Hi! I'm PieappleDietBot.\n\n"
            "Which language should I use for recipe content (substitutions, recipe "
            "details, nutrition)? The bot's own messages will stay in English.",
            reply_markup=_language_keyboard(),
        )
        return

    await update.message.reply_text("Hi! I'm PieappleDietBot.\n\n" + HELP_TEXT)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT)


@owner_only
async def language_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Which language should I use for recipe content?", reply_markup=_language_keyboard()
    )


@owner_only
async def handle_set_language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    language = query.data.split("_", 1)[1]
    conn = context.bot_data["conn"]
    settings_service.set_content_language(conn, language)
    await query.answer()
    await query.edit_message_text(f"Recipe content language set to {LANGUAGE_NAMES[language]}.\n\n" + HELP_TEXT)
