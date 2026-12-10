import re
import sqlite3
import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import config
import db
import ingredient_service
import meal_service
import recipe_service
import todo_service
from web import telegram_login
from web.app import create_app

BOT_TOKEN = "123456:TEST-TOKEN"
OWNER = 42


class KeepOpen:
    """Wraps the shared in-memory connection so the per-request close() is a no-op."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


@pytest.fixture
def shared():
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    db.init_db(conn)
    yield conn
    conn.close()


@pytest.fixture
def client(shared, monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setattr(config, "ALLOWED_TELEGRAM_IDS", {OWNER})
    monkeypatch.setattr(config, "OWNER_TELEGRAM_ID", OWNER)  # meals made in the tests are the owner's
    monkeypatch.setattr(config, "WEB_COOKIE_SECURE", False)
    app = create_app(conn_factory=lambda: KeepOpen(shared), session_secret="s" * 32)
    return TestClient(app)


def _login_params(user_id=OWNER, auth_date=None, token=BOT_TOKEN):
    data = {"id": str(user_id), "first_name": "Test", "auth_date": str(auth_date or int(time.time()))}
    data["hash"] = telegram_login.sign(data, token)
    return data


@pytest.fixture
def authed(client):
    response = client.get("/auth/telegram", params=_login_params(), follow_redirects=False)
    assert response.status_code == 303
    return client


def csrf(client) -> str:
    html = client.get("/more").text
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def post(client, url, **fields):
    fields["csrf"] = csrf(client)
    return client.post(url, data=fields, follow_redirects=False)


# ------------------------------------------------------------------ login

def test_pages_require_login(client):
    for path in ("/plan", "/recipes", "/todo", "/grocery", "/more", "/tracking", "/manage", "/settings"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login", path


def test_login_page_shows_telegram_widget(client):
    html = client.get("/login").text
    assert "telegram-widget.js" in html and 'data-telegram-login="PieappleDietBot"' in html


def test_valid_login_sets_session(client):
    response = client.get("/auth/telegram", params=_login_params(), follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/plan"
    assert client.get("/plan").status_code == 200


def test_login_rejects_tampered_hash(client):
    params = _login_params()
    params["id"] = "43"  # signed for 42, claims 43
    assert client.get("/auth/telegram", params=params).status_code == 401
    assert client.get("/plan", follow_redirects=False).status_code == 303


def test_login_rejects_wrong_bot_token(client):
    assert client.get("/auth/telegram", params=_login_params(token="999:OTHER")).status_code == 401


def test_login_rejects_expired(client):
    old = int(time.time()) - 2 * 86400
    assert client.get("/auth/telegram", params=_login_params(auth_date=old)).status_code == 401


def test_login_rejects_unauthorized_telegram_user(client):
    response = client.get("/auth/telegram", params=_login_params(user_id=7))
    assert response.status_code == 403 and "not authorized" in response.text
    assert client.get("/plan", follow_redirects=False).status_code == 303


def test_verify_unit():
    data = {"id": "1", "auth_date": "1000"}
    data["hash"] = telegram_login.sign(data, "t")
    assert telegram_login.verify(data, "t", now=1100) == 1
    with pytest.raises(telegram_login.LoginError):
        telegram_login.verify({"id": "1", "auth_date": "1000"}, "t", now=1100)  # no hash
    with pytest.raises(telegram_login.LoginError):
        telegram_login.verify(data, "t", max_age_seconds=10, now=1100)  # too old


def test_post_without_csrf_is_blocked(authed, shared):
    response = authed.post("/todo/add", data={"title": "x"}, follow_redirects=False)
    assert response.status_code == 403
    assert todo_service.list_open(shared) == []
    response = authed.post("/todo/add", data={"title": "x", "csrf": "wrong"}, follow_redirects=False)
    assert response.status_code == 403


def test_logout(authed):
    assert post(authed, "/logout").headers["location"] == "/login"
    assert authed.get("/plan", follow_redirects=False).status_code == 303


# ------------------------------------------------------------------ plan

def _meal(conn, day, code, dish):
    return meal_service.add_meal(conn, meal_service.get_or_create_manual_plan(conn), day.isoformat(), code, dish)


def test_plan_day_shows_meals_and_recipe_details(authed, shared):
    today = date.today()
    recipe_id = recipe_service.get_or_create_recipe(shared, "Pasta al pomodoro")[0]
    recipe_service.set_link_for_language(shared, recipe_id, "it", "https://example.com/pasta")
    ingredient_service.set_recipe_ingredients_it(shared, recipe_id, [{"name": "Spaghetti", "quantity": "320 g"}])
    _meal(shared, today, "LUN", "pasta al pomodoro")  # no recipe_id: must relink by name

    html = authed.get("/plan").text
    assert "pasta al pomodoro" in html and "Spaghetti" in html and "320 g" in html
    assert "https://example.com/pasta" in html
    assert "Nothing planned" in html  # breakfast and dinner are empty
    assert "<details" in html


def test_plan_week_and_bad_day_param(authed, shared):
    monday = date.today() - timedelta(days=date.today().weekday())
    _meal(shared, monday, "DIN", "Zuppa")
    assert "Zuppa" in authed.get("/plan?view=week").text
    assert authed.get("/plan?day=not-a-date").status_code == 200  # falls back to today


def test_assign_replace_move_remove(authed, shared):
    day = date.today() + timedelta(days=1)
    r1 = recipe_service.get_or_create_recipe(shared, "Risotto")[0]
    r2 = recipe_service.get_or_create_recipe(shared, "Frittata")[0]

    assert post(authed, "/plan/assign", meal_date=day.isoformat(), meal_code="DIN", recipe_id=r1).status_code == 303
    meal = meal_service.get_meal_by_date_type(shared, day.isoformat(), "DIN")
    assert meal["dish_name"] == "Risotto" and meal["recipe_id"] == r1

    post(authed, f"/plan/meal/{meal['id']}/replace", recipe_id=r2)
    assert meal_service.get_meal(shared, meal["id"])["dish_name"] == "Frittata"

    new_day = day + timedelta(days=2)
    post(authed, f"/plan/meal/{meal['id']}/move", new_date=new_day.isoformat())
    assert meal_service.get_meal(shared, meal["id"])["date"] == new_day.isoformat()

    post(authed, f"/plan/meal/{meal['id']}/remove")
    assert meal_service.get_meal(shared, meal["id"]) is None


def test_plan_actions_reject_bad_input(authed, shared):
    assert post(authed, "/plan/assign", meal_date="2026-12-08", meal_code="DIN", recipe_id=999).status_code == 404
    rid = recipe_service.get_or_create_recipe(shared, "X")[0]
    assert post(authed, "/plan/assign", meal_date="nope", meal_code="DIN", recipe_id=rid).status_code == 404
    assert post(authed, "/plan/assign", meal_date="2026-12-08", meal_code="ZZZ", recipe_id=rid).status_code == 404
    assert post(authed, "/plan/meal/999/remove").status_code == 404


def test_open_redirect_is_not_possible(authed, shared):
    day = date.today()
    meal_id = _meal(shared, day, "LUN", "Pasta")
    response = post(authed, f"/plan/meal/{meal_id}/remove", next="https://evil.example/x")
    assert response.headers["location"].startswith("/plan")
    meal_id = _meal(shared, day, "LUN", "Pasta")
    response = post(authed, f"/plan/meal/{meal_id}/remove", next="//evil.example")
    assert response.headers["location"].startswith("/plan")


def test_day_off_toggle(authed, shared):
    post(authed, "/plan/day/2026-12-09/off")
    assert meal_service.is_day_off(shared, "2026-12-09")
    assert "Day off" in authed.get("/plan?day=2026-12-09").text
    post(authed, "/plan/day/2026-12-09/on")
    assert not meal_service.is_day_off(shared, "2026-12-09")


# --------------------------------------------------------------- recipes

def test_recipe_add_search_and_edit(authed, shared):
    response = post(authed, "/recipes/add", name="Lasagne")
    recipe_id = int(response.headers["location"].rsplit("/", 1)[1])
    assert "Lasagne" in authed.get("/recipes?q=lasa").text
    assert "No recipe matches" in authed.get("/recipes?q=zzz").text

    response = post(
        authed, f"/recipes/{recipe_id}", name_it="Lasagne alla bolognese", name_es="", name_en="Lasagna",
        link_it="https://example.com/lasagne", link_es="", link_en="", calories="135", protein="7,5",
        carbs="14", fat="5", difficulty="2", prep="30", cook="45", oven="180", rating="9", notes="Sunday dish",
    )
    assert response.status_code == 303
    recipe = recipe_service.get_recipe(shared, recipe_id)
    assert recipe["name_it"] == "Lasagne alla bolognese" and recipe["link_it"] == "https://example.com/lasagne"
    assert (recipe["calories_per_100g"], recipe["protein_per_100g_g"]) == (135, 7.5)
    assert (recipe["difficulty"], recipe["prep_time_minutes"], recipe["oven_temperature_c"], recipe["rating"]) == (2, 30, 180, 9)
    assert recipe["notes"] == "Sunday dish" and recipe["name_es"] is None
    assert "Lasagne alla bolognese" in authed.get("/recipes").text or "Lasagne" in authed.get("/recipes").text


@pytest.mark.parametrize(
    "overrides",
    [
        {"link_it": "javascript:alert(1)"},
        {"calories": "100"},  # partial nutrition
        {"rating": "11"},
        {"prep": "abc"},
        {"difficulty": "9"},
    ],
)
def test_recipe_edit_validation(authed, shared, overrides):
    recipe_id = recipe_service.get_or_create_recipe(shared, "Pizza")[0]
    fields = dict(name_it="", name_es="", name_en="", link_it="", link_es="", link_en="", calories="", protein="",
                  carbs="", fat="", difficulty="", prep="", cook="", oven="", rating="", notes="keep me")
    fields.update(overrides)
    post(authed, f"/recipes/{recipe_id}", **fields)
    recipe = recipe_service.get_recipe(shared, recipe_id)
    assert recipe["notes"] is None  # nothing was saved
    assert recipe["link_it"] is None and recipe["rating"] is None


def test_recipe_not_found(authed):
    assert authed.get("/recipes/999").status_code == 404


def test_recipe_name_is_html_escaped(authed, shared):
    recipe_service.get_or_create_recipe(shared, "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in authed.get("/recipes").text


# ------------------------------------------------------------------ todo

def test_todo_flow(authed, shared):
    post(authed, "/todo/add", title="Buy basil", due_date="2026-12-08", due_time="17:30", notes="fresh", remind="1")
    task = todo_service.list_open(shared)[0]
    assert (task["title"], task["due_time"], task["remind"]) == ("Buy basil", "17:30", 1)
    assert "Buy basil" in authed.get("/todo").text and "Buy basil" in authed.get(f"/todo/{task['id']}").text

    post(authed, f"/todo/{task['id']}", title="Buy more basil", due_date="2026-12-09", due_time="", notes="", remind="")
    task = todo_service.get_todo(shared, task["id"])
    assert (task["title"], task["due_date"], task["due_time"], task["remind"]) == ("Buy more basil", "2026-12-09", None, 0)

    post(authed, f"/todo/{task['id']}/done", done="1")
    assert todo_service.list_open(shared) == [] and "Finished (1)" in authed.get("/todo").text
    post(authed, f"/todo/{task['id']}/done", done="0")
    assert len(todo_service.list_open(shared)) == 1

    post(authed, f"/todo/{task['id']}/delete")
    assert todo_service.get_todo(shared, task["id"]) is None


def test_todo_validation_and_clear_done(authed, shared):
    post(authed, "/todo/add", title="  ")
    post(authed, "/todo/add", title="x", due_date="31/12/2026")
    post(authed, "/todo/add", title="x", due_time="10:00")  # time without date
    assert todo_service.list_open(shared) == []

    task_id = todo_service.add_todo(shared, "old")
    todo_service.set_done(shared, task_id, True)
    post(authed, "/todo-clear-done")
    assert todo_service.list_done(shared) == []


def test_prep_suggestions_in_ui(authed, shared):
    tomorrow = date.today() + timedelta(days=1)
    meal_id = meal_service.add_meal(
        shared, meal_service.get_or_create_manual_plan(shared), tomorrow.isoformat(), "DIN", "Salmone",
        ingredients=["Salmone surgelato"],
    )
    assert "Defrost for Salmone" in authed.get("/todo").text
    post(authed, "/prep/accept", meal_id=meal_id, rule_key="defrost")
    task = todo_service.list_open(shared)[0]
    assert task["kind"] == "meal_prep" and task["remind"] == 1
    assert "Defrost for Salmone" in authed.get("/todo").text  # now listed as a task
    assert "Meal-prep ideas" not in authed.get("/todo").text  # and no longer a suggestion

    other = meal_service.add_meal(
        shared, meal_service.get_or_create_manual_plan(shared), tomorrow.isoformat(), "LUN", "Pollo",
        instructions="Far marinare il pollo",
    )
    post(authed, "/prep/dismiss", meal_id=other, rule_key="marinate")
    assert todo_service.suggest_prep(shared) == []


# --------------------------------------------------------------- grocery

def test_grocery_page_tick_and_reset(authed, shared):
    monday = todo_service.monday_of(date.today())
    for name, qty in (("Pasta", "320 g"), ("Zuppa", "1 l")):
        rid = recipe_service.get_or_create_recipe(shared, name)[0]
        ingredient_service.set_recipe_ingredients_it(shared, rid, [{"name": "Pomodori", "quantity": qty}])
    _meal(shared, monday, "LUN", "Pasta")
    _meal(shared, monday + timedelta(days=1), "DIN", "Zuppa")
    _meal(shared, monday + timedelta(days=2), "DIN", "Unknown dish")

    html = authed.get("/grocery").text
    assert "Pomodori" in html and "320 g + 1 l" in html
    assert "Unknown dish" in html and "Missing ingredient lists" in html

    response = authed.post(
        "/grocery/tick", data={"csrf": csrf(authed), "week_start": monday.isoformat(), "item_key": "pomodori", "checked": "1"},
        headers={"x-requested-with": "fetch"}, follow_redirects=False,
    )
    assert response.status_code == 204
    assert "In the basket (1)" in authed.get("/grocery").text

    post(authed, "/grocery/reset", week_start=monday.isoformat())
    assert "In the basket" not in authed.get("/grocery").text


def test_grocery_rejects_bad_week(authed):
    assert post(authed, "/grocery/tick", week_start="nope", item_key="x", checked="1").status_code == 404
    assert authed.get("/grocery?week=garbage").status_code == 200


# ------------------------------------------------- tracking and settings

def test_tracking_log_and_rating(authed, shared):
    monday = date.today() - timedelta(days=date.today().weekday())
    yesterday = max(monday - timedelta(days=1), date.today() - timedelta(days=1))
    rid = recipe_service.get_or_create_recipe(shared, "Riso")[0]
    meal_id = _meal(shared, yesterday, "LUN", "Riso")
    meal_service.set_recipe_id(shared, meal_id, rid)

    assert "Riso" in authed.get("/tracking").text
    post(authed, "/tracking/log", meal_id=meal_id, answer="yes", rating="8")
    assert recipe_service.get_recipe(shared, rid)["rating"] == 8
    assert shared.execute("SELECT status FROM consumption_log WHERE meal_id = ?", (meal_id,)).fetchone()[0] == "eaten_as_planned"
    assert post(authed, "/tracking/log", meal_id=999, answer="yes").status_code == 404


def test_manage_clear_requires_confirmation(authed, shared):
    _meal(shared, date.today() - timedelta(days=3), "LUN", "Old")
    _meal(shared, date.today() + timedelta(days=3), "LUN", "Future")
    post(authed, "/manage/clear", scope="past")  # not confirmed
    assert len(meal_service.list_meals_before(shared, date.today().isoformat())) == 1
    post(authed, "/manage/clear", scope="past", confirm="yes")
    assert meal_service.list_meals_before(shared, date.today().isoformat()) == []
    assert len(meal_service.list_meals_after(shared, date.today().isoformat())) == 1
    assert post(authed, "/manage/clear", scope="everything", confirm="yes").status_code == 404


def test_settings_language(authed, shared):
    post(authed, "/settings", language="es")
    import settings_service
    assert settings_service.get_content_language(shared) == "es"
    assert post(authed, "/settings", language="xx").status_code == 404
