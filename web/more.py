"""More: adherence tracking, plan housekeeping (days off, clear past/future), settings."""

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request

import meal_service
import recipe_service
import settings_service
from web.deps import flash, get_conn, meal_labels, page_deps, post_deps, redirect, render

router = APIRouter()
LANGUAGES = {"en": "English", "it": "Italiano", "es": "Español"}
# Same choices as the bot's /link_sources
LINK_MODES = {
    "any": ("Links from any site", "Scan may pick a recipe link from any website."),
    "restricted": ("Links from the usual sites only", "Scan only uses the websites most of your recipes already come from."),
}


@router.get("/more", dependencies=page_deps)
def more(request: Request):
    return render(request, "more.html", active="more")


@router.get("/tracking", dependencies=page_deps)
def tracking(request: Request, conn=Depends(get_conn)):
    start, end = meal_service.report_bounds()
    stats = meal_service.week_adherence_report(conn, start, end)
    days_off = set(meal_service.list_days_off_in_range(conn, start, end))
    logged = meal_service.list_logged_meal_ids(conn, start, end)
    labels = meal_labels(conn)
    pending = [
        m for m in meal_service.list_meals_for_range(conn, start, min(end, date.today().isoformat()))
        if m["date"] not in days_off and m["id"] not in logged
    ]
    return render(request, "tracking.html", active="more", start=start, end=end, stats=stats,
                  pending=pending, labels=labels)


@router.post("/tracking/log", dependencies=post_deps)
def tracking_log(request: Request, meal_id: int = Form(...), answer: str = Form(...),
                 rating: str = Form(""), conn=Depends(get_conn)):
    meal = meal_service.get_own_meal(conn, meal_id)
    if meal is None or answer not in ("yes", "no"):
        raise HTTPException(status_code=404)
    meal_service.log_consumption(conn, meal_id, "eaten_as_planned" if answer == "yes" else "eaten_different")
    message = f"Logged {meal['dish_name']}."
    # A rating only makes sense for a dish that was followed and has a library recipe.
    if answer == "yes" and meal["recipe_id"] is not None and rating.isdigit() and 1 <= int(rating) <= 10:
        recipe_service.set_rating(conn, meal["recipe_id"], int(rating))
        message += f" Rated {rating}/10."
    flash(request, message)
    return redirect("/tracking")


@router.get("/manage", dependencies=page_deps)
def manage(request: Request, conn=Depends(get_conn)):
    today = date.today().isoformat()
    return render(
        request, "manage.html", active="more", days_off=meal_service.list_all_days_off(conn),
        past_count=len(meal_service.list_meals_before(conn, today)),
        future_count=len(meal_service.list_meals_after(conn, today)),
    )


@router.post("/manage/clear", dependencies=post_deps)
def manage_clear(request: Request, scope: str = Form(...), confirm: str = Form(""), conn=Depends(get_conn)):
    if scope not in ("past", "future"):
        raise HTTPException(status_code=404)
    if confirm != "yes":
        flash(request, "Tick the box to confirm before deleting.", "error")
        return redirect("/manage")
    today = date.today().isoformat()
    meals = meal_service.list_meals_before(conn, today) if scope == "past" else meal_service.list_meals_after(conn, today)
    for meal in meals:
        meal_service.delete_meal(conn, meal["id"])
    flash(request, f"Deleted {len(meals)} meal(s) on {scope} days.")
    return redirect("/manage")


@router.get("/settings", dependencies=page_deps)
def settings(request: Request, conn=Depends(get_conn)):
    return render(request, "settings.html", active="more", languages=LANGUAGES,
                  current=settings_service.get_content_language(conn) or "it",
                  link_mode=settings_service.get_link_search_mode(conn), link_modes=LINK_MODES)


@router.post("/settings", dependencies=post_deps)
def settings_save(request: Request, language: str = Form(...), link_mode: str = Form("any"), conn=Depends(get_conn)):
    if language not in LANGUAGES or link_mode not in LINK_MODES:
        raise HTTPException(status_code=404)
    settings_service.set_content_language(conn, language)
    settings_service.set_link_search_mode(conn, link_mode)
    flash(request, f"Settings saved: recipe content in {LANGUAGES[language]}, {LINK_MODES[link_mode][0].lower()}.")
    return redirect("/settings")
