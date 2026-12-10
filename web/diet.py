"""Diet: today's tracking (meals, extra food, water, totals), the regime (goals and rules),
body measurements and weekly progress. Web app only, personal to each user."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request

import diet_service
import meal_service
from web.deps import current_user_id, flash, get_conn, meal_labels, page_deps, post_deps, redirect, render, safe_next

router = APIRouter()


def _day(value: str | None) -> date:
    try:
        return date.fromisoformat(value) if value else date.today()
    except ValueError:
        return date.today()


def _num(value, label: str, low: float, high: float, integer: bool = False):
    text = str(value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{label}: type a number.") from None
    if not low <= number <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return int(round(number)) if integer else round(number, 1)


def _iso(value: str | None, label: str) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f"{label}: use a date like {date.today().isoformat()}.") from None


async def _form(request: Request) -> dict:
    form = await request.form()
    return {k: str(v).strip() for k, v in form.items()}


# ------------------------------------------------------------------ today

@router.get("/diet", dependencies=page_deps)
def diet_today(request: Request, day: str | None = None, conn=Depends(get_conn)):
    user_id = current_user_id(request)
    selected = _day(day)
    iso = selected.isoformat()
    summary = diet_service.day_summary(conn, user_id, iso)
    goals = summary["goals"]
    return render(request, "diet_today.html", active="diet", s=summary, selected=selected, iso=iso,
                  labels=meal_labels(conn), status_labels=diet_service.STATUS_LABELS,
                  prev_day=(selected - timedelta(days=1)).isoformat(),
                  next_day=(selected + timedelta(days=1)).isoformat(),
                  progress=diet_service.weight_progress(conn, user_id, goals),
                  avoid=diet_service.avoid_list(goals))


@router.post("/diet/meal/{meal_id}/log", dependencies=post_deps)
async def log_meal(request: Request, meal_id: int, conn=Depends(get_conn)):
    form = await _form(request)
    meal = meal_service.get_own_meal(conn, meal_id)
    status = form.get("status", "")
    if meal is None or status not in diet_service.STATUS_LABELS:
        raise HTTPException(status_code=404)
    meal_service.log_consumption(conn, meal_id, status, form.get("note") or None)
    text = {"eaten_as_planned": "on plan", "eaten_different": "as something else", "skipped": "as skipped"}[status]
    message = f"{meal['dish_name']} logged {text}."
    if status == "eaten_different":
        message += " Add what you ate below, so it counts."
    flash(request, message)
    return redirect(f"/diet?day={meal['date']}")


@router.post("/diet/meal/{meal_id}/nutrition", dependencies=post_deps)
async def meal_nutrition(request: Request, meal_id: int, conn=Depends(get_conn)):
    form = await _form(request)
    meal = meal_service.get_own_meal(conn, meal_id)
    if meal is None:
        raise HTTPException(status_code=404)
    try:
        kcal = _num(form.get("kcal"), "Energy", 0, 5000, integer=True)
        protein = _num(form.get("protein"), "Protein", 0, 500)
        carbs = _num(form.get("carbs"), "Carbohydrates", 0, 1000)
        fat = _num(form.get("fat"), "Fat", 0, 500)
        if kcal is None:
            raise ValueError("Type at least the energy (kcal).")
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/diet?day={meal['date']}")
    meal_service.update_nutrition(conn, meal_id, kcal, {"protein_g": protein, "carbs_g": carbs, "fat_g": fat})
    flash(request, f"Nutrition saved for {meal['dish_name']}.")
    return redirect(f"/diet?day={meal['date']}")


@router.post("/diet/food", dependencies=post_deps)
async def add_food(request: Request, conn=Depends(get_conn)):
    form = await _form(request)
    day = _day(form.get("day")).isoformat()
    description = form.get("description", "")[:200]
    try:
        if not description:
            raise ValueError("Write what you ate.")
        kcal = _num(form.get("kcal"), "Energy", 0, 5000, integer=True)
        protein = _num(form.get("protein"), "Protein", 0, 500)
        carbs = _num(form.get("carbs"), "Carbohydrates", 0, 1000)
        fat = _num(form.get("fat"), "Fat", 0, 500)
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/diet?day={day}")
    meal_code = form.get("meal_code") if form.get("meal_code") in ("BRE", "LUN", "DIN", "SNK") else None
    diet_service.add_food(conn, current_user_id(request), day, description, meal_code, kcal, protein, carbs, fat)
    flash(request, f"Added {description}.")
    return redirect(f"/diet?day={day}")


@router.post("/diet/food/{entry_id}/delete", dependencies=post_deps)
async def delete_food(request: Request, entry_id: int, conn=Depends(get_conn)):
    form = await _form(request)
    if not diet_service.delete_food(conn, current_user_id(request), entry_id):
        raise HTTPException(status_code=404)
    flash(request, "Removed.")
    return redirect(safe_next(form.get("next"), "/diet"))


@router.post("/diet/water", dependencies=post_deps)
async def water(request: Request, conn=Depends(get_conn)):
    form = await _form(request)
    day = _day(form.get("day")).isoformat()
    try:
        ml = int(form.get("ml", "0"))
    except ValueError:
        ml = 0
    ml = max(-2000, min(2000, ml))
    diet_service.add_water(conn, current_user_id(request), day, ml)
    return redirect(f"/diet?day={day}#water")


# ------------------------------------------------------------------ regime

@router.get("/diet/regime", dependencies=page_deps)
def regime(request: Request, conn=Depends(get_conn)):
    user_id = current_user_id(request)
    goals = diet_service.get_goals(conn, user_id)
    weight = diet_service.latest_weight(conn, user_id)
    return render(request, "diet_regime.html", active="diet", g=goals, weight=weight,
                  suggestion=diet_service.suggest(goals, weight), activity=diet_service.ACTIVITY,
                  pace=diet_service.PACE, this_year=date.today().year)


@router.post("/diet/regime", dependencies=post_deps)
async def regime_save(request: Request, conn=Depends(get_conn)):
    form = await _form(request)
    try:
        start = _iso(form.get("start_date"), "Start date")
        values = {
            "name": form.get("name", "")[:80] or None, "start_date": start,
            "sex": form.get("sex") or None, "activity": form.get("activity") or None,
            "pace": form.get("pace") or None,
            "birth_year": _num(form.get("birth_year"), "Year of birth", 1920, date.today().year - 10, integer=True),
            "height_cm": _num(form.get("height_cm"), "Height", 100, 230),
            "target_weight_kg": _num(form.get("target_weight_kg"), "Target weight", 30, 250),
            "daily_kcal": _num(form.get("daily_kcal"), "Daily energy", 800, 6000, integer=True),
            "protein_g": _num(form.get("protein_g"), "Protein", 0, 400, integer=True),
            "carbs_g": _num(form.get("carbs_g"), "Carbohydrates", 0, 800, integer=True),
            "fat_g": _num(form.get("fat_g"), "Fat", 0, 300, integer=True),
            "water_ml": _num(form.get("water_ml"), "Water", 500, 6000, integer=True),
            "rules": form.get("rules", "")[:4000] or None, "avoid": form.get("avoid", "")[:1000] or None,
        }
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect("/diet/regime")
    user_id = current_user_id(request)
    if form.get("use_suggestion"):
        weight = diet_service.latest_weight(conn, user_id)
        suggestion = diet_service.suggest(values, weight)
        if suggestion is None:
            flash(request, "To calculate targets, fill in sex, year of birth and height, and log your weight.",
                  "error")
        else:
            values.update(daily_kcal=suggestion["kcal"], protein_g=suggestion["protein_g"],
                          carbs_g=suggestion["carbs_g"], fat_g=suggestion["fat_g"],
                          water_ml=values["water_ml"] or suggestion["water_ml"])
    diet_service.save_goals(conn, user_id, values)
    flash(request, "Diet regime saved.")
    return redirect("/diet/regime")


# ------------------------------------------------------------------ body

@router.get("/diet/body", dependencies=page_deps)
def body(request: Request, conn=Depends(get_conn)):
    user_id = current_user_id(request)
    goals = diet_service.get_goals(conn, user_id)
    return render(request, "diet_body.html", active="diet", entries=diet_service.list_body(conn, user_id, 120),
                  chart=diet_service.chart(diet_service.weights(conn, user_id)[-90:], goals["target_weight_kg"]),
                  progress=diet_service.weight_progress(conn, user_id, goals), goals=goals)


@router.post("/diet/body", dependencies=post_deps)
async def body_add(request: Request, conn=Depends(get_conn)):
    form = await _form(request)
    back = safe_next(form.get("next"), "/diet/body")
    try:
        day = _iso(form.get("day"), "Date") or date.today().isoformat()
        weight = _num(form.get("weight_kg"), "Weight", 20, 300)
        waist = _num(form.get("waist_cm"), "Waist", 30, 250)
        fat = _num(form.get("body_fat_pct"), "Body fat", 2, 70)
        if weight is None and waist is None and fat is None:
            raise ValueError("Type at least one measurement.")
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(back)
    diet_service.add_body(conn, current_user_id(request), day, weight, waist, fat, form.get("note", "")[:200] or None)
    flash(request, "Measurement saved.")
    return redirect(back)


@router.post("/diet/body/{entry_id}/delete", dependencies=post_deps)
def body_delete(request: Request, entry_id: int, conn=Depends(get_conn)):
    if not diet_service.delete_body(conn, current_user_id(request), entry_id):
        raise HTTPException(status_code=404)
    flash(request, "Measurement removed.")
    return redirect("/diet/body")


# ------------------------------------------------------------------ progress

@router.get("/diet/progress", dependencies=page_deps)
def progress(request: Request, conn=Depends(get_conn)):
    user_id = current_user_id(request)
    goals = diet_service.get_goals(conn, user_id)
    return render(request, "diet_progress.html", active="diet",
                  weeks=diet_service.weekly_progress(conn, user_id, 8), goals=goals,
                  progress=diet_service.weight_progress(conn, user_id, goals))
