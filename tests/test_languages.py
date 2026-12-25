"""The web pages in Italian and Spanish: nothing missing, and the language of the hub is followed."""

from datetime import date
from pathlib import Path

import pytest

import diet_service
import meal_service
import recipe_service
from tests.test_web import OWNER, _login_params, client, shared  # noqa: F401
from web import deps, i18n, more, recipes

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def back_to_english():
    yield
    i18n.use("en")


def test_every_text_is_translated():
    import todo_service

    labels = [*[x for _, _, x in deps.TABS], *[x for _, x in diet_service.ACTIVITY.values()],
              *[x for _, x in diet_service.PACE.values()], *diet_service.STATUS_LABELS.values(),
              *recipe_service.DIFFICULTY_LABELS.values(), *[x for pair in more.LINK_MODES.values() for x in pair],
              *[x for _, x in recipes.LANGS], *[r[1] for r in todo_service.PREP_RULES], "Open (IT)", "Open (ES)", "Open (EN)",
              "before today", "after today", "Energy", "Protein", "Carbohydrates", "Carbs", "Fat", "Calories", "Height", "Weight",
              "Target weight", "Daily energy", "Waist", "Body fat", "Water", "Year of birth", "Difficulty", "Prep time",
              "Cook time", "Oven temperature", "Rating", "Date", "Start date"]
    code = [f for f in (ROOT / "web").glob("*.py") if f.name != "i18n.py"]
    assert i18n.missing(sorted((ROOT / "web" / "templates").glob("*.html")), code, labels) == []
    unsaid = i18n.unsaid([*code, ROOT / "todo_service.py", ROOT / "meal_detail_service.py"],
                         {"flash", "ValueError", "LoginError", "HTTPException", "append", "msg", "return"})
    assert [x for x in unsaid if "text/html" not in x and "on X3 days" not in x] == []


def test_pages_follow_the_language(client, shared):  # noqa: F811
    client.get("/auth/telegram", params=_login_params())
    recipe_id, _ = recipe_service.get_or_create_recipe(shared, "Lasagne")
    today = date.today().isoformat()
    es = {"X-Hub-Lang": "es", "Accept-Language": "it"}
    import re
    token = re.search(r'name="csrf" value="([^"]+)"', client.get("/recipes").text).group(1)
    r = client.post("/plan/assign", data={"csrf": token, "meal_date": today, "meal_code": "LUN", "recipe_id": recipe_id}, headers=es)
    assert "Lasagne añadido a" in r.text and '<html lang="es">' in r.text and "Cambiar esta comida" in r.text
    meal = meal_service.list_meals_for_date(shared, today)[0]
    r = client.post(f"/diet/meal/{meal['id']}/log", data={"csrf": token, "status": "eaten_different"}, headers=es)
    assert "Lasagne registrado como otra cosa. Añade abajo" in r.text and "Energía" in r.text
    r = client.post("/tracking/log", data={"csrf": token, "meal_id": meal["id"], "answer": "yes", "rating": "7"}, headers=es)
    assert "Registrado Lasagne. Nota 7/10." in r.text
    r = client.post("/diet/food", data={"csrf": token, "description": "x", "kcal": "abc"}, headers=es)
    assert "Energía: escribe un número." in r.text
    r = client.post("/manage/clear", data={"csrf": token, "scope": "past", "confirm": "yes"}, headers=es)
    assert "comidas de días pasados" in r.text
    for page in ("/plan", "/plan?view=week", "/diet", "/diet/regime", "/diet/body", "/diet/progress", "/recipes", f"/recipes/{recipe_id}",
                 "/todo", "/grocery", "/more", "/tracking", "/manage", "/settings", "/photos", "/ingredients"):
        it = client.get(page, headers={"Accept-Language": "it-IT,it;q=0.9"})
        assert it.status_code == 200 and '<html lang="it">' in it.text and ">Spesa</a>" in it.text, page
    assert ">Groceries</a>" in client.get("/plan", headers={"X-Hub-Lang": "en", "Accept-Language": "it"}).text
