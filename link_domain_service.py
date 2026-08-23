"""Tracks the most common domain per language across the recipe library's saved
links, so /link_sources can restrict the AI's missing-link web search to trusted
domains instead of an open search (saves tokens). Recomputed at most once a day."""

import sqlite3
from urllib.parse import urlparse

_LANGUAGES = ("it", "es", "en")


def refresh_if_stale(conn: sqlite3.Connection) -> None:
    fresh = conn.execute(
        "SELECT 1 FROM link_domain_stats WHERE computed_at > datetime('now', '-1 day') LIMIT 1"
    ).fetchone()
    if fresh:
        return

    for language in _LANGUAGES:
        counts: dict[str, int] = {}
        for row in conn.execute(f"SELECT link_{language} AS link FROM recipes WHERE link_{language} IS NOT NULL"):
            try:
                domain = urlparse(row["link"]).netloc.lower().removeprefix("www.")
            except Exception:
                continue
            if domain:
                counts[domain] = counts.get(domain, 0) + 1

        top2 = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:2]
        conn.execute("DELETE FROM link_domain_stats WHERE language = ?", (language,))
        for domain, count in top2:
            conn.execute(
                "INSERT INTO link_domain_stats (language, domain, recipe_count, computed_at) "
                "VALUES (?, ?, ?, datetime('now'))",
                (language, domain, count),
            )
    conn.commit()


def get_top_domains(conn: sqlite3.Connection, language: str) -> list[str]:
    rows = conn.execute(
        "SELECT domain FROM link_domain_stats WHERE language = ? ORDER BY recipe_count DESC LIMIT 2",
        (language,),
    ).fetchall()
    return [row["domain"] for row in rows]
