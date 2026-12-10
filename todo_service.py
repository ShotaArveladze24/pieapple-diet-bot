"""To Do list, meal-prep suggestions and the weekly grocery list.

Shared by the Telegram bot and the web app: both read and write the same tables, so a
task ticked in one place shows as done in the other. Tasks and grocery ticks belong to one
person (owner.current(), see owner.py).

Prep suggestions are rule-based (keywords in a meal's ingredients, instructions, notes
and dish name) - no AI is involved. A suggestion is only a proposal: it becomes a task
when the user accepts it, and a dismissed one is remembered so it does not come back."""

import re
import sqlite3
from datetime import date, datetime, timedelta

import meal_detail_service
import meal_service
import owner

# (rule_key, title template, keywords). Keywords are matched case-insensitively against
# the meal's text; they cover the Italian, Spanish and English wording used in recipes.
PREP_RULES = [
    ("defrost", "Defrost for {dish}", ("surgelat", "congelat", "decongel", "scongel", "frozen", "defrost", "descongel")),
    ("soak", "Soak ingredients for {dish}", ("ammollo", "ammollare", "mettere a bagno", "soak", "remojo", "remojar", "legumi secchi", "ceci secchi", "fagioli secchi")),
    ("marinate", "Marinate for {dish}", ("marinare", "marinata", "marinato", "marinate", "marinar", "marinado")),
    ("dough", "Start the dough for {dish}", ("lievitazione", "lievitare", "far lievitare", "impasto riposo", "proof", "rise overnight")),
    ("rest_fridge", "Prepare ahead for {dish}", ("riposo in frigo", "riposare in frigo", "una notte in frigo", "overnight", "tutta la notte", "rest in the fridge")),
]
PREP_LEAD_DAYS = 1
PREP_DEFAULT_TIME = "19:00"
SUGGESTION_WINDOW_DAYS = 3


# ---------------------------------------------------------------- tasks

def add_todo(
    conn: sqlite3.Connection,
    title: str,
    notes: str | None = None,
    due_date: str | None = None,
    due_time: str | None = None,
    remind: bool = False,
    kind: str = "free",
    meal_id: int | None = None,
) -> int:
    title = (title or "").strip()
    if not title:
        raise ValueError("A task needs a title.")
    _validate_date(due_date)
    _validate_time(due_time)
    if due_time and not due_date:
        raise ValueError("A due time needs a due date.")
    cursor = conn.execute(
        """INSERT INTO todos (user_id, title, notes, kind, meal_id, due_date, due_time, remind)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (owner.current(), title, (notes or "").strip() or None, kind, meal_id, due_date or None, due_time or None,
         1 if remind else 0),
    )
    conn.commit()
    return int(cursor.lastrowid)


def update_todo(
    conn: sqlite3.Connection,
    todo_id: int,
    title: str,
    notes: str | None,
    due_date: str | None,
    due_time: str | None,
    remind: bool,
) -> None:
    title = (title or "").strip()
    if not title:
        raise ValueError("A task needs a title.")
    _validate_date(due_date)
    _validate_time(due_time)
    if due_time and not due_date:
        raise ValueError("A due time needs a due date.")
    # Changing the due moment re-arms the reminder so it fires for the new time.
    conn.execute(
        """UPDATE todos SET title = ?, notes = ?, due_date = ?, due_time = ?, remind = ?,
               reminded_at = CASE WHEN due_date IS ? AND due_time IS ? THEN reminded_at ELSE NULL END
           WHERE id = ? AND user_id = ?""",
        (title, (notes or "").strip() or None, due_date or None, due_time or None,
         1 if remind else 0, due_date or None, due_time or None, todo_id, owner.current()),
    )
    conn.commit()


def get_todo(conn: sqlite3.Connection, todo_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM todos WHERE id = ? AND user_id = ?", (todo_id, owner.current())).fetchone()


def set_done(conn: sqlite3.Connection, todo_id: int, done: bool) -> None:
    conn.execute(
        "UPDATE todos SET done = ?, done_at = CASE WHEN ? THEN datetime('now') ELSE NULL END WHERE id = ? AND user_id = ?",
        (1 if done else 0, 1 if done else 0, todo_id, owner.current()),
    )
    conn.commit()


def delete_todo(conn: sqlite3.Connection, todo_id: int) -> None:
    conn.execute("DELETE FROM todos WHERE id = ? AND user_id = ?", (todo_id, owner.current()))
    conn.commit()


def list_open(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Open tasks: dated ones first (soonest first), then undated, oldest first."""
    return conn.execute(
        """SELECT todos.*, meals.dish_name AS meal_name, meals.date AS meal_date
           FROM todos LEFT JOIN meals ON meals.id = todos.meal_id
           WHERE todos.done = 0 AND todos.user_id = ?
           ORDER BY todos.due_date IS NULL, todos.due_date, todos.due_time IS NULL,
                    todos.due_time, todos.id""",
        (owner.current(),),
    ).fetchall()


def list_done(conn: sqlite3.Connection, limit: int = 20) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT todos.*, meals.dish_name AS meal_name, meals.date AS meal_date
           FROM todos LEFT JOIN meals ON meals.id = todos.meal_id
           WHERE todos.done = 1 AND todos.user_id = ? ORDER BY todos.done_at DESC, todos.id DESC LIMIT ?""",
        (owner.current(), limit),
    ).fetchall()


def clear_done(conn: sqlite3.Connection) -> int:
    cursor = conn.execute("DELETE FROM todos WHERE done = 1 AND user_id = ?", (owner.current(),))
    conn.commit()
    return cursor.rowcount


def due_reminders(conn: sqlite3.Connection, now: datetime | None = None) -> list[sqlite3.Row]:
    """Open tasks with a reminder on whose due moment has passed and that have not been
    reminded yet, of every person (row["user_id"] says whom to remind). A task with a date
    but no time is due at 08:00 that day."""
    now = now or datetime.now()
    due = []
    for row in conn.execute(
        "SELECT * FROM todos WHERE done = 0 AND remind = 1 AND reminded_at IS NULL AND due_date IS NOT NULL"
    ):
        moment = datetime.fromisoformat(f"{row['due_date']}T{row['due_time'] or '08:00'}")
        if moment <= now:
            due.append(row)
    return due


def mark_reminded(conn: sqlite3.Connection, todo_id: int) -> None:
    conn.execute("UPDATE todos SET reminded_at = datetime('now') WHERE id = ?", (todo_id,))
    conn.commit()


def is_overdue(todo: sqlite3.Row, now: datetime | None = None) -> bool:
    if todo["done"] or not todo["due_date"]:
        return False
    now = now or datetime.now()
    if todo["due_time"]:
        return datetime.fromisoformat(f"{todo['due_date']}T{todo['due_time']}") < now
    return todo["due_date"] < now.date().isoformat()


def _validate_date(value: str | None) -> None:
    if value:
        try:
            date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"'{value}' is not a valid date (use YYYY-MM-DD).") from None


def _validate_time(value: str | None) -> None:
    if value and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError(f"'{value}' is not a valid time (use HH:MM, 24-hour).")


# ------------------------------------------------------ prep suggestions

def _meal_text(conn: sqlite3.Connection, meal: sqlite3.Row) -> str:
    recipe = meal_detail_service.resolve_recipe(conn, meal)
    parts = [meal["dish_name"], meal["description"] or "", meal["instructions"] or ""]
    parts += [item["name"] for item in meal_detail_service.meal_ingredients(conn, meal, recipe)]
    if recipe is not None:
        parts += [recipe["instructions"] or "", recipe["notes"] or ""]
    return " ".join(parts).casefold()


def suggest_prep(conn: sqlite3.Connection, today: date | None = None, days: int = SUGGESTION_WINDOW_DAYS) -> list[dict]:
    """Prep tasks proposed for the meals in the next `days` days (today included).
    Each is {"meal_id", "rule_key", "title", "due_date", "due_time", "dish", "meal_date"}.
    Skips meals on a day off, suggestions already dismissed, and ones already accepted."""
    today = today or date.today()
    end = today + timedelta(days=days)
    days_off = set(meal_service.list_days_off_in_range(conn, today.isoformat(), end.isoformat()))
    dismissed = {(r["meal_id"], r["rule_key"]) for r in conn.execute("SELECT * FROM prep_dismissals")}
    accepted = {
        (r["meal_id"], r["title"])
        for r in conn.execute("SELECT meal_id, title FROM todos WHERE kind = 'meal_prep' AND meal_id IS NOT NULL")
    }

    suggestions = []
    for meal in meal_service.list_meals_for_range(conn, today.isoformat(), end.isoformat()):
        if meal["date"] in days_off:
            continue
        text = _meal_text(conn, meal)
        for rule_key, template, keywords in PREP_RULES:
            if not any(keyword in text for keyword in keywords):
                continue
            title = template.format(dish=meal["dish_name"])
            if (meal["id"], rule_key) in dismissed or (meal["id"], title) in accepted:
                continue
            due = date.fromisoformat(meal["date"]) - timedelta(days=PREP_LEAD_DAYS)
            suggestions.append({
                "meal_id": meal["id"], "rule_key": rule_key, "title": title,
                "due_date": due.isoformat(), "due_time": PREP_DEFAULT_TIME,
                "dish": meal["dish_name"], "meal_date": meal["date"],
            })
    return suggestions


def accept_prep(conn: sqlite3.Connection, meal_id: int, rule_key: str, today: date | None = None) -> int | None:
    """Turns one current suggestion into a task (with a reminder). Returns the task id,
    or None if that suggestion no longer applies (meal changed or already handled)."""
    for suggestion in suggest_prep(conn, today):
        if suggestion["meal_id"] == meal_id and suggestion["rule_key"] == rule_key:
            return add_todo(
                conn, suggestion["title"], due_date=suggestion["due_date"],
                due_time=suggestion["due_time"], remind=True, kind="meal_prep", meal_id=meal_id,
            )
    return None


def dismiss_prep(conn: sqlite3.Connection, meal_id: int, rule_key: str) -> None:
    if meal_service.get_own_meal(conn, meal_id) is None:
        return
    conn.execute("INSERT OR IGNORE INTO prep_dismissals (meal_id, rule_key) VALUES (?, ?)", (meal_id, rule_key))
    conn.commit()


# ---------------------------------------------------------------- grocery

def normalize_item(name: str) -> str:
    """Key under which identical ingredients merge: case-, space- and accent-insensitive
    enough for the way recipes spell the same thing ('Pomodori', ' pomodori ')."""
    return re.sub(r"\s+", " ", name.strip().casefold())


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def build_grocery_list(conn: sqlite3.Connection, week_start: date) -> dict:
    """The grocery list for the plan week starting `week_start` (a Monday): every
    planned meal of that week except days off, with identical ingredients merged by name
    and each quantity listed (not summed - quantities are free text such as '2 spicchi').

    Returns {"week_start", "week_end", "items", "no_ingredients", "meal_count"} where
    items are {"key", "name", "quantities", "meals", "checked"}, sorted by name, and
    no_ingredients lists the meals whose recipe has no ingredient data to shop from."""
    start = week_start.isoformat()
    end = (week_start + timedelta(days=6)).isoformat()
    days_off = set(meal_service.list_days_off_in_range(conn, start, end))
    checked = {r["item_key"] for r in conn.execute("SELECT item_key FROM grocery_checks WHERE week_start = ? AND user_id = ?", (start, owner.current()))}

    merged: dict[str, dict] = {}
    no_ingredients = []
    meals = [m for m in meal_service.list_meals_for_range(conn, start, end) if m["date"] not in days_off]
    for meal in meals:
        recipe = meal_detail_service.resolve_recipe(conn, meal)
        ingredients = [i for i in meal_detail_service.meal_ingredients(conn, meal, recipe) if i["name"]]
        if not ingredients:
            no_ingredients.append({"dish": meal["dish_name"], "date": meal["date"]})
            continue
        for item in ingredients:
            key = normalize_item(item["name"])
            entry = merged.setdefault(
                key, {"key": key, "name": item["name"], "quantities": [], "meals": [], "checked": key in checked}
            )
            quantity = (str(item["quantity"]).strip() if item.get("quantity") else "")
            if quantity:
                entry["quantities"].append(quantity)
            entry["meals"].append({"dish": meal["dish_name"], "date": meal["date"]})

    items = sorted(merged.values(), key=lambda entry: entry["key"])
    return {
        "week_start": start, "week_end": end, "items": items,
        "no_ingredients": no_ingredients, "meal_count": len(meals),
    }


def set_grocery_checked(conn: sqlite3.Connection, week_start: str, item_key: str, checked: bool) -> None:
    if checked:
        conn.execute("INSERT OR IGNORE INTO grocery_checks (user_id, week_start, item_key) VALUES (?, ?, ?)",
                     (owner.current(), week_start, item_key))
    else:
        conn.execute("DELETE FROM grocery_checks WHERE week_start = ? AND item_key = ? AND user_id = ?",
                     (week_start, item_key, owner.current()))
    conn.commit()


def reset_grocery_checks(conn: sqlite3.Connection, week_start: str) -> None:
    conn.execute("DELETE FROM grocery_checks WHERE week_start = ? AND user_id = ?", (week_start, owner.current()))
    conn.commit()
