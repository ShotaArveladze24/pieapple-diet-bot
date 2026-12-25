"""App factory + login/logout routes.

Run (on the Pi, next to the bot):
    .venv/bin/uvicorn web.app:create_app --factory --host 127.0.0.1 --port 8000
then expose it with `tailscale funnel 8000` (see README, "Web app")."""

import hashlib
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

import config
import owner
import db
from web import deps, i18n, telegram_login
from web.deps import NotAuthenticated, redirect, render


def _session_secret() -> str:
    if config.WEB_SESSION_SECRET:
        return config.WEB_SESSION_SECRET
    if not config.TELEGRAM_BOT_TOKEN:
        raise RuntimeError("Set WEB_SESSION_SECRET (or TELEGRAM_BOT_TOKEN) in .env before starting the web app.")
    # Derived, so a fresh install works with no extra setting; domain-separated from the
    # token Telegram itself uses to sign the login data.
    return hashlib.sha256(f"pieapple-web-session:{config.TELEGRAM_BOT_TOKEN}".encode()).hexdigest()


def _old_service_on_port_8000() -> bool:
    """The old system service (deploy/pieappledietbot-web.service, now replaced by the user
    service on port 8001) starts this app on port 8000, which belongs to Mini Pineapple."""
    argv = sys.argv
    return "--port" in argv and argv.index("--port") + 1 < len(argv) and argv[argv.index("--port") + 1] == "8000"


def create_app(conn_factory=None, session_secret: str | None = None) -> FastAPI:
    if conn_factory is None and _old_service_on_port_8000():
        # Exit cleanly (code 0) so its Restart=on-failure does not retry, and port 8000 stays
        # free for Mini Pineapple. Turn the old service off: sudo systemctl disable --now pieappledietbot-web
        print("pieappledietbot-web: port 8000 belongs to Mini Pineapple; this app now runs on 8001 "
              "(deploy/install-web.sh). Exiting.", file=sys.stderr)
        raise SystemExit(0)
    app = FastAPI(title="PieappleDietBot", docs_url=None, redoc_url=None, openapi_url=None)

    def default_factory():
        conn = db.get_connection()
        db.init_db(conn)
        return conn

    app.state.conn_factory = conn_factory or default_factory
    if conn_factory is None:
        conn = default_factory()  # create/migrate tables once at startup
        conn.close()

    @app.middleware("http")
    async def _owner(request: Request, call_next):
        """Whose meal plan this request works on (owner.py). Added before SessionMiddleware, so it
        runs inside it and can read the session."""
        token = owner.use(deps.current_user_id(request))
        deps.set_language(request)
        try:
            return await call_next(request)
        finally:
            owner.reset(token)

    app.add_middleware(
        SessionMiddleware,
        secret_key=session_secret or _session_secret(),
        max_age=config.WEB_SESSION_DAYS * 86400,
        same_site="lax",
        https_only=config.WEB_COOKIE_SECURE,
        session_cookie="pieapple_session",
    )
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

    @app.exception_handler(NotAuthenticated)
    async def _to_login(request: Request, exc: NotAuthenticated):
        return RedirectResponse("/hub/login" if config.HUB_SECRET else "/login", status_code=303)

    if config.HUB_SECRET:
        @app.middleware("http")
        async def _hub_only(request: Request, call_next):
            """Behind Pineapple Hub every page must come through the hub (it does the login)."""
            deps.set_language(request)
            if not request.url.path.startswith("/static/") and not deps.from_hub(request):
                return HTMLResponse(
                    "<!doctype html><meta charset=utf-8><title>Pieapple</title><p style='font:1.1rem system-ui;"
                    "margin:2rem'>" + i18n.t("Open Pieapple from the apps page, after logging in there.") + "</p>",
                    status_code=403, headers={"X-Hub-Required": "1"})
            return await call_next(request)

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        if exc.status_code in (403, 404):
            return render(request, "error.html", status_code=exc.status_code, title=(
                "Page not found" if exc.status_code == 404 else "Request blocked"
            ), detail=exc.detail if exc.status_code == 403 else "That page does not exist.")
        return HTMLResponse(i18n.say(exc.detail), status_code=exc.status_code)

    @app.get("/", include_in_schema=False)
    def index():
        return redirect("/plan")

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request):
        if config.HUB_SECRET:
            return redirect("/hub/login")
        if request.session.get("user_id") is not None:
            return redirect("/plan")
        return render(request, "login.html", bot_username=config.TELEGRAM_BOT_USERNAME)

    @app.get("/auth/telegram")
    def telegram_callback(request: Request):
        data = dict(request.query_params)
        try:
            user_id = telegram_login.verify(data, config.TELEGRAM_BOT_TOKEN or "")
        except telegram_login.LoginError as exc:
            return render(request, "login.html", status_code=401, bot_username=config.TELEGRAM_BOT_USERNAME,
                          error=str(exc))
        if config.ALLOWED_TELEGRAM_IDS and user_id not in config.ALLOWED_TELEGRAM_IDS:
            return render(request, "login.html", status_code=403, bot_username=config.TELEGRAM_BOT_USERNAME,
                          error="This Telegram account is not authorized to use PieappleDietBot.")
        request.session.clear()  # new session on login
        request.session["user_id"] = user_id
        request.session["name"] = data.get("first_name") or data.get("username") or ""
        return redirect("/plan")

    @app.post("/logout", dependencies=deps.post_deps)
    def logout(request: Request):
        request.session.clear()
        return redirect("/hub/logout" if config.HUB_SECRET else "/login")

    from web import diet, grocery, more, plan, recipes, todo, tools  # noqa: E402  (routers need deps above)

    for module in (plan, diet, recipes, tools, todo, grocery, more):
        app.include_router(module.router)

    return app
