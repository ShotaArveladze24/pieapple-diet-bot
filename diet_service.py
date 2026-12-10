"""Diet regime and tracking for the web app: goals, body measurements, food eaten outside
the plan, water, daily nutrition totals and weekly progress. Every row is personal and
keyed by the Telegram user id."""

import json
import sqlite3
from datetime import date, timedelta

import meal_service
import owner

# Physical activity multipliers for the daily energy need (Mifflin-St Jeor x activity).
ACTIVITY = {
    "sedentary": (1.2, "Sedentary (desk job, little exercise)"),
    "light": (1.375, "Light (exercise 1-3 days a week)"),
    "moderate": (1.55, "Moderate (exercise 3-5 days a week)"),
    "active": (1.725, "Active (exercise 6-7 days a week)"),
    "very": (1.9, "Very active (physical job or training twice a day)"),
}
# kg per week; 1 kg of body fat is about 7700 kcal.
PACE = {
    "lose_fast": (-0.75, "Lose 0.75 kg a week"),
    "lose": (-0.5, "Lose 0.5 kg a week"),
    "lose_slow": (-0.25, "Lose 0.25 kg a week"),
    "keep": (0.0, "Keep my weight"),
    "gain": (0.25, "Gain 0.25 kg a week"),
}
GOAL_FIELDS = ("name", "start_date", "sex", "birth_year", "height_cm", "activity", "pace", "target_weight_kg",
               "daily_kcal", "protein_g", "carbs_g", "fat_g", "water_ml", "rules", "avoid")
DEFAULT_WATER_ML = 2000
STATUS_LABELS = {"eaten_as_planned": "As planned", "eaten_different": "Something else", "skipped": "Skipped"}


# ------------------------------------------------------------------ goals


def _as(user_id: int, func, *args):
    """Calls a meal_service function on this person's plan."""
    with owner.as_user(user_id):
        return func(*args)

def get_goals(conn: sqlite3.Connection, user_id: int) -> dict:
    row = conn.execute("SELECT * FROM diet_goals WHERE user_id = ?", (user_id,)).fetchone()
    goals = {field: None for field in GOAL_FIELDS}
    if row:
        goals.update({field: row[field] for field in GOAL_FIELDS})
    goals["is_set"] = row is not None
    return goals


def save_goals(conn: sqlite3.Connection, user_id: int, values: dict) -> None:
    clean = {field: values.get(field) for field in GOAL_FIELDS}
    if clean["sex"] not in ("f", "m"):
        clean["sex"] = None
    if clean["activity"] not in ACTIVITY:
        clean["activity"] = None
    if clean["pace"] not in PACE:
        clean["pace"] = None
    columns = ", ".join(GOAL_FIELDS)
    marks = ", ".join("?" for _ in GOAL_FIELDS)
    updates = ", ".join(f"{f} = excluded.{f}" for f in GOAL_FIELDS)
    conn.execute(
        f"INSERT INTO diet_goals (user_id, {columns}) VALUES (?, {marks}) "
        f"ON CONFLICT(user_id) DO UPDATE SET {updates}, updated_at = datetime('now')",
        (user_id, *[clean[f] for f in GOAL_FIELDS]))
    conn.commit()


def avoid_list(goals: dict) -> list[str]:
    return [w.strip() for w in (goals.get("avoid") or "").replace("\n", ",").split(",") if w.strip()]


def suggest(goals: dict, weight_kg: float | None, today: date | None = None) -> dict | None:
    """Daily energy need and a target for the chosen pace, or None if data is missing.

    Mifflin-St Jeor resting energy x activity factor, then +/- the pace (7700 kcal per kg).
    Never below 1200 kcal (women) / 1500 kcal (men). Protein 1.8 g per kg, fat 30% of
    energy, carbohydrates the rest. A rough guide, not medical advice."""
    if not (goals.get("sex") and goals.get("birth_year") and goals.get("height_cm") and weight_kg):
        return None
    age = (today or date.today()).year - int(goals["birth_year"])
    bmr = 10 * weight_kg + 6.25 * float(goals["height_cm"]) - 5 * age + (5 if goals["sex"] == "m" else -161)
    factor = ACTIVITY.get(goals.get("activity") or "light", ACTIVITY["light"])[0]
    maintenance = bmr * factor
    pace = PACE.get(goals.get("pace") or "keep", PACE["keep"])[0]
    floor = 1500 if goals["sex"] == "m" else 1200
    target = max(floor, maintenance + pace * 7700 / 7)
    protein = 1.8 * weight_kg
    fat = target * 0.30 / 9
    carbs = max(0.0, (target - protein * 4 - fat * 9) / 4)
    return {"bmr": round(bmr), "maintenance": round(maintenance), "kcal": int(round(target / 10) * 10),
            "protein_g": round(protein), "carbs_g": round(carbs), "fat_g": round(fat), "age": age,
            "water_ml": int(round(weight_kg * 33 / 100) * 100)}


# ------------------------------------------------------------------ body measurements

def add_body(conn, user_id: int, day: str, weight_kg=None, waist_cm=None, body_fat_pct=None, note=None) -> int:
    cur = conn.execute(
        "INSERT INTO body_log (user_id, date, weight_kg, waist_cm, body_fat_pct, note) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, day, weight_kg, waist_cm, body_fat_pct, note))
    conn.commit()
    return int(cur.lastrowid)


def list_body(conn, user_id: int, limit: int | None = None) -> list[sqlite3.Row]:
    sql = "SELECT * FROM body_log WHERE user_id = ? ORDER BY date DESC, id DESC"
    params: tuple = (user_id,)
    if limit:
        sql += " LIMIT ?"
        params += (limit,)
    return conn.execute(sql, params).fetchall()


def delete_body(conn, user_id: int, entry_id: int) -> bool:
    cur = conn.execute("DELETE FROM body_log WHERE id = ? AND user_id = ?", (entry_id, user_id))
    conn.commit()
    return cur.rowcount > 0


def weights(conn, user_id: int) -> list[tuple[str, float]]:
    """(date, kg) oldest first; the last entry of a day wins."""
    rows = conn.execute(
        "SELECT date, weight_kg FROM body_log WHERE user_id = ? AND weight_kg IS NOT NULL ORDER BY date, id",
        (user_id,)).fetchall()
    by_day: dict[str, float] = {}
    for row in rows:
        by_day[row["date"]] = row["weight_kg"]
    return sorted(by_day.items())


def latest_weight(conn, user_id: int) -> float | None:
    series = weights(conn, user_id)
    return series[-1][1] if series else None


def weight_progress(conn, user_id: int, goals: dict) -> dict | None:
    series = weights(conn, user_id)
    if not series:
        return None
    start_day = goals.get("start_date")
    before = [kg for d, kg in series if not start_day or d <= start_day]
    start = before[-1] if (start_day and before) else series[0][1]
    current = series[-1][1]
    target = goals.get("target_weight_kg")
    out = {"start": start, "current": current, "change": round(current - start, 1), "target": target,
           "to_go": round(current - target, 1) if target else None, "percent": None}
    if target and start != target:
        out["percent"] = max(0, min(100, round((start - current) / (start - target) * 100)))
    return out


def chart(series: list[tuple[str, float]], target: float | None, width: int = 320, height: int = 140) -> dict | None:
    """Coordinates for a small SVG line chart of the weight, with the target as a line."""
    if len(series) < 2:
        return None
    pad = 8
    days = [date.fromisoformat(d) for d, _ in series]
    values = [kg for _, kg in series]
    low = min(values + ([target] if target else []))
    high = max(values + ([target] if target else []))
    if high - low < 1:
        high, low = high + 0.5, low - 0.5
    span_days = max(1, (days[-1] - days[0]).days)

    def xy(day: date, kg: float) -> tuple[float, float]:
        x = pad + (day - days[0]).days / span_days * (width - 2 * pad)
        y = pad + (high - kg) / (high - low) * (height - 2 * pad)
        return round(x, 1), round(y, 1)

    points = [xy(d, kg) for d, kg in zip(days, values)]
    target_y = xy(days[0], target)[1] if target else None
    return {"width": width, "height": height, "points": points,
            "path": " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(points)),
            "target_y": target_y, "high": round(high, 1), "low": round(low, 1),
            "first": series[0][0], "last": series[-1][0]}


# ------------------------------------------------------------------ food outside the plan and water

def add_food(conn, user_id: int, day: str, description: str, meal_code: str | None = None,
             kcal=None, protein_g=None, carbs_g=None, fat_g=None) -> int:
    cur = conn.execute(
        "INSERT INTO food_log (user_id, date, meal_code, description, kcal, protein_g, carbs_g, fat_g) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (user_id, day, meal_code, description, kcal, protein_g, carbs_g, fat_g))
    conn.commit()
    return int(cur.lastrowid)


def list_food(conn, user_id: int, day: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM food_log WHERE user_id = ? AND date = ? ORDER BY id",
                        (user_id, day)).fetchall()


def delete_food(conn, user_id: int, entry_id: int) -> bool:
    cur = conn.execute("DELETE FROM food_log WHERE id = ? AND user_id = ?", (entry_id, user_id))
    conn.commit()
    return cur.rowcount > 0


def water(conn, user_id: int, day: str) -> int:
    row = conn.execute("SELECT ml FROM water_log WHERE user_id = ? AND date = ?", (user_id, day)).fetchone()
    return row["ml"] if row else 0


def add_water(conn, user_id: int, day: str, ml: int) -> int:
    total = max(0, min(10000, water(conn, user_id, day) + ml))
    conn.execute("INSERT INTO water_log (user_id, date, ml) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id, date) DO UPDATE SET ml = excluded.ml", (user_id, day, total))
    conn.commit()
    return total


# ------------------------------------------------------------------ daily summary

def meal_nutrition(meal) -> dict | None:
    """kcal and macros of a planned meal (whole portion), when known."""
    if meal["calories"] is None:
        return None
    macros = {}
    if meal["macros_json"]:
        try:
            macros = json.loads(meal["macros_json"]) or {}
        except (TypeError, ValueError):
            macros = {}
    return {"kcal": meal["calories"], "protein_g": macros.get("protein_g"), "carbs_g": macros.get("carbs_g"),
            "fat_g": macros.get("fat_g")}


def latest_status(conn, meal_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT status, note FROM consumption_log WHERE meal_id = ? ORDER BY id DESC LIMIT 1",
                        (meal_id,)).fetchone()


def day_summary(conn, user_id: int, day: str) -> dict:
    """What was planned and eaten on a day, with totals against the goals.

    A planned meal counts unless it was logged as skipped or as something else (that food
    goes in the food log instead). A meal not logged yet counts as planned."""
    goals = get_goals(conn, user_id)
    meals = []
    totals = {"kcal": 0, "protein_g": 0.0, "carbs_g": 0.0, "fat_g": 0.0}
    unknown = 0
    for meal in _as(user_id, meal_service.list_meals_for_date, conn, day):
        status = latest_status(conn, meal["id"])
        nutrition = meal_nutrition(meal)
        counted = status is None or status["status"] == "eaten_as_planned"
        if counted:
            if nutrition:
                for key in totals:
                    totals[key] += nutrition.get(key) or 0
            else:
                unknown += 1
        meals.append({"meal": meal, "status": status["status"] if status else None, "nutrition": nutrition,
                      "counted": counted})
    food = list_food(conn, user_id, day)
    for item in food:
        totals["kcal"] += item["kcal"] or 0
        totals["protein_g"] += item["protein_g"] or 0
        totals["carbs_g"] += item["carbs_g"] or 0
        totals["fat_g"] += item["fat_g"] or 0
    targets = {"kcal": goals["daily_kcal"], "protein_g": goals["protein_g"], "carbs_g": goals["carbs_g"],
               "fat_g": goals["fat_g"]}
    bars = []
    for key, label, unit in (("kcal", "Energy", "kcal"), ("protein_g", "Protein", "g"),
                             ("carbs_g", "Carbohydrates", "g"), ("fat_g", "Fat", "g")):
        value, target = round(totals[key]), targets[key]
        bars.append({"key": key, "label": label, "unit": unit, "value": value, "target": target,
                     "percent": min(100, round(value / target * 100)) if target else None,
                     "over": bool(target) and value > target * 1.05})
    water_target = goals["water_ml"] or DEFAULT_WATER_ML
    water_ml = water(conn, user_id, day)
    return {"day": day, "goals": goals, "meals": meals, "food": food, "totals": totals, "bars": bars,
            "unknown": unknown, "water": water_ml, "water_target": water_target,
            "water_percent": min(100, round(water_ml / water_target * 100)),
            "day_off": _as(user_id, meal_service.is_day_off, conn, day)}


# ------------------------------------------------------------------ weekly progress

def weekly_progress(conn, user_id: int, weeks: int = 8, today: date | None = None) -> list[dict]:
    """One row per week (newest first): adherence, average energy on tracked days, weight."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    series = weights(conn, user_id)
    goals = get_goals(conn, user_id)
    out = []
    for i in range(weeks):
        start = monday - timedelta(days=7 * i)
        end = start + timedelta(days=6)
        last_day = min(end, today)
        report = _as(user_id, meal_service.week_adherence_report, conn, start.isoformat(), last_day.isoformat())
        logged = report["on_plan"] + report["different"] + report["skipped"]
        kcal_days = []
        day = start
        while day <= last_day:
            summary_kcal = _day_kcal(conn, user_id, day.isoformat())
            if summary_kcal:
                kcal_days.append(summary_kcal)
            day += timedelta(days=1)
        week_weights = [kg for d, kg in series if start.isoformat() <= d <= end.isoformat()]
        out.append({
            "start": start, "end": end, "planned": report["total"], "on_plan": report["on_plan"],
            "logged": logged, "adherence": round(report["on_plan"] / logged * 100) if logged else None,
            "avg_kcal": round(sum(kcal_days) / len(kcal_days)) if kcal_days else None,
            "kcal_target": goals["daily_kcal"], "weight": week_weights[-1] if week_weights else None,
        })
    for i, row in enumerate(out):
        older = next((r["weight"] for r in out[i + 1:] if r["weight"] is not None), None)
        row["weight_change"] = round(row["weight"] - older, 1) if row["weight"] is not None and older else None
    return out


def _day_kcal(conn, user_id: int, day: str) -> int:
    """Energy of a day only when something was tracked for it (logged meals or food)."""
    food = conn.execute("SELECT COALESCE(SUM(kcal), 0) AS k, COUNT(*) AS n FROM food_log WHERE user_id = ? AND date = ?",
                        (user_id, day)).fetchone()
    kcal, tracked = food["k"], food["n"] > 0
    for meal in _as(user_id, meal_service.list_meals_for_date, conn, day):
        status = latest_status(conn, meal["id"])
        if status is None:
            continue
        tracked = True
        if status["status"] == "eaten_as_planned" and meal["calories"]:
            kcal += meal["calories"]
    return kcal if tracked else 0
