import asyncio
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import meal_service
import recipe_service
import ingredient_service
import todo_service
from handlers import todo


def _update():
    message = SimpleNamespace(reply_text=AsyncMock())
    return SimpleNamespace(message=message), message


def _ctx(conn, args=None):
    return SimpleNamespace(bot_data={"conn": conn}, args=args or [], bot=SimpleNamespace(send_message=AsyncMock()))


def test_todo_add_parses_fields(conn):
    update, message = _update()
    ctx = _ctx(conn, "Buy basil | 2026-12-08 | 17:30 | fresh".split(" "))
    asyncio.run(todo.todo_add(update, ctx))
    task = todo_service.list_open(conn)[0]
    assert (task["title"], task["due_date"], task["due_time"], task["notes"], task["remind"]) == (
        "Buy basil", "2026-12-08", "17:30", "fresh", 1,
    )
    assert "Task added" in message.reply_text.call_args.args[0]


def test_todo_add_date_and_time_in_one_field_and_errors(conn):
    update, message = _update()
    asyncio.run(todo.todo_add(update, _ctx(conn, "Call | 2026-12-08 09:00".split(" "))))
    assert todo_service.list_open(conn)[0]["due_time"] == "09:00"

    asyncio.run(todo.todo_add(update, _ctx(conn, "Bad | tomorrow".split(" "))))
    assert "not a valid date" in message.reply_text.call_args.args[0]
    assert len(todo_service.list_open(conn)) == 1

    asyncio.run(todo.todo_add(update, _ctx(conn, [])))
    assert "Usage" in message.reply_text.call_args.args[0]


def test_grocery_command_and_tick(conn):
    monday = todo_service.monday_of(date.today())
    recipe_id = recipe_service.get_or_create_recipe(conn, "Riso")[0]
    ingredient_service.set_recipe_ingredients_it(conn, recipe_id, [{"name": "Riso", "quantity": "300 g"}])
    plan_id = meal_service.get_or_create_manual_plan(conn)
    meal_service.add_meal(conn, plan_id, monday.isoformat(), "LUN", "Riso")

    update, message = _update()
    asyncio.run(todo.grocery(update, _ctx(conn)))
    assert "☐ 1. Riso: 300 g" in message.reply_text.call_args.args[0]

    asyncio.run(todo.grocery_tick(update, _ctx(conn, ["1"])))
    asyncio.run(todo.grocery(update, _ctx(conn)))
    assert "☑ 1. Riso" in message.reply_text.call_args.args[0]

    asyncio.run(todo.grocery_tick(update, _ctx(conn, ["9"])))
    assert "no item 9" in message.reply_text.call_args.args[0]


def test_reminder_job_sends_once(conn, monkeypatch):
    monkeypatch.setattr(todo, "OWNER_TELEGRAM_ID", 4242)
    todo_service.add_todo(conn, "Defrost", due_date="2000-01-01", due_time="09:00", remind=True)
    ctx = _ctx(conn)
    asyncio.run(todo.send_todo_reminders(ctx))
    asyncio.run(todo.send_todo_reminders(ctx))
    assert ctx.bot.send_message.await_count == 1
    assert ctx.bot.send_message.call_args.kwargs["chat_id"] == 4242
    assert "Defrost" in ctx.bot.send_message.call_args.kwargs["text"]


def test_reminder_not_marked_when_send_fails(conn, monkeypatch):
    monkeypatch.setattr(todo, "OWNER_TELEGRAM_ID", 4242)
    todo_service.add_todo(conn, "Defrost", due_date="2000-01-01", remind=True)
    ctx = _ctx(conn)
    ctx.bot.send_message.side_effect = RuntimeError("network down")
    asyncio.run(todo.send_todo_reminders(ctx))
    assert len(todo_service.due_reminders(conn, datetime.now())) == 1  # retried next minute
