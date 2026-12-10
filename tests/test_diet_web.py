"""Web app behind Pineapple Hub, diet tracking pages and the web versions of bot commands."""

import json
import re
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import ai_queue_service
import config
import db
import diet_service
import meal_service
import owner
import recipe_service
from web.app import create_app

SECRET = "hub-link-key"
ANNA, BOB = 555, 666
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class KeepOpen:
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
def hub_app(shared, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "HUB_SECRET", SECRET)
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:TEST")
    monkeypatch.setattr(config, "OWNER_TELEGRAM_ID", 42)
    monkeypatch.setattr(config, "WEB_COOKIE_SECURE", False)
    monkeypatch.setattr(config, "MEAL_PHOTOS_DIR", str(tmp_path / "photos"))
    for name in ("REQUESTS_DIR", "RESPONSES_DIR", "LOG_DIR"):
        monkeypatch.setattr(ai_queue_service, name, tmp_path / "queue" / name.lower())
    return create_app(conn_factory=lambda: KeepOpen(shared), session_secret="s" * 32)


def as_user(app, user_id=ANNA, name="Anna", admin=False):
    client = TestClient(app)
    client.headers.update({"x-hub-secret": SECRET, "x-hub-user": str(user_id), "x-hub-name": name,
                           "x-hub-admin": "1" if admin else "0"})
    return client


def csrf(client) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', client.get("/more").text).group(1)


def post(client, url, files=None, **fields):
    fields["csrf"] = csrf(client)
    return client.post(url, data=fields, files=files, follow_redirects=False)


def queued(tmp_path) -> list[dict]:
    folder = tmp_path / "queue" / "requests_dir"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))] if folder.exists() else []


# ------------------------------------------------------------------ hub mode

def test_hub_mode_refuses_requests_without_the_link_key(hub_app):
    client = TestClient(hub_app)
    for path in ("/", "/plan", "/diet", "/login"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 403 and response.headers["x-hub-required"] == "1", path
    response = client.get("/plan", headers={"x-hub-secret": "wrong"}, follow_redirects=False)
    assert response.status_code == 403
    assert client.get("/static/app.css").status_code == 200


def test_hub_user_gets_pages_and_switch_button(hub_app):
    client = as_user(hub_app)
    html = client.get("/plan").text
    assert 'href="/hub"' in html and "🔀 Apps" in html and 'class="tabbar"' in html
    assert client.get("/login", follow_redirects=False).headers["location"] == "/hub/login"
    response = post(client, "/logout")
    assert response.headers["location"] == "/hub/logout"


def test_admin_without_telegram_id_counts_as_owner(hub_app, shared):
    client = as_user(hub_app, user_id=0, name="Admin", admin=True)
    post(client, "/diet/water", day=date.today().isoformat(), ml="250")
    assert diet_service.water(shared, 42, date.today().isoformat()) == 250


# ------------------------------------------------------------------ diet

def _meal(conn, day, code="LUN", name="Pasta al pomodoro", kcal=None, user=ANNA):
    with owner.as_user(user):
        plan_id = meal_service.get_or_create_manual_plan(conn)
    meal_id = meal_service.add_meal(conn, plan_id, day, code, name)
    if kcal:
        meal_service.update_nutrition(conn, meal_id, kcal, {"protein_g": 15, "carbs_g": 80, "fat_g": 10})
    return meal_id


def test_day_page_totals_meal_logging_and_food(hub_app, shared):
    today = date.today().isoformat()
    lunch = _meal(shared, today, "LUN", kcal=600)
    dinner = _meal(shared, today, "DIN", name="Zuppa")
    client = as_user(hub_app)
    post(client, "/diet/regime", daily_kcal="2000", protein_g="100", carbs_g="250", fat_g="60", water_ml="2000")

    html = client.get("/diet").text
    assert "Pasta al pomodoro" in html and "600 kcal" in html and "Nutrition unknown" in html
    assert "<strong>600</strong> / 2000 kcal" in html and "without nutrition data" in html

    post(client, f"/diet/meal/{dinner}/nutrition", kcal="350", protein="12", carbs="40", fat="9")
    post(client, f"/diet/meal/{lunch}/log", status="skipped")
    post(client, "/diet/food", day=today, description="Apple", meal_code="SNK", kcal="80")
    summary = diet_service.day_summary(shared, ANNA, today)
    assert summary["totals"]["kcal"] == 350 + 80  # the skipped lunch does not count
    assert [m["status"] for m in summary["meals"]] == ["skipped", None]

    post(client, f"/diet/meal/{lunch}/log", status="eaten_as_planned")
    assert diet_service.day_summary(shared, ANNA, today)["totals"]["kcal"] == 600 + 350 + 80
    response = post(client, f"/diet/meal/{lunch}/log", status="bogus")
    assert response.status_code == 404


def test_food_and_measurements_are_personal(hub_app, shared):
    today = date.today().isoformat()
    anna, bob = as_user(hub_app), as_user(hub_app, BOB, "Bob")
    post(anna, "/diet/food", day=today, description="Cioccolato", kcal="200")
    post(anna, "/diet/body", day=today, weight_kg="70.5")
    assert "Cioccolato" not in bob.get("/diet").text
    assert "70.5" not in bob.get("/diet/body").text
    food_id = diet_service.list_food(shared, ANNA, today)[0]["id"]
    assert post(bob, f"/diet/food/{food_id}/delete").status_code == 404
    entry_id = diet_service.list_body(shared, ANNA)[0]["id"]
    assert post(bob, f"/diet/body/{entry_id}/delete").status_code == 404
    assert post(anna, f"/diet/food/{food_id}/delete").status_code == 303
    assert diet_service.list_food(shared, ANNA, today) == []


def test_water_is_clamped(hub_app, shared):
    client = as_user(hub_app)
    today = date.today().isoformat()
    post(client, "/diet/water", day=today, ml="500")
    post(client, "/diet/water", day=today, ml="-2000")
    assert diet_service.water(shared, ANNA, today) == 0
    assert "of 2.0 l" in client.get("/diet").text


def test_regime_validation_and_suggestion(hub_app, shared):
    client = as_user(hub_app)
    post(client, "/diet/regime", height_cm="999")
    assert "Height must be between" in client.get("/diet/regime").text
    post(client, "/diet/body", weight_kg="80")
    post(client, "/diet/regime", sex="f", birth_year=str(date.today().year - 40), height_cm="165",
         activity="light", pace="lose", target_weight_kg="70", use_suggestion="1",
         rules="No sugar in coffee", avoid="fried food, alcohol")
    goals = diet_service.get_goals(shared, ANNA)
    # Mifflin-St Jeor: 10*80 + 6.25*165 - 5*40 - 161 = 1470.25; x1.375 = 2021.6; -550 = 1471.6
    assert goals["daily_kcal"] == 1470 and goals["protein_g"] == 144
    assert goals["water_ml"] == 2600
    html = client.get("/diet").text
    assert "No sugar in coffee" in html and "🚫 alcohol" in html
    assert "Suggested: 1470 kcal" in client.get("/diet/regime").text


def test_suggestion_floor_and_missing_data():
    goals = {"sex": "f", "birth_year": 1950, "height_cm": 150, "activity": "sedentary", "pace": "lose_fast"}
    assert diet_service.suggest(goals, 45, today=date(2026, 1, 1))["kcal"] == 1200
    assert diet_service.suggest({"sex": "m"}, 80) is None


def test_body_chart_progress_and_weekly_table(hub_app, shared):
    client = as_user(hub_app)
    start = date.today() - timedelta(days=21)
    post(client, "/diet/regime", start_date=start.isoformat(), target_weight_kg="75", daily_kcal="1800")
    for i, kg in enumerate((80, 79.2, 78.5, 78)):
        post(client, "/diet/body", day=(start + timedelta(days=7 * i)).isoformat(), weight_kg=str(kg))
    html = client.get("/diet/body").text
    assert "<svg" in html and "chart-target" in html and "40% of the way" in html
    progress = diet_service.weight_progress(shared, ANNA, diet_service.get_goals(shared, ANNA))
    assert progress["change"] == -2.0 and progress["to_go"] == 3.0
    meal = _meal(shared, date.today().isoformat(), kcal=700)
    meal_service.log_consumption(shared, meal, "eaten_as_planned")
    weeks = diet_service.weekly_progress(shared, ANNA, 4)
    assert weeks[0]["adherence"] == 100 and weeks[0]["avg_kcal"] == 700 and weeks[0]["weight"] == 78
    assert weeks[0]["weight_change"] == -0.5
    assert "100%" in client.get("/diet/progress").text
    post(client, "/diet/body", day="not-a-date", weight_kg="70")
    assert "use a date like" in client.get("/diet/body").text


# ------------------------------------------------------------------ bot commands on the web

def test_scan_buttons_queue_requests_for_the_user(hub_app, shared, tmp_path):
    rid = recipe_service.create_recipe(shared, "Risotto")
    client = as_user(hub_app)
    post(client, f"/recipes/{rid}/scan")
    requests = queued(tmp_path)
    assert len(requests) == 1 and requests[0]["type"] == "scan_recipe" and requests[0]["chat_id"] == ANNA
    post(client, "/tools/scan", scope="all")
    assert len(queued(tmp_path)) == 2
    post(client, "/tools/scan", scope="ingredients_it")
    assert "No saved recipes have an Italian link" in client.get("/manage").text
    assert post(client, "/tools/scan", scope="bogus").status_code == 404


def test_pdf_import_queues_extraction(hub_app, tmp_path, monkeypatch):
    import pdf_extractor

    monkeypatch.setattr(pdf_extractor, "extract_text", lambda path: "Lunedi: pasta")
    client = as_user(hub_app)
    post(client, "/tools/import-pdf", files={"pdf": ("week.pdf", b"%PDF-1.4 fake", "application/pdf")})
    requests = queued(tmp_path)
    assert requests[0]["type"] == "extract_plan" and requests[0]["payload"]["pdf_text"] == "Lunedi: pasta"
    assert requests[0]["payload"]["source_filename"] == "week.pdf"
    post(client, "/tools/import-pdf", files={"pdf": ("x.pdf", b"not a pdf", "application/pdf")})
    assert "not a PDF" in client.get("/manage").text


def test_clean_titles(hub_app, shared):
    meal_id = _meal(shared, date.today().isoformat(), name="Pollo VER LINK")
    client = as_user(hub_app)
    post(client, "/tools/clean-titles")
    assert meal_service.get_meal(shared, meal_id)["dish_name"] == "Pollo"


def test_meal_photos_upload_view_delete(hub_app, shared, tmp_path):
    anna, bob = as_user(hub_app), as_user(hub_app, BOB, "Bob")
    post(anna, "/photos", files={"photo": ("lunch.png", PNG, "image/png")})
    row = shared.execute("SELECT * FROM meal_photos").fetchone()
    assert row["telegram_user_id"] == ANNA
    response = anna.get(f"/photos/{row['id']}/file")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    assert bob.get(f"/photos/{row['id']}/file").status_code == 404
    post(anna, "/photos", files={"photo": ("x.svg", b"<svg onload=alert(1)>", "image/svg+xml")})
    assert "Use a JPEG, PNG or WebP" in anna.get("/photos").text
    assert post(bob, f"/photos/{row['id']}/delete").status_code == 404
    post(anna, f"/photos/{row['id']}/delete")
    assert shared.execute("SELECT COUNT(*) FROM meal_photos").fetchone()[0] == 0


def test_settings_link_sources_and_ingredients_page(hub_app, shared):
    import settings_service

    client = as_user(hub_app)
    post(client, "/settings", language="es", link_mode="restricted")
    assert settings_service.get_link_search_mode(shared) == "restricted"
    assert settings_service.get_content_language(shared) == "es"
    assert client.get("/ingredients").status_code == 200
    for path in ("/diet", "/diet/regime", "/diet/body", "/diet/progress", "/photos", "/manage", "/more"):
        assert client.get(path).status_code == 200, path
