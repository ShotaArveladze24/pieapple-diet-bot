"""Connessione database e inizializzazione schema."""

import sqlite3
from pathlib import Path

from config import DATABASE_PATH


def get_connection() -> sqlite3.Connection:
    db_path = Path(DATABASE_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # The bot and the web app are separate processes sharing this file: WAL lets readers
    # and a writer coexist, and the timeout makes a brief lock a wait instead of an error.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    schema_path = Path(__file__).parent / "schema.sql"
    conn.executescript(schema_path.read_text(encoding="utf-8"))
    conn.commit()
    _migrate_add_recipe_id_column(conn)
    _migrate_add_recipe_edit_columns(conn)
    _migrate_meal_type_to_meal_code(conn)
    _migrate_per_user_plans(conn)


def _migrate_add_recipe_id_column(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(meals)")}
    if "recipe_id" not in columns:
        conn.execute("ALTER TABLE meals ADD COLUMN recipe_id INTEGER REFERENCES recipes(id)")
        conn.commit()


def _migrate_add_recipe_edit_columns(conn: sqlite3.Connection) -> None:
    """Adds the columns backing /edit_recipe: per-language display names, free-text
    notes, and per-100g nutrition (kept separate from the existing whole-dish
    calories/macros_json columns used by /recipe_details and meal-level nutrition)."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(recipes)")}
    new_columns = {
        "name_it": "TEXT",
        "name_es": "TEXT",
        "name_en": "TEXT",
        "notes": "TEXT",
        "calories_per_100g": "INTEGER",
        "protein_per_100g_g": "REAL",
        "carbs_per_100g_g": "REAL",
        "fat_per_100g_g": "REAL",
        "difficulty": "INTEGER",
        "prep_time_minutes": "INTEGER",
        "cook_time_minutes": "INTEGER",
        "oven_temperature_c": "INTEGER",
        "rating": "INTEGER",
        "tokens_used": "INTEGER NOT NULL DEFAULT 0",
    }
    for column, col_type in new_columns.items():
        if column not in columns:
            conn.execute(f"ALTER TABLE recipes ADD COLUMN {column} {col_type}")
    conn.commit()


def _migrate_meal_type_to_meal_code(conn: sqlite3.Connection) -> None:
    """Rebuilds `meals` to replace the old meal_type CHECK column (English words) with
    meal_code, a real foreign key into the new meal_types translation table. SQLite
    can't reliably alter a CHECK/REFERENCES constraint in place, so this does a full
    rebuild, following SQLite's own documented safe procedure: build the replacement
    under a temporary name, DROP the old table (never RENAME it away), then RENAME the
    replacement into the final name. Renaming the OLD table away first would be wrong -
    SQLite auto-rewrites other tables' REFERENCES clauses to follow a renamed table (so
    consumption_log's `REFERENCES meals(id)` would silently start pointing at the
    doomed old table instead of staying on `meals`), which breaks the later DROP under
    foreign-key enforcement. Foreign key enforcement is toggled off for the duration
    since it can't be changed while a transaction is open. Only runs once - later calls
    see meal_code already present and no-op."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(meals)")}
    if "meal_code" in columns:
        return

    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN")
    try:
        conn.execute(
            """CREATE TABLE meals_new (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   plan_id INTEGER NOT NULL,
                   date TEXT NOT NULL,
                   meal_code TEXT NOT NULL REFERENCES meal_types(code),
                   dish_name TEXT NOT NULL,
                   description TEXT,
                   ingredients TEXT,
                   instructions TEXT,
                   recipe_link TEXT,
                   calories INTEGER,
                   macros_json TEXT,
                   calendar_event_id TEXT,
                   is_substitution INTEGER NOT NULL DEFAULT 0,
                   recipe_id INTEGER REFERENCES recipes(id),
                   created_at TEXT DEFAULT (datetime('now')),
                   FOREIGN KEY (plan_id) REFERENCES plans(id)
               )"""
        )
        conn.execute(
            """INSERT INTO meals_new (id, plan_id, date, meal_code, dish_name, description,
                                       ingredients, instructions, recipe_link, calories, macros_json,
                                       calendar_event_id, is_substitution, recipe_id, created_at)
               SELECT id, plan_id, date,
                      CASE meal_type WHEN 'breakfast' THEN 'BRE' WHEN 'lunch' THEN 'LUN' ELSE 'DIN' END,
                      dish_name, description, ingredients, instructions, recipe_link, calories,
                      macros_json, calendar_event_id, is_substitution, recipe_id, created_at
               FROM meals"""
        )
        conn.execute("DROP TABLE meals")
        conn.execute("ALTER TABLE meals_new RENAME TO meals")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meals_plan_date ON meals(plan_id, date)")
        bad_fks = conn.execute("PRAGMA foreign_key_check").fetchall()
        if bad_fks:
            raise RuntimeError(f"meal_code migration left dangling foreign keys: {bad_fks}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _migrate_per_user_plans(conn: sqlite3.Connection) -> None:
    """Gives every person their own plan (see owner.py): adds user_id to plans, meals and
    todos, and rebuilds days_off and grocery_checks with user_id in their primary key.
    Everything that existed before belongs to the owner (OWNER_TELEGRAM_ID)."""
    import owner

    who = owner.default_user()
    for table in ("plans", "meals", "todos"):
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "user_id" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
            conn.execute(f"UPDATE {table} SET user_id = ?", (who,))
    rebuilds = {
        "days_off": ("""CREATE TABLE days_off_new (
                            user_id INTEGER NOT NULL DEFAULT 0, date TEXT NOT NULL, note TEXT,
                            created_at TEXT DEFAULT (datetime('now')), PRIMARY KEY (user_id, date))""",
                     "INSERT INTO days_off_new (user_id, date, note, created_at) "
                     "SELECT ?, date, note, created_at FROM days_off"),
        "grocery_checks": ("""CREATE TABLE grocery_checks_new (
                                  user_id INTEGER NOT NULL DEFAULT 0, week_start TEXT NOT NULL,
                                  item_key TEXT NOT NULL, PRIMARY KEY (user_id, week_start, item_key))""",
                           "INSERT INTO grocery_checks_new (user_id, week_start, item_key) "
                           "SELECT ?, week_start, item_key FROM grocery_checks"),
    }
    for table, (create, copy) in rebuilds.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if "user_id" in columns:
            continue
        conn.execute(create)
        conn.execute(copy, (who,))
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_meals_user_date ON meals(user_id, date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_todos_user ON todos(user_id, done)")
    conn.commit()
