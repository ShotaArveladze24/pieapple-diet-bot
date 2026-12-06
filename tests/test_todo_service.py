from datetime import date, datetime

import pytest

import ingredient_service
import meal_service
import recipe_service
import todo_service

MONDAY = date(2026, 12, 7)  # a Monday


def _meal(conn, day, code, dish, ingredients=None, instructions=None):
    plan_id = meal_service.get_or_create_manual_plan(conn)
    return meal_service.add_meal(
        conn, plan_id, day.isoformat(), code, dish, ingredients=ingredients, instructions=instructions
    )


def test_add_and_complete_todo(conn):
    todo_id = todo_service.add_todo(conn, " Buy bread ", due_date="2026-12-08", due_time="09:30", remind=True)
    todo = todo_service.get_todo(conn, todo_id)
    assert todo["title"] == "Buy bread" and todo["remind"] == 1
    assert [t["id"] for t in todo_service.list_open(conn)] == [todo_id]

    todo_service.set_done(conn, todo_id, True)
    assert todo_service.list_open(conn) == []
    assert todo_service.list_done(conn)[0]["done_at"] is not None
    todo_service.set_done(conn, todo_id, False)
    assert todo_service.get_todo(conn, todo_id)["done_at"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "  "},
        {"title": "x", "due_date": "08/12/2026"},
        {"title": "x", "due_date": "2026-12-08", "due_time": "25:00"},
        {"title": "x", "due_time": "09:00"},
    ],
)
def test_invalid_todo_rejected(conn, kwargs):
    with pytest.raises(ValueError):
        todo_service.add_todo(conn, **kwargs)


def test_open_tasks_sorted_dated_first(conn):
    undated = todo_service.add_todo(conn, "later")
    late = todo_service.add_todo(conn, "b", due_date="2026-12-10")
    early = todo_service.add_todo(conn, "a", due_date="2026-12-08", due_time="10:00")
    assert [t["id"] for t in todo_service.list_open(conn)] == [early, late, undated]


def test_reminders_fire_once_when_due(conn):
    todo_id = todo_service.add_todo(conn, "Defrost", due_date="2026-12-08", due_time="19:00", remind=True)
    todo_service.add_todo(conn, "No reminder", due_date="2026-12-08", due_time="19:00", remind=False)

    assert todo_service.due_reminders(conn, datetime(2026, 12, 8, 18, 59)) == []
    due = todo_service.due_reminders(conn, datetime(2026, 12, 8, 19, 0))
    assert [t["id"] for t in due] == [todo_id]

    todo_service.mark_reminded(conn, todo_id)
    assert todo_service.due_reminders(conn, datetime(2026, 12, 9)) == []

    # Moving the due time re-arms it.
    todo_service.update_todo(conn, todo_id, "Defrost", None, "2026-12-09", "19:00", True)
    assert [t["id"] for t in todo_service.due_reminders(conn, datetime(2026, 12, 9, 20, 0))] == [todo_id]


def test_date_only_reminder_fires_at_eight(conn):
    todo_id = todo_service.add_todo(conn, "Call", due_date="2026-12-08", remind=True)
    assert todo_service.due_reminders(conn, datetime(2026, 12, 8, 7, 59)) == []
    assert [t["id"] for t in todo_service.due_reminders(conn, datetime(2026, 12, 8, 8, 0))] == [todo_id]


def test_prep_suggestion_accept_and_dismiss(conn):
    today = date(2026, 12, 7)
    meal_id = _meal(conn, date(2026, 12, 8), "DIN", "Salmone", ingredients=["Salmone surgelato"])
    plain = _meal(conn, date(2026, 12, 8), "LUN", "Insalata", ingredients=["Lattuga"])

    suggestions = todo_service.suggest_prep(conn, today)
    assert [(s["meal_id"], s["rule_key"]) for s in suggestions] == [(meal_id, "defrost")]
    assert suggestions[0]["due_date"] == "2026-12-07" and suggestions[0]["due_time"] == "19:00"
    assert plain not in [s["meal_id"] for s in suggestions]

    task_id = todo_service.accept_prep(conn, meal_id, "defrost", today)
    todo = todo_service.get_todo(conn, task_id)
    assert todo["kind"] == "meal_prep" and todo["meal_id"] == meal_id and todo["remind"] == 1
    assert todo_service.suggest_prep(conn, today) == []  # already accepted
    assert todo_service.accept_prep(conn, meal_id, "defrost", today) is None


def test_prep_dismissal_is_remembered_and_days_off_skipped(conn):
    today = date(2026, 12, 7)
    meal_id = _meal(conn, date(2026, 12, 8), "DIN", "Ceci", instructions="Mettere in ammollo i ceci")
    assert [s["rule_key"] for s in todo_service.suggest_prep(conn, today)] == ["soak"]
    todo_service.dismiss_prep(conn, meal_id, "soak")
    assert todo_service.suggest_prep(conn, today) == []

    other = _meal(conn, date(2026, 12, 9), "DIN", "Pollo", instructions="Far marinare il pollo")
    meal_service.mark_day_off(conn, "2026-12-09")
    assert todo_service.suggest_prep(conn, today) == []
    meal_service.unmark_day_off(conn, "2026-12-09")
    assert [s["meal_id"] for s in todo_service.suggest_prep(conn, today)] == [other]


def test_grocery_merges_by_name_and_lists_quantities(conn):
    pasta = recipe_service.get_or_create_recipe(conn, "Pasta")[0]
    ingredient_service.set_recipe_ingredients_it(
        conn, pasta, [{"name": "Pomodori", "quantity": "400 g"}, {"name": "Spaghetti", "quantity": "320 g"}]
    )
    soup = recipe_service.get_or_create_recipe(conn, "Zuppa")[0]
    ingredient_service.set_recipe_ingredients_it(conn, soup, [{"name": " pomodori ", "quantity": "200 g"}])

    m1 = _meal(conn, date(2026, 12, 7), "LUN", "Pasta")
    m2 = _meal(conn, date(2026, 12, 8), "DIN", "zuppa")  # relinked by name, case-insensitive
    _meal(conn, date(2026, 12, 9), "DIN", "Mystery dish")  # no recipe at all
    _meal(conn, date(2026, 12, 14), "DIN", "Next week")  # outside the week

    result = todo_service.build_grocery_list(conn, MONDAY)
    by_key = {item["key"]: item for item in result["items"]}
    assert set(by_key) == {"pomodori", "spaghetti"}
    assert by_key["pomodori"]["quantities"] == ["400 g", "200 g"]
    assert [m["dish"] for m in by_key["pomodori"]["meals"]] == ["Pasta", "zuppa"]
    assert result["no_ingredients"] == [{"dish": "Mystery dish", "date": "2026-12-09"}]
    assert result["meal_count"] == 3
    assert meal_service.get_meal(conn, m2)["recipe_id"] == soup and meal_service.get_meal(conn, m1)["recipe_id"] == pasta


def test_grocery_skips_days_off_and_persists_ticks(conn):
    recipe = recipe_service.get_or_create_recipe(conn, "Riso")[0]
    ingredient_service.set_recipe_ingredients_it(conn, recipe, [{"name": "Riso", "quantity": None}])
    _meal(conn, date(2026, 12, 7), "LUN", "Riso")
    _meal(conn, date(2026, 12, 8), "LUN", "Riso")
    meal_service.mark_day_off(conn, "2026-12-08")

    result = todo_service.build_grocery_list(conn, MONDAY)
    assert result["meal_count"] == 1 and result["items"][0]["quantities"] == []

    todo_service.set_grocery_checked(conn, "2026-12-07", "riso", True)
    assert todo_service.build_grocery_list(conn, MONDAY)["items"][0]["checked"] is True
    todo_service.set_grocery_checked(conn, "2026-12-07", "riso", False)
    assert todo_service.build_grocery_list(conn, MONDAY)["items"][0]["checked"] is False
    # Ticks are per week.
    todo_service.set_grocery_checked(conn, "2026-12-07", "riso", True)
    assert todo_service.build_grocery_list(conn, date(2026, 12, 14))["items"] == []


def test_deleting_a_meal_with_a_linked_task_is_not_blocked(conn):
    meal_id = _meal(conn, date(2026, 12, 8), "DIN", "Salmone surgelato")
    todo_service.add_todo(conn, "Defrost", kind="meal_prep", meal_id=meal_id)
    meal_service.delete_meal(conn, meal_id)
    assert todo_service.list_open(conn)[0]["meal_name"] is None
