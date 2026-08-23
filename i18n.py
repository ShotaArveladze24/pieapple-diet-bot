"""Bot interface strings. All notification/UI text is English regardless of the
source PDF's language, which only affects extracted dish names/ingredients.

Meal-type labels moved to meal_type_service.py (DB-backed, translated via the
meal_types table) since those follow the content-language setting, unlike this
fixed-English UI chrome."""

STRINGS = {
    "confirm_button": "Confirm",
    "recipe_button": "Recipe",
    "substitute_button": "I don't like it / Substitute",
    "nutrition_button": "Nutrition facts",
    "plan_saved": "Plan saved.",
    "no_meals_today": "No meals planned for today.",
}


def t(key: str, language: str = "en") -> str:
    return STRINGS[key]
