"""Plan views (day + week) and plan management (assign, replace, move, remove, day off)."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request

import meal_detail_service
import meal_service
import recipe_service
from handlers import replace_recipe
from web.deps import flash, get_conn, meal_labels, page_deps, post_deps, redirect, render, safe_next

router = APIRouter()
MEAL_CODES = ("BRE", "LUN", "DIN")


def _parse_day(value: str | None, default: date) -> date:
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


@router.get("/plan", dependencies=page_deps)
def plan(request: Request, day: str | None = None, view: str | None = None, conn=Depends(get_conn)):
    labels = meal_labels(conn)
    today = date.today()
    selected = _parse_day(day, today)

    if view == "week":
        monday = selected - timedelta(days=selected.weekday())
        sunday = monday + timedelta(days=6)
        meals = meal_service.list_meals_for_range(conn, monday.isoformat(), sunday.isoformat())
        days_off = set(meal_service.list_days_off_in_range(conn, monday.isoformat(), sunday.isoformat()))
        by_day = {}
        for meal in meals:
            by_day.setdefault(meal["date"], []).append(meal)
        week = [
            {"date": (monday + timedelta(days=i)), "meals": by_day.get((monday + timedelta(days=i)).isoformat(), []),
             "off": (monday + timedelta(days=i)).isoformat() in days_off}
            for i in range(7)
        ]
        return render(request, "plan_week.html", active="plan", labels=labels, week=week,
                      monday=monday, sunday=sunday, prev_week=(monday - timedelta(days=7)).isoformat(),
                      next_week=(monday + timedelta(days=7)).isoformat(), today_date=today)

    iso = selected.isoformat()
    meals = {m["meal_code"]: m for m in meal_service.list_meals_for_date(conn, iso)}
    rows = []
    for code in MEAL_CODES:
        meal = meals.get(code)
        rows.append({
            "code": code, "label": labels[code], "meal": meal,
            "details": meal_detail_service.build_meal_details(conn, meal) if meal is not None else None,
        })
    return render(
        request, "plan_day.html", active="plan", rows=rows, selected=selected, iso=iso,
        is_off=meal_service.is_day_off(conn, iso), recipes=recipe_service.list_all_recipes(conn),
        prev_day=(selected - timedelta(days=1)).isoformat(), next_day=(selected + timedelta(days=1)).isoformat(),
        today_date=today, tomorrow=(today + timedelta(days=1)).isoformat(),
    )


@router.post("/plan/assign", dependencies=post_deps)
async def assign(request: Request, meal_date: str = Form(...), meal_code: str = Form(...),
                 recipe_id: int = Form(...), next: str = Form(""), conn=Depends(get_conn)):
    recipe = recipe_service.get_recipe(conn, recipe_id)
    if recipe is None or meal_code not in MEAL_CODES:
        raise HTTPException(status_code=404)
    _parse_day_strict(meal_date)
    await replace_recipe.assign_recipe_to_slot(conn, meal_date, meal_code, recipe)
    flash(request, f"Added {recipe['name']} to {meal_labels(conn)[meal_code]} on {meal_date}.")
    return redirect(safe_next(next, f"/plan?day={meal_date}"))


@router.post("/plan/meal/{meal_id}/replace", dependencies=post_deps)
def replace(request: Request, meal_id: int, recipe_id: int = Form(...), next: str = Form(""), conn=Depends(get_conn)):
    meal = meal_service.get_own_meal(conn, meal_id)
    recipe = recipe_service.get_recipe(conn, recipe_id)
    if meal is None or recipe is None:
        raise HTTPException(status_code=404)
    meal_service.apply_recipe_choice(conn, meal_id, recipe, recipe_service.pick_display_link(recipe))
    flash(request, f"Replaced with {recipe['name']}.")
    return redirect(safe_next(next, f"/plan?day={meal['date']}"))


@router.post("/plan/meal/{meal_id}/move", dependencies=post_deps)
def move(request: Request, meal_id: int, new_date: str = Form(...), next: str = Form(""), conn=Depends(get_conn)):
    meal = meal_service.get_own_meal(conn, meal_id)
    if meal is None:
        raise HTTPException(status_code=404)
    _parse_day_strict(new_date)
    result = meal_service.reschedule_meal(conn, meal_id, new_date)
    flash(request, f"Moved to {new_date}." if result == "moved" else f"Swapped with the meal already on {new_date}.")
    return redirect(safe_next(next, f"/plan?day={new_date}"))


@router.post("/plan/meal/{meal_id}/remove", dependencies=post_deps)
def remove(request: Request, meal_id: int, next: str = Form(""), conn=Depends(get_conn)):
    meal = meal_service.get_own_meal(conn, meal_id)
    if meal is None:
        raise HTTPException(status_code=404)
    meal_service.delete_meal(conn, meal_id)
    flash(request, f"Removed {meal['dish_name']} from the plan.")
    return redirect(safe_next(next, f"/plan?day={meal['date']}"))


@router.post("/plan/day/{day}/off", dependencies=post_deps)
def day_off(request: Request, day: str, next: str = Form(""), conn=Depends(get_conn)):
    _parse_day_strict(day)
    meal_service.mark_day_off(conn, day)
    flash(request, f"{day} is now a day off. Its meals stay saved but are left out of reports and groceries.")
    return redirect(safe_next(next, f"/plan?day={day}"))


@router.post("/plan/day/{day}/on", dependencies=post_deps)
def day_on(request: Request, day: str, next: str = Form(""), conn=Depends(get_conn)):
    _parse_day_strict(day)
    meal_service.unmark_day_off(conn, day)
    flash(request, f"{day} is back on the plan.")
    return redirect(safe_next(next, f"/plan?day={day}"))


def _parse_day_strict(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=404) from None
