"""/todo, /todo_add, /prep, /grocery and /grocery_tick: the To Do list from Telegram.

Reads and writes the same tables as the web app (see todo_service.py), so a task or
grocery item ticked here shows as done there and the other way round."""

import logging
from datetime import date, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import todo_service
from access_control import owner_only
from config import ALLOWED_TELEGRAM_IDS, OWNER_TELEGRAM_ID
from text_utils import chunk_message

logger = logging.getLogger(__name__)

TODO_ADD_USAGE = (
    "Usage: /todo_add title | date | time | notes\n"
    "Only the title is required. Date is YYYY-MM-DD, time is HH:MM (24-hour). "
    "A task with a date sends you a reminder when it is due.\n"
    "Example: /todo_add Buy fresh basil | 2026-12-08 | 17:30"
)


def _format_due(todo) -> str:
    if not todo["due_date"]:
        return ""
    text = todo["due_date"] + (f" {todo['due_time']}" if todo["due_time"] else "")
    return f"  (due {text}{' - overdue' if todo_service.is_overdue(todo) else ''})"


async def todo_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    tasks = todo_service.list_open(conn)
    if not tasks:
        await update.message.reply_text("No open tasks. Add one with /todo_add or check /prep for meal-prep ideas.")
        return

    await update.message.reply_text(f"{len(tasks)} open task(s). Tap a task to mark it done:")
    for todo in tasks:
        text = f"{todo['title']}{_format_due(todo)}"
        if todo["meal_name"]:
            text += f"\nFor: {todo['meal_name']} ({todo['meal_date']})"
        if todo["notes"]:
            text += f"\n{todo['notes']}"
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Done", callback_data=f"tododone_{todo['id']}")]])
        await update.message.reply_text(text, reply_markup=keyboard)


async def todo_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    raw = " ".join(context.args) if context.args else ""
    fields = [part.strip() for part in raw.split("|")]
    if not fields or not fields[0]:
        await update.message.reply_text(TODO_ADD_USAGE)
        return

    title = fields[0]
    due_date = due_time = notes = None
    if len(fields) > 1 and fields[1]:
        date_parts = fields[1].split()
        due_date = date_parts[0]
        if len(date_parts) > 1:
            due_time = date_parts[1]
    if len(fields) > 2 and fields[2]:
        due_time = fields[2]
    if len(fields) > 3:
        notes = " | ".join(fields[3:])

    try:
        todo_service.add_todo(conn, title, notes=notes, due_date=due_date, due_time=due_time, remind=bool(due_date))
    except ValueError as exc:
        await update.message.reply_text(f"{exc}\n\n{TODO_ADD_USAGE}")
        return
    await update.message.reply_text(f"Task added: {title}{_format_due({'due_date': due_date, 'due_time': due_time, 'done': 0})}")


@owner_only
async def handle_todo_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    todo_id = int(query.data.split("_", 1)[1])
    conn = context.bot_data["conn"]
    todo = todo_service.get_todo(conn, todo_id)
    await query.answer()
    if todo is None:
        await query.edit_message_text("That task no longer exists.")
        return
    todo_service.set_done(conn, todo_id, True)
    await query.edit_message_text(f"✅ Done: {todo['title']}")


async def prep(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    suggestions = todo_service.suggest_prep(conn)
    if not suggestions:
        await update.message.reply_text("No meal-prep ideas for the next few days.")
        return

    await update.message.reply_text("Meal-prep ideas for your next meals:")
    for item in suggestions:
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("Add task", callback_data=f"prepacc_{item['meal_id']}_{item['rule_key']}"),
            InlineKeyboardButton("Dismiss", callback_data=f"prepno_{item['meal_id']}_{item['rule_key']}"),
        ]])
        await update.message.reply_text(
            f"{item['title']}\nFor {item['dish']} on {item['meal_date']}. "
            f"Reminder: {item['due_date']} {item['due_time']}.",
            reply_markup=keyboard,
        )


@owner_only
async def handle_prep_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meal_id, rule_key = query.data.split("_", 2)
    conn = context.bot_data["conn"]
    await query.answer()
    if todo_service.accept_prep(conn, int(meal_id), rule_key) is None:
        await query.edit_message_text("That suggestion no longer applies.")
        return
    await query.edit_message_text("Task added with a reminder. See /todo.")


@owner_only
async def handle_prep_dismiss(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, meal_id, rule_key = query.data.split("_", 2)
    todo_service.dismiss_prep(context.bot_data["conn"], int(meal_id), rule_key)
    await query.answer()
    await query.edit_message_text("Dismissed. I won't suggest this one again.")


def _grocery_week(args: list[str]) -> date:
    monday = todo_service.monday_of(date.today())
    return monday + timedelta(days=7) if args and args[0].lower() == "next" else monday


async def grocery(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    week = todo_service.build_grocery_list(conn, _grocery_week(context.args or []))
    if not week["items"]:
        extra = ""
        if week["no_ingredients"]:
            extra = f" {len(week['no_ingredients'])} planned meal(s) have no ingredient list yet (run /scan_ingredienti_IT)."
        await update.message.reply_text(f"No groceries for {week['week_start']} - {week['week_end']}.{extra}")
        return

    lines = [f"Groceries {week['week_start']} - {week['week_end']} ({week['meal_count']} meals)"]
    for number, item in enumerate(week["items"], start=1):
        mark = "☑" if item["checked"] else "☐"
        quantities = f": {' + '.join(item['quantities'])}" if item["quantities"] else ""
        lines.append(f"{mark} {number}. {item['name']}{quantities}")
    if week["no_ingredients"]:
        lines.append("\nNo ingredient list for: " + ", ".join(m["dish"] for m in week["no_ingredients"]))
    lines.append("\nTick or untick an item with /grocery_tick <number>.")
    for chunk in chunk_message("\n".join(lines)):
        await update.message.reply_text(chunk)


async def grocery_tick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = context.bot_data["conn"]
    args = context.args or []
    if not args or not args[0].isdigit():
        await update.message.reply_text("Usage: /grocery_tick <number> [next] - the number is shown in /grocery.")
        return

    week = todo_service.build_grocery_list(conn, _grocery_week(args[1:]))
    number = int(args[0])
    if not 1 <= number <= len(week["items"]):
        await update.message.reply_text(f"There is no item {number}. /grocery shows the list.")
        return

    item = week["items"][number - 1]
    todo_service.set_grocery_checked(conn, week["week_start"], item["key"], not item["checked"])
    await update.message.reply_text(f"{'☑' if not item['checked'] else '☐'} {item['name']}")


async def send_todo_reminders(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Job (every minute): messages each person for their tasks whose reminder is due."""
    conn = context.bot_data["conn"]
    fallback = OWNER_TELEGRAM_ID or next(iter(ALLOWED_TELEGRAM_IDS), None)
    for todo in todo_service.due_reminders(conn):
        chat_id = todo["user_id"] or fallback
        if chat_id is None:
            continue
        when = todo["due_date"] + (f" {todo['due_time']}" if todo["due_time"] else "")
        text = f"⏰ {todo['title']} (due {when})"
        if todo["notes"]:
            text += f"\n{todo['notes']}"
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Done", callback_data=f"tododone_{todo['id']}")]])
        try:
            await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=keyboard)
        except Exception:
            logger.exception("Could not send reminder for task %s", todo["id"])
            continue
        todo_service.mark_reminded(conn, todo["id"])
