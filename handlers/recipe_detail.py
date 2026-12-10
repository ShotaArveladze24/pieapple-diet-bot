"""'Recipe' callback: shows ingredients and instructions for a meal.

The lookup and formatting live in meal_detail_service so the web app shows the same
thing; this handler only turns the result into a Telegram message."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import meal_detail_service
import meal_service
from access_control import owner_only


@owner_only
async def handle_recipe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    meal_id = int(query.data.split("_", 1)[1])
    conn = context.bot_data["conn"]

    meal = meal_service.get_own_meal(conn, meal_id)
    if meal is None:
        await query.answer("Meal not found.")
        return

    details = meal_detail_service.build_meal_details(conn, meal)
    ingredients = details["ingredients"]
    instructions = details["instructions"]
    link = details["link"]
    extra_lines = details["extra"]

    if not ingredients and not instructions and not link and not extra_lines:
        await query.answer()
        await query.message.reply_text(
            f"{meal['dish_name']}\n\nDetailed ingredients and instructions are not available."
        )
        return

    parts = [meal["dish_name"]]
    if ingredients:
        parts.append("\n".join(f"- {meal_detail_service.format_ingredient(item)}" for item in ingredients))
    if instructions:
        parts.append(instructions)
    if link:
        parts.append(link)
    if extra_lines:
        parts.append("\n".join(extra_lines))

    buttons = [InlineKeyboardButton(label, url=url) for label, url in details["links"]]
    keyboard = InlineKeyboardMarkup([buttons]) if buttons else None
    await query.answer()
    await query.message.reply_text("\n\n".join(parts), reply_markup=keyboard)
