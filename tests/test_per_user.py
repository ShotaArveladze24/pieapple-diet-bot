"""Every person has their own plan; the recipe library is shared (owner.py)."""

import json
import sqlite3
from datetime import date

import pytest

import config
import db
import meal_service
import owner
import recipe_service
import todo_service
from handlers import upload
from tests.test_diet_web import ANNA, BOB, as_user, hub_app, post, shared  # noqa: F401  (fixtures)


def _plan(conn, user, day, code, dish):
    with owner.as_user(user):
        return meal_service.add_meal(conn, meal_service.get_or_create_manual_plan(conn), day, code, dish)


def test_plans_days_off_tasks_and_groceries_are_personal(shared):
    today = date.today().isoformat()
    anna_lunch = _plan(shared, ANNA, today, "LUN", "Pasta")
    _plan(shared, BOB, today, "LUN", "Insalata")

    with owner.as_user(ANNA):
        assert [m["dish_name"] for m in meal_service.list_meals_for_date(shared, today)] == ["Pasta"]
        meal_service.mark_day_off(shared, today)
        todo_service.add_todo(shared, "Buy basil")
        todo_service.set_grocery_checked(shared, "2026-12-07", "pasta", True)
        assert meal_service.get_own_meal(shared, anna_lunch) is not None
    with owner.as_user(BOB):
        assert [m["dish_name"] for m in meal_service.list_meals_for_date(shared, today)] == ["Insalata"]
        assert not meal_service.is_day_off(shared, today)
        assert todo_service.list_open(shared) == []
        assert meal_service.get_own_meal(shared, anna_lunch) is None  # someone else's meal
        # The same slot is free in Bob's plan even though Anna has a lunch there
        assert meal_service.get_meal_by_date_type(shared, today, "DIN") is None
        meal_service.mark_day_off(shared, today)  # same date, separate row
    with owner.as_user(ANNA):
        assert [t["title"] for t in todo_service.list_open(shared)] == ["Buy basil"]
        meal_service.unmark_day_off(shared, today)
    with owner.as_user(BOB):
        assert meal_service.is_day_off(shared, today)


def test_web_pages_show_only_the_users_plan_and_refuse_other_meals(hub_app, shared):
    today = date.today().isoformat()
    anna_meal = _plan(shared, ANNA, today, "DIN", "Risotto di Anna")
    _plan(shared, BOB, today, "DIN", "Zuppa di Bob")

    anna, bob = as_user(hub_app, ANNA, "Anna"), as_user(hub_app, BOB, "Bob")
    assert "Risotto di Anna" in anna.get("/plan").text and "Zuppa di Bob" not in anna.get("/plan").text
    assert "Zuppa di Bob" in bob.get("/plan").text and "Risotto di Anna" not in bob.get("/plan").text
    # Bob cannot move or remove Anna's meal, nor log it
    assert post(bob, f"/plan/meal/{anna_meal}/remove").status_code == 404
    assert post(bob, f"/diet/meal/{anna_meal}/log", status="skipped").status_code == 404
    assert meal_service.get_meal(shared, anna_meal) is not None


def test_imported_plan_belongs_to_the_sender_and_reuses_known_recipes(shared):
    recipe_id = recipe_service.get_or_create_recipe(shared, "Pasta al pomodoro")[0]
    recipe_service.update_details(shared, recipe_id, ["Spaghetti 80 g", "Pomodoro"], "Cuoci la pasta.")
    recipe_service.update_nutrition(shared, recipe_id, 520, {"protein_g": 15})
    recipe_service.set_name_for_language(shared, recipe_id, "en", "Pasta with tomato")

    plan = {"language": "en", "days": [{"day_label": "Monday", "meals": [
        {"meal_type": "lunch", "dish_name": "Pasta with tomato"},  # known, by its English name
        {"meal_type": "dinner", "dish_name": "Brand new soup", "ingredients": ["Water"]},
    ]}]}
    with owner.as_user(BOB):
        lines, monday = upload.save_extracted_plan(shared, plan, "bob.pdf")
        meals = meal_service.list_meals_for_range(shared, monday, monday)
    assert {m["user_id"] for m in meals} == {BOB}
    lunch = next(m for m in meals if m["meal_code"] == "LUN")
    assert lunch["recipe_id"] == recipe_id
    assert json.loads(lunch["ingredients"]) == ["Spaghetti 80 g", "Pomodoro"]
    assert lunch["instructions"] == "Cuoci la pasta." and lunch["calories"] == 520
    assert any("taken from the library" in line for line in lines)
    dinner = next(m for m in meals if m["meal_code"] == "DIN")
    assert json.loads(dinner["ingredients"]) == ["Water"]  # its own details are kept
    with owner.as_user(ANNA):
        assert meal_service.list_meals_for_range(shared, monday, monday) == []


def test_existing_database_is_given_to_the_owner(monkeypatch):
    """A database from before per-person plans: everything becomes the owner's."""
    monkeypatch.setattr(config, "OWNER_TELEGRAM_ID", 42)
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE meal_types (code TEXT PRIMARY KEY, label_it TEXT NOT NULL, label_es TEXT NOT NULL,
                                 label_en TEXT NOT NULL, sort_order INTEGER NOT NULL);
        CREATE TABLE plans (id INTEGER PRIMARY KEY AUTOINCREMENT, source_filename TEXT NOT NULL,
                            source_language TEXT NOT NULL, week_start_date TEXT NOT NULL, uploaded_at TEXT);
        CREATE TABLE meals (id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL, date TEXT NOT NULL,
                            meal_code TEXT NOT NULL, dish_name TEXT NOT NULL, description TEXT, ingredients TEXT,
                            instructions TEXT, recipe_link TEXT, calories INTEGER, macros_json TEXT,
                            calendar_event_id TEXT, is_substitution INTEGER NOT NULL DEFAULT 0,
                            recipe_id INTEGER, created_at TEXT);
        CREATE TABLE days_off (date TEXT PRIMARY KEY, note TEXT, created_at TEXT);
        CREATE TABLE todos (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, notes TEXT,
                            kind TEXT NOT NULL DEFAULT 'free', meal_id INTEGER, due_date TEXT, due_time TEXT,
                            remind INTEGER NOT NULL DEFAULT 0, reminded_at TEXT, done INTEGER NOT NULL DEFAULT 0,
                            done_at TEXT, created_at TEXT);
        CREATE TABLE grocery_checks (week_start TEXT NOT NULL, item_key TEXT NOT NULL, PRIMARY KEY (week_start, item_key));
        INSERT INTO plans (source_filename, source_language, week_start_date) VALUES ('old.pdf', 'it', '2026-11-30');
        INSERT INTO meals (plan_id, date, meal_code, dish_name) VALUES (1, '2026-12-01', 'LUN', 'Old pasta');
        INSERT INTO days_off (date, note) VALUES ('2026-12-02', 'party');
        INSERT INTO todos (title) VALUES ('Old task');
        INSERT INTO grocery_checks VALUES ('2026-11-30', 'pasta');
    """)
    db.init_db(conn)
    db.init_db(conn)  # runs once only
    with owner.as_user(42):
        assert [m["dish_name"] for m in meal_service.list_meals_for_date(conn, "2026-12-01")] == ["Old pasta"]
        assert meal_service.is_day_off(conn, "2026-12-02")
        assert [t["title"] for t in todo_service.list_open(conn)] == ["Old task"]
        assert todo_service.build_grocery_list(conn, date(2026, 11, 30)) is not None
        assert conn.execute("SELECT user_id FROM grocery_checks").fetchone()[0] == 42
    with owner.as_user(7):
        assert meal_service.list_meals_for_date(conn, "2026-12-01") == []
        assert not meal_service.is_day_off(conn, "2026-12-02")


@pytest.fixture(autouse=True)
def _reset_owner_context():
    yield
    assert owner._current.get() is None  # every as_user() block was closed
