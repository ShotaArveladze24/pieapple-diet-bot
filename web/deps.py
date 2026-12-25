"""Shared plumbing for the web routes: database connection, login check, CSRF,
flash messages and template rendering."""

import hmac
import secrets
from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote

from fastapi import Depends, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

import config
from web import i18n

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
i18n.setup(templates.env)

TABS = [
    ("plan", "/plan", "Plan"),
    ("diet", "/diet", "Diet"),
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


def from_hub(request: Request) -> bool:
    """True when the request carries the hub's link key (see config.HUB_SECRET)."""
    sent = request.headers.get("x-hub-secret", "")
    return bool(config.HUB_SECRET) and bool(sent) and hmac.compare_digest(sent.encode(), config.HUB_SECRET.encode())


def hub_user(request: Request) -> dict | None:
    """Who the hub says is logged in. The Admin without a linked Telegram ID counts as the owner."""
    if not from_hub(request):
        return None
    raw = request.headers.get("x-hub-user", "0")
    user_id = int(raw) if raw.isdigit() else 0
    return {"user_id": user_id or (config.OWNER_TELEGRAM_ID or 0),
            "name": unquote(request.headers.get("x-hub-name", "")),
            "admin": request.headers.get("x-hub-admin") == "1"}


def current_user_id(request: Request) -> int:
    if config.HUB_SECRET:
        user = hub_user(request)
        return user["user_id"] if user else 0
    return request.session.get("user_id") or 0


def require_user(request: Request) -> int:
    if config.HUB_SECRET:
        user = hub_user(request)
        if user is None:
            raise NotAuthenticated()
        return user["user_id"]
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
    """BRE/LUN/DIN -> label in the page language (web/i18n.py), whatever the bot's content-language
    setting, which only affects dish content."""
    column = f"label_{i18n.lang()}"
    return {row["code"]: row[column] for row in conn.execute("SELECT * FROM meal_types")}


def set_language(request: Request) -> None:
    """The page language: the one chosen in the hub, else the browser's (web/i18n.py)."""
    i18n.use(i18n.choose(request.headers.get("x-hub-lang"), request.headers.get("accept-language")))


def render(request: Request, name: str, active: str | None = None, status_code: int = 200, **context):
    flash_message = request.session.pop("flash", None)
    if flash_message:
        flash_message = {**flash_message, "message": i18n.say(flash_message["message"])}
    context.update(
        user_id=current_user_id(request),
        signed_in=bool(hub_user(request)) if config.HUB_SECRET else request.session.get("user_id") is not None,
        hub_mode=bool(config.HUB_SECRET),
        hub_name=(hub_user(request) or {}).get("name", "") if config.HUB_SECRET else request.session.get("name", ""),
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
