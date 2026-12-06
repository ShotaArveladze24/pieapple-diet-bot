"""Shared plumbing for the web routes: database connection, login check, CSRF,
flash messages and template rendering."""

import hmac
import secrets
from datetime import date, datetime
from pathlib import Path

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

import config

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

TABS = [
    ("plan", "/plan", "Plan"),
    ("recipes", "/recipes", "Recipes"),
    ("todo", "/todo", "To do"),
    ("grocery", "/grocery", "Groceries"),
    ("more", "/more", "More"),
]


class NotAuthenticated(Exception):
    pass


def get_conn(request: Request):
    """One SQLite connection per request (the bot is a separate process on the same
    file), closed when the response is done."""
    conn = request.app.state.conn_factory()
    try:
        yield conn
    finally:
        conn.close()


def require_user(request: Request) -> int:
    user_id = request.session.get("user_id")
    if user_id is None or (config.ALLOWED_TELEGRAM_IDS and user_id not in config.ALLOWED_TELEGRAM_IDS):
        request.session.clear()
        raise NotAuthenticated()
    return user_id


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(24)
        request.session["csrf"] = token
    return token


async def verify_csrf(request: Request) -> None:
    form = await request.form()
    sent = str(form.get("csrf", ""))
    expected = request.session.get("csrf", "")
    if not expected or not hmac.compare_digest(sent, expected):
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="Your session expired. Reload the page and try again.")


# Dependencies bundled for protected pages / state-changing posts.
page_deps = [Depends(require_user)]
post_deps = [Depends(require_user), Depends(verify_csrf)]


def flash(request: Request, message: str, kind: str = "ok") -> None:
    request.session["flash"] = {"message": message, "kind": kind}


def redirect(url: str) -> RedirectResponse:
    # 303 so the browser follows a POST with a GET.
    return RedirectResponse(url, status_code=303)


def safe_next(value: str | None, fallback: str) -> str:
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return fallback


def meal_labels(conn) -> dict[str, str]:
    """BRE/LUN/DIN -> English label. The web UI is English regardless of the bot's
    content-language setting, which only affects dish content."""
    return {row["code"]: row["label_en"] for row in conn.execute("SELECT code, label_en FROM meal_types")}


def render(request: Request, name: str, active: str | None = None, status_code: int = 200, **context):
    flash_message = request.session.pop("flash", None)
    context.update(
        user_id=request.session.get("user_id"),
        csrf_token=csrf_token(request),
        flash=flash_message,
        tabs=TABS,
        active=active,
        today=date.today().isoformat(),
        now=datetime.now(),
        path=request.url.path,
        next_url=request.url.path + (f"?{request.url.query}" if request.url.query else ""),
    )
    return templates.TemplateResponse(request, name, context, status_code=status_code)
