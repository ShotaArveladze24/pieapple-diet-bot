"""Whose meal plan the current request works on.

Every person has their own plan: plans, meals, days off, To Do items and ticked grocery
items belong to one Telegram user (user_id). The recipe library is shared, so a dish that
is already in someone else's plan brings its stored details along.

The bot sets the person at the start of every update (bot.py), the web app at the start
of every request (web/app.py), and background work that acts for one person wraps it in
`as_user(...)`. Without any of these, the owner's plan (OWNER_TELEGRAM_ID) is used.
"""

from contextlib import contextmanager
from contextvars import ContextVar

import config

_current: ContextVar[int | None] = ContextVar("diet_owner", default=None)


def default_user() -> int:
    return config.OWNER_TELEGRAM_ID or 0


def current() -> int:
    value = _current.get()
    return default_user() if value is None else value


def use(user_id: int | None):
    """Sets the person for the rest of this task; returns a token for reset()."""
    return _current.set(int(user_id) if user_id else None)


def reset(token) -> None:
    _current.reset(token)


@contextmanager
def as_user(user_id: int | None):
    token = use(user_id)
    try:
        yield
    finally:
        reset(token)
