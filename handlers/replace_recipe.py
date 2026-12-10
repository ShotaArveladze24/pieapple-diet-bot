"""/replace_recipe: swap in an existing library recipe for a given date/meal slot.
Also handles the 'Replace' button on /agenda entries, which does the same thing
via callback buttons instead of a conversation."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import meal_service
import meal_type_service
import recipe_service
from access_control import owner_only
from date_utils import parse_user_date


def _list_recipes_text(conn) -> str | None:
    recipes = conn.execute("SELECT id, name FROM recipes ORDER BY name COLLATE NOCASE").fetchall()
    if not recipes:
        return None
    lines = [f"{row['id']} - {row['name']}" for row in recipes]
    return "\n".join(lines)


@owner_only
async def replace_recipe_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    listing = _list_recipes_text(conn)
    if listing is None:
        await update.message.reply_text("No saved recipes yet. Upload a PDF, send a URL, or use /addrecipe.")
        return

    context.user_data["awaiting_replace"] = {"step": "recipe_id"}
    await update.message.reply_text(
        f"Available recipes:\n{listing}\n\nWhich recipe do you want to use? Send its ID."
    )


async def try_handle_replace_step(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    pending = context.user_data.get("awaiting_replace")
    if pending is None:
        return False

    text = update.message.text.strip()
    step = pending["step"]
    conn = context.bot_data["conn"]

    if step == "recipe_id":
        if not text.isdigit() or recipe_service.get_recipe(conn, int(text)) is None:
            await update.message.reply_text("I didn't recognize that recipe ID. Try again.")
            return True
        pending["recipe_id"] = int(text)
        pending["step"] = "date"
        await update.message.reply_text(
            "Which day? (e.g. 'today', 'tomorrow', 'monday', or a date like 2026-08-15)"
        )
        return True

    if step == "date":
        resolved = parse_user_date(text)
        if resolved is None:
            await update.message.reply_text("I didn't understand that date. Try again.")
            return True
        pending["date"] = resolved
        pending["step"] = "meal_type"
        await update.message.reply_text(
            "Which meal?", reply_markup=meal_type_service.build_picker_keyboard(conn, "replacemealtype")
        )
        return True

    context.user_data.pop("awaiting_replace", None)
    return False


@owner_only
async def handle_replace_meal_type_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    meal_code = query.data.rsplit("_", 1)[1]
    pending = context.user_data.get("awaiting_replace")
    await query.answer()
    if pending is None or pending.get("step") != "meal_type":
        return

    pending["meal_type"] = meal_code
    context.user_data.pop("awaiting_replace", None)
    await _apply_replacement(query.message, context, pending)


async def assign_recipe_to_slot(conn, meal_date: str, meal_code: str, recipe) -> tuple[int, bool]:
    """Assigns `recipe` to the date+slot, creating the meal row if none exists yet.
    Returns (meal_id, was_created). Shared by /replace_recipe's flow and /agenda's
    empty-slot picker (handlers/plan_query.py)."""
    link = recipe_service.pick_display_link(recipe)
    existing = meal_service.get_meal_by_date_type(conn, meal_date, meal_code)
    if existing is None:
        plan_id = meal_service.get_or_create_manual_plan(conn)
        meal_id = meal_service.add_meal(
            conn, plan_id=plan_id, meal_date=meal_date, meal_code=meal_code,
            dish_name=recipe["name"], recipe_link=link,
        )
        meal_service.apply_recipe_choice(conn, meal_id, recipe, link)
        return meal_id, True

    meal_service.apply_recipe_choice(conn, existing["id"], recipe, link)
    return existing["id"], False


async def _apply_replacement(message, context: ContextTypes.DEFAULT_TYPE, pending: dict) -> None:
    conn = context.bot_data["conn"]
    recipe = recipe_service.get_recipe(conn, pending["recipe_id"])
    if recipe is None:
        await message.reply_text("That recipe no longer exists.")
        return

    was_scheduled = meal_service.get_meal_by_date_type(conn, pending["date"], pending["meal_type"]) is not None
    await assign_recipe_to_slot(conn, pending["date"], pending["meal_type"], recipe)
    label = meal_type_service.get_label(conn, pending["meal_type"])
    prefix = "Replaced with" if was_scheduled else "Nothing was scheduled there — added"

    await message.reply_text(f"{prefix} {recipe['name']} for {label} on {pending['date']}.")


@owner_only
async def handle_replace_ask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    meal_id = int(query.data.split("_", 1)[1])
    conn = context.bot_data["conn"]
    meal = meal_service.get_own_meal(conn, meal_id)

    await query.answer()
    if meal is None:
        await query.edit_message_text("That meal no longer exists.")
        return

    recipes = conn.execute(
        "SELECT id, name FROM recipes WHERE id != ? ORDER BY name COLLATE NOCASE",
        (meal["recipe_id"] or 0,),
    ).fetchall()
    if not recipes:
        await query.edit_message_text("No other saved recipes yet. Use /addrecipe first.")
        return

    buttons = [
        [InlineKeyboardButton(recipe["name"], callback_data=f"replacepick_{meal_id}_{recipe['id']}")]
        for recipe in recipes
    ]
    buttons.append([InlineKeyboardButton("Cancel", callback_data=f"replacecancel_{meal_id}")])
    await query.edit_message_text(
        "-- Please select a recipe --", reply_markup=InlineKeyboardMarkup(buttons)
    )


@owner_only
async def handle_replace_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meal_id_str, recipe_id_str = query.data.split("_", 2)
    meal_id, recipe_id = int(meal_id_str), int(recipe_id_str)
    conn = context.bot_data["conn"]

    meal = meal_service.get_own_meal(conn, meal_id)
    recipe = recipe_service.get_recipe(conn, recipe_id)

    await query.answer()
    if meal is None or recipe is None:
        await query.edit_message_text("That meal or recipe no longer exists.")
        return

    link = recipe_service.pick_display_link(recipe)
    meal_service.apply_recipe_choice(conn, meal_id, recipe, link)

    label = meal_type_service.get_label(conn, meal["meal_code"])
    await query.edit_message_text(f"Replaced with {recipe['name']} for {label} on {meal['date']}.")


@owner_only
async def handle_replace_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("Cancelled.")
