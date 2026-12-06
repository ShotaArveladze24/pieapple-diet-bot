"""Everything the 'Recipe' view of a planned meal needs, independent of Telegram so the
bot's Recipe button and the web app show exactly the same thing.

The `meals` row is often thin (dish_name only); the richer data lives on the linked
`recipes` library row, so this resolves that link (relinking by name for older meals
that never got a recipe_id) and gathers ingredients, instructions, links and cooking
info from whichever source has them."""

import json
import sqlite3

import ingredient_service
import meal_service
import recipe_service
import settings_service

DEFAULT_LANGUAGE = "it"


def resolve_recipe(conn: sqlite3.Connection, meal: sqlite3.Row) -> sqlite3.Row | None:
    """The library recipe behind a meal. Older meals have no recipe_id: match by dish
    name (canonical or IT/ES/EN name) and persist the link so it sticks."""
    recipe = recipe_service.get_recipe(conn, meal["recipe_id"]) if meal["recipe_id"] else None
    if recipe is None:
        recipe = recipe_service.find_recipe_by_any_name(conn, meal["dish_name"])
        if recipe is not None:
            meal_service.set_recipe_id(conn, meal["id"], recipe["id"])
    return recipe


def extra_detail_lines(recipe: sqlite3.Row) -> list[str]:
    """Nutrition/cooking info/notes/rating that is actually set on the recipe;
    unset fields are omitted rather than shown as '(not set)'."""
    lines = []
    if recipe["calories_per_100g"] is not None:
        lines.append(
            "Nutrition (per 100g): "
            f"{recipe['calories_per_100g']} kcal, "
            f"fat {recipe['fat_per_100g_g']} g, "
            f"protein {recipe['protein_per_100g_g']} g, "
            f"carbs {recipe['carbs_per_100g_g']} g"
        )
    if recipe["difficulty"] is not None:
        lines.append(f"Difficulty: {recipe_service.DIFFICULTY_LABELS.get(recipe['difficulty'])}")
    if recipe["prep_time_minutes"] is not None:
        lines.append(f"Prep time: {recipe['prep_time_minutes']} min")
    if recipe["cook_time_minutes"] is not None:
        lines.append(f"Cook time: {recipe['cook_time_minutes']} min")
    if recipe["oven_temperature_c"] is not None:
        lines.append(f"Oven temperature: {recipe['oven_temperature_c']} °C")
    if recipe["rating"] is not None:
        lines.append(f"Rating: {recipe['rating']}/10")
    if recipe["notes"]:
        lines.append(f"Notes: {recipe['notes']}")
    return lines


def meal_ingredients(conn: sqlite3.Connection, meal: sqlite3.Row, recipe: sqlite3.Row | None) -> list[dict]:
    """Ingredients for a meal as [{"name", "quantity"}], from the first source that has
    any: the meal itself, the recipe's legacy list, then the scanned Italian ingredients."""
    if meal["ingredients"]:
        return [_legacy_item(item) for item in json.loads(meal["ingredients"])]
    if recipe is not None and recipe["ingredients"]:
        return [_legacy_item(item) for item in json.loads(recipe["ingredients"])]
    if recipe is not None:
        return [
            {"name": row["name"], "quantity": row["quantity"]}
            for row in ingredient_service.list_recipe_ingredients_it(conn, recipe["id"])
        ]
    return []


def _legacy_item(item) -> dict:
    if isinstance(item, dict):
        return {"name": str(item.get("name", "")).strip(), "quantity": item.get("quantity")}
    return {"name": str(item).strip(), "quantity": None}


def build_meal_details(conn: sqlite3.Connection, meal: sqlite3.Row) -> dict:
    """Returns {"recipe", "ingredients", "instructions", "link", "links", "extra"}.
    `links` is [(label, url)] for every http(s) link on the recipe; `link` is the single
    display link (content-language first, then IT > ES > EN, then the meal's own)."""
    recipe = resolve_recipe(conn, meal)
    ingredients = meal_ingredients(conn, meal, recipe)

    instructions = meal["instructions"]
    if not instructions and recipe is not None and recipe["instructions"]:
        instructions = recipe["instructions"]

    language = settings_service.get_content_language(conn) or DEFAULT_LANGUAGE
    link = recipe_service.pick_display_link(recipe, language) if recipe is not None else None
    if not link:
        link = meal["recipe_link"]

    links = []
    if recipe is not None:
        for column, label in (("link_it", "Open (IT)"), ("link_es", "Open (ES)"), ("link_en", "Open (EN)")):
            url = recipe[column]
            if url and url.startswith(("http://", "https://")):
                links.append((label, url))

    return {
        "recipe": recipe,
        "ingredients": ingredients,
        "instructions": instructions,
        "link": link,
        "links": links,
        "extra": extra_detail_lines(recipe) if recipe is not None else [],
    }


def format_ingredient(item: dict) -> str:
    return f"{item['name']} - {item['quantity']}" if item.get("quantity") else item["name"]
