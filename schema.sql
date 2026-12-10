-- Schema database per PieappleDietBot

-- Plans, meals, days off, To Do items and grocery ticks belong to one person (user_id =
-- Telegram user id, see owner.py). Recipes are a library shared by everyone.
CREATE TABLE IF NOT EXISTS plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL DEFAULT 0,
    source_filename TEXT NOT NULL,
    source_language TEXT NOT NULL,
    week_start_date TEXT NOT NULL,
    uploaded_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS meal_types (
    code TEXT PRIMARY KEY,
    label_it TEXT NOT NULL,
    label_es TEXT NOT NULL,
    label_en TEXT NOT NULL,
    sort_order INTEGER NOT NULL
);

INSERT OR IGNORE INTO meal_types (code, label_it, label_es, label_en, sort_order) VALUES
    ('BRE', 'Colazione', 'Desayuno', 'Breakfast', 0),
    ('LUN', 'Pranzo', 'Almuerzo', 'Lunch', 1),
    ('DIN', 'Cena', 'Cena', 'Dinner', 2);

CREATE TABLE IF NOT EXISTS meals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL DEFAULT 0,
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
);

CREATE TABLE IF NOT EXISTS consumption_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    meal_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('eaten_as_planned', 'eaten_different', 'skipped')),
    note TEXT,
    logged_at TEXT DEFAULT (datetime('now')),
    FOREIGN KEY (meal_id) REFERENCES meals(id)
);

CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ingredients TEXT,
    instructions TEXT,
    calories INTEGER,
    macros_json TEXT,
    link_it TEXT,
    link_es TEXT,
    link_en TEXT,
    name_it TEXT,
    name_es TEXT,
    name_en TEXT,
    notes TEXT,
    calories_per_100g INTEGER,
    protein_per_100g_g REAL,
    carbs_per_100g_g REAL,
    fat_per_100g_g REAL,
    difficulty INTEGER,
    prep_time_minutes INTEGER,
    cook_time_minutes INTEGER,
    oven_temperature_c INTEGER,
    rating INTEGER,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_recipes_name ON recipes(name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS days_off (
    user_id INTEGER NOT NULL DEFAULT 0,
    date TEXT NOT NULL,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, date)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_meals_plan_date ON meals(plan_id, date);
CREATE INDEX IF NOT EXISTS idx_consumption_meal ON consumption_log(meal_id);

CREATE TABLE IF NOT EXISTS ingredients_it (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS recipe_ingredients_it (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id),
    ingredient_id INTEGER NOT NULL REFERENCES ingredients_it(id),
    quantity TEXT,
    UNIQUE(recipe_id, ingredient_id)
);

CREATE TABLE IF NOT EXISTS meal_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_user_id INTEGER NOT NULL,
    file_path TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_recipe_ingredients_it_recipe ON recipe_ingredients_it(recipe_id);
CREATE INDEX IF NOT EXISTS idx_recipe_ingredients_it_ingredient ON recipe_ingredients_it(ingredient_id);
CREATE INDEX IF NOT EXISTS idx_meal_photos_user ON meal_photos(telegram_user_id);

CREATE TABLE IF NOT EXISTS link_domain_stats (
    language TEXT NOT NULL,
    domain TEXT NOT NULL,
    recipe_count INTEGER NOT NULL,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (language, domain)
);

-- To Do list (shared by the Telegram bot and the web app). meal_id is deliberately a
-- plain integer, not a foreign key: deleting a meal must never be blocked by, or cascade
-- into, a task that was merely linked to it.
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    notes TEXT,
    kind TEXT NOT NULL DEFAULT 'free' CHECK (kind IN ('free', 'meal_prep')),
    meal_id INTEGER,
    due_date TEXT,
    due_time TEXT,
    remind INTEGER NOT NULL DEFAULT 0,
    reminded_at TEXT,
    done INTEGER NOT NULL DEFAULT 0,
    done_at TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_todos_open ON todos(done, due_date);

-- Meal-prep suggestions the user dismissed, so they are not proposed again.
CREATE TABLE IF NOT EXISTS prep_dismissals (
    meal_id INTEGER NOT NULL,
    rule_key TEXT NOT NULL,
    PRIMARY KEY (meal_id, rule_key)
);

-- Ticked grocery items, per plan week (week_start = that week's Monday).
CREATE TABLE IF NOT EXISTS grocery_checks (
    user_id INTEGER NOT NULL DEFAULT 0,
    week_start TEXT NOT NULL,
    item_key TEXT NOT NULL,
    PRIMARY KEY (user_id, week_start, item_key)
);

-- Diet regime and tracking (web app). Personal data, so every row belongs to one
-- Telegram user (the hub or the Telegram login tells the web app who is using it).
CREATE TABLE IF NOT EXISTS diet_goals (
    user_id INTEGER PRIMARY KEY,
    name TEXT,
    start_date TEXT,
    sex TEXT CHECK (sex IN ('f', 'm') OR sex IS NULL),
    birth_year INTEGER,
    height_cm REAL,
    activity TEXT,
    pace TEXT,
    target_weight_kg REAL,
    daily_kcal INTEGER,
    protein_g INTEGER,
    carbs_g INTEGER,
    fat_g INTEGER,
    water_ml INTEGER,
    rules TEXT,
    avoid TEXT,
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS body_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    weight_kg REAL,
    waist_cm REAL,
    body_fat_pct REAL,
    note TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_body_log_user_date ON body_log(user_id, date);

-- Food eaten outside the plan (snacks, a different dish, a dinner out).
CREATE TABLE IF NOT EXISTS food_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    meal_code TEXT,
    description TEXT NOT NULL,
    kcal INTEGER,
    protein_g REAL,
    carbs_g REAL,
    fat_g REAL,
    created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_food_log_user_date ON food_log(user_id, date);

CREATE TABLE IF NOT EXISTS water_log (
    user_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    ml INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, date)
);
