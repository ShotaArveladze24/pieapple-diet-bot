"""Recipe library: list, search, add and edit (names, links, nutrition, cooking info)."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request

import ingredient_service
import meal_service
import owner
import recipe_service
from web.deps import flash, get_conn, page_deps, post_deps, redirect, render

router = APIRouter()
LANGS = (("it", "Italian"), ("es", "Spanish"), ("en", "English"))


@router.get("/recipes", dependencies=page_deps)
def recipe_list(request: Request, q: str = "", conn=Depends(get_conn)):
    needle = q.strip().casefold()
    recipes = [
        r for r in recipe_service.list_all_recipes(conn)
        if not needle or needle in " ".join(str(r[c] or "") for c in ("name", "name_it", "name_es", "name_en")).casefold()
    ]
    return render(request, "recipes.html", active="recipes", recipes=recipes, q=q)


@router.post("/recipes/add", dependencies=post_deps)
def recipe_add(request: Request, name: str = Form(""), conn=Depends(get_conn)):
    name = name.strip()
    if not name:
        flash(request, "Give the recipe a name.", "error")
        return redirect("/recipes")
    recipe_id, is_new = recipe_service.get_or_create_recipe(conn, name)
    flash(request, "Recipe added." if is_new else "That recipe already exists - opened it for you.")
    return redirect(f"/recipes/{recipe_id}")


@router.get("/recipes/{recipe_id}", dependencies=page_deps)
def recipe_view(request: Request, recipe_id: int, conn=Depends(get_conn)):
    recipe = recipe_service.get_recipe(conn, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404)
    return render(
        request, "recipe.html", active="recipes", recipe=recipe, langs=LANGS,
        ingredients_it=ingredient_service.list_recipe_ingredients_it(conn, recipe_id),
        difficulty_labels=recipe_service.DIFFICULTY_LABELS,
        planned=[m for m in meal_service.list_meals_for_recipe(conn, recipe_id) if m["user_id"] == owner.current()][:10],
    )


def _int_or_none(raw: str, field: str, low: int, high: int) -> int | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{field} must be a whole number.") from None
    if not low <= value <= high:
        raise ValueError(f"{field} must be between {low} and {high}.")
    return value


def _float_or_none(raw: str, field: str) -> float | None:
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{field} must be a number.") from None
    if value < 0:
        raise ValueError(f"{field} cannot be negative.")
    return value


@router.post("/recipes/{recipe_id}", dependencies=post_deps)
async def recipe_save(request: Request, recipe_id: int, conn=Depends(get_conn)):
    recipe = recipe_service.get_recipe(conn, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404)
    form = await request.form()

    def field(name: str) -> str:
        return str(form.get(name, "")).strip()

    try:
        names = {lang: field(f"name_{lang}") or None for lang, _ in LANGS}
        links = {lang: field(f"link_{lang}") or None for lang, _ in LANGS}
        for lang, link in links.items():
            if link and not link.startswith(("http://", "https://")):
                raise ValueError(f"The {lang.upper()} link must start with http:// or https://.")

        nutrition = [field("calories"), field("protein"), field("carbs"), field("fat")]
        nutrition_set = any(nutrition)
        if nutrition_set and not all(nutrition):
            raise ValueError("Fill in all four nutrition values (calories, protein, carbs, fat) or leave all blank.")
        if nutrition_set:
            calories = _int_or_none(nutrition[0], "Calories", 0, 2000)
            protein = _float_or_none(nutrition[1], "Protein")
            carbs = _float_or_none(nutrition[2], "Carbs")
            fat = _float_or_none(nutrition[3], "Fat")

        difficulty = _int_or_none(field("difficulty"), "Difficulty", 0, 4)
        prep = _int_or_none(field("prep"), "Prep time", 0, 1440)
        cook = _int_or_none(field("cook"), "Cook time", 0, 1440)
        oven = _int_or_none(field("oven"), "Oven temperature", 0, 500)
        rating = _int_or_none(field("rating"), "Rating", 1, 10)
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/recipes/{recipe_id}")

    for lang, _ in LANGS:
        recipe_service.set_name_for_language(conn, recipe_id, lang, names[lang])
        recipe_service.set_link_for_language(conn, recipe_id, lang, links[lang])
    if nutrition_set:
        recipe_service.update_nutrition_per_100g(conn, recipe_id, calories, protein, carbs, fat)
    recipe_service.set_difficulty(conn, recipe_id, difficulty)
    recipe_service.set_prep_time_minutes(conn, recipe_id, prep)
    recipe_service.set_cook_time_minutes(conn, recipe_id, cook)
    recipe_service.set_oven_temperature_c(conn, recipe_id, oven)
    recipe_service.set_rating(conn, recipe_id, rating)
    recipe_service.update_notes(conn, recipe_id, field("notes") or None)
    flash(request, "Recipe saved.")
    return redirect(f"/recipes/{recipe_id}")
