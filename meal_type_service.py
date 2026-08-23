"""Meal-code labels: translates BRE/LUN/DIN via the DB-backed meal_types table
(it/es/en), following the same content-language setting used elsewhere for recipe
content (see handlers/recipe_detail.py's DEFAULT_LANGUAGE convention)."""

import sqlite3

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

import settings_service

DEFAULT_LANGUAGE = "it"


def get_label(conn: sqlite3.Connection, code: str) -> str:
    language = settings_service.get_content_language(conn) or DEFAULT_LANGUAGE
    row = conn.execute("SELECT * FROM meal_types WHERE code = ?", (code,)).fetchone()
    return row[f"label_{language}"]


def list_types_ordered(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM meal_types ORDER BY sort_order").fetchall()


def build_picker_keyboard(conn: sqlite3.Connection, callback_prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(get_label(conn, row["code"]), callback_data=f"{callback_prefix}_{row['code']}")]
        for row in list_types_ordered(conn)
    ])
