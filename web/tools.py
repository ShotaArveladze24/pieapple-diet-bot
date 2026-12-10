"""Web versions of the bot commands that had no page yet: /scan, /scan_week, /scan_all,
/scan_ingredienti_IT, /all_ingredients_IT, /clean_titles, PDF plan import and /upload_photo.

Scans and PDF extraction go through the same AI queue as the bot (ai_queue/SPEC.md): the
web app writes the request, the bot applies the result and messages the user on Telegram."""

import asyncio
import logging
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

import ai_queue_service
import config
import ingredient_service
import meal_photo_service
import meal_service
import pdf_extractor
import recipe_service
from handlers.ingredients_it import _enqueue_ingredient_scan_it
from handlers.recipe_library import _enqueue_recipe_scan, _recipe_needs_scan, _strip_ver_link
from web.deps import current_user_id, flash, get_conn, page_deps, post_deps, redirect, render

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_PDF = 20 * 1024 * 1024
MAX_PHOTO = 15 * 1024 * 1024
PHOTO_TYPES = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png", b"RIFF": ".webp"}


def _chat_id(request: Request) -> int:
    """Who the bot messages when a queued job finishes."""
    return current_user_id(request) or (config.OWNER_TELEGRAM_ID or 0)


# ------------------------------------------------------------------ Scan

@router.post("/recipes/{recipe_id}/scan", dependencies=post_deps)
def scan_recipe(request: Request, recipe_id: int, conn=Depends(get_conn)):
    recipe = recipe_service.get_recipe(conn, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404)
    if not _recipe_needs_scan(conn, recipe):
        flash(request, "Nothing is missing for this recipe, so there is nothing to scan.")
    else:
        _enqueue_recipe_scan(conn, _chat_id(request), recipe)
        flash(request, "Queued for scanning (links, translations, nutrition, Italian ingredients). "
                       "The bot messages you on Telegram when it is done, usually within a few minutes.")
    return redirect(f"/recipes/{recipe_id}")


def _scan_batch(request: Request, conn, recipes: list) -> str:
    pending = [r for r in recipes if _recipe_needs_scan(conn, r)]
    for recipe in pending:
        _enqueue_recipe_scan(conn, _chat_id(request), recipe)
    if not pending:
        return f"Checked {len(recipes)} recipe(s): nothing missing, nothing to scan."
    return (f"Queued {len(pending)} of {len(recipes)} recipe(s) for scanning "
            f"({len(recipes) - len(pending)} already complete). The bot messages you as each one finishes.")


@router.post("/tools/scan", dependencies=post_deps)
def scan_many(request: Request, scope: str = Form(...), conn=Depends(get_conn)):
    if scope == "week":
        start, end = meal_service.week_bounds()
        ids = sorted({m["recipe_id"] for m in meal_service.list_meals_for_range(conn, start, end) if m["recipe_id"]})
        recipes = [r for r in (recipe_service.get_recipe(conn, i) for i in ids) if r is not None]
        message = _scan_batch(request, conn, recipes) if recipes else "No recipes with a saved id in this week's plan."
    elif scope == "all":
        recipes = recipe_service.list_all_recipes(conn)
        message = _scan_batch(request, conn, recipes) if recipes else "No saved recipes yet."
    elif scope == "ingredients_it":
        candidates = [r for r in recipe_service.list_all_recipes(conn) if r["link_it"]]
        pending = [r for r in candidates if not ingredient_service.has_ingredients_it(conn, r["id"])]
        for recipe in pending:
            _enqueue_ingredient_scan_it(_chat_id(request), recipe)
        if not candidates:
            message = "No saved recipes have an Italian link yet."
        elif not pending:
            message = f"Checked {len(candidates)} recipe(s) with an Italian link: all already have ingredients."
        else:
            message = (f"Queued {len(pending)} of {len(candidates)} recipe(s) for Italian ingredient scanning. "
                       "The bot messages you as each one finishes.")
    else:
        raise HTTPException(status_code=404)
    flash(request, message)
    return redirect("/manage")


@router.post("/tools/clean-titles", dependencies=post_deps)
def clean_titles(request: Request, conn=Depends(get_conn)):
    """Same as /clean_titles: removes 'VER LINK' from meal titles and their recipes."""
    meals = conn.execute("SELECT id, dish_name, recipe_id FROM meals WHERE dish_name LIKE '%ver link%'").fetchall()
    changed = 0
    renamed: set[int] = set()
    for meal in meals:
        cleaned = _strip_ver_link(meal["dish_name"])
        if not cleaned or cleaned == meal["dish_name"]:
            continue
        conn.execute("UPDATE meals SET dish_name = ? WHERE id = ?", (cleaned, meal["id"]))
        changed += 1
        rid = meal["recipe_id"]
        if rid is not None and rid not in renamed:
            renamed.add(rid)
            recipe = recipe_service.get_recipe(conn, rid)
            if recipe and "ver link" in recipe["name"].lower() and _strip_ver_link(recipe["name"]):
                try:
                    recipe_service.rename_recipe(conn, rid, _strip_ver_link(recipe["name"]))
                except Exception:
                    logger.exception("Could not rename recipe #%s after title cleanup", rid)
    conn.commit()
    flash(request, f"Cleaned {changed} meal title(s)." if changed else 'No meal titles contain "VER LINK".')
    return redirect("/manage")


@router.get("/ingredients", dependencies=page_deps)
def ingredients(request: Request, conn=Depends(get_conn)):
    return render(request, "ingredients.html", active="more", usage=ingredient_service.list_ingredient_usage_it(conn))


# ------------------------------------------------------------------ PDF plan import

@router.post("/tools/import-pdf", dependencies=post_deps)
async def import_pdf(request: Request, pdf: UploadFile = File(...)):
    data = await pdf.read(MAX_PDF + 1)
    if len(data) > MAX_PDF:
        flash(request, "That PDF is larger than 20 MB.", "error")
        return redirect("/manage")
    if not data.startswith(b"%PDF"):
        flash(request, "That file is not a PDF.", "error")
        return redirect("/manage")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as fp:
        fp.write(data)
        temp = Path(fp.name)
    try:
        text = await asyncio.to_thread(pdf_extractor.extract_text, str(temp))
    except Exception:
        logger.exception("PDF read failed")
        text = ""
    finally:
        temp.unlink(missing_ok=True)
    if not text.strip():
        flash(request, "No text could be read from that PDF. Is it a scanned image? Try the Telegram bot "
                       "or add the meals by hand.", "error")
        return redirect("/manage")
    name = Path(pdf.filename or "upload.pdf").name[:120]
    ai_queue_service.enqueue("extract_plan", chat_id=_chat_id(request),
                             payload={"pdf_text": text, "source_filename": name})
    flash(request, f"{name} queued for extraction. The bot messages you on Telegram with the parsed plan, "
                   "usually within a few minutes; then it appears in Plan.")
    return redirect("/manage")


# ------------------------------------------------------------------ meal photos

def _photo_dir(user_id: int) -> Path:
    return Path(config.MEAL_PHOTOS_DIR) / str(user_id)


@router.get("/photos", dependencies=page_deps)
def photos(request: Request, conn=Depends(get_conn)):
    rows = conn.execute("SELECT * FROM meal_photos WHERE telegram_user_id = ? ORDER BY taken_at DESC LIMIT 200",
                        (current_user_id(request),)).fetchall()
    return render(request, "photos.html", active="more", photos=rows)


@router.post("/photos", dependencies=post_deps)
async def photo_upload(request: Request, photo: UploadFile = File(...), conn=Depends(get_conn)):
    data = await photo.read(MAX_PHOTO + 1)
    if len(data) > MAX_PHOTO:
        flash(request, "That photo is larger than 15 MB.", "error")
        return redirect("/photos")
    ext = next((e for magic, e in PHOTO_TYPES.items() if data.startswith(magic)), None)
    if ext == ".webp" and data[8:12] != b"WEBP":
        ext = None
    if ext is None:
        flash(request, "Use a JPEG, PNG or WebP photo.", "error")
        return redirect("/photos")
    user_id = current_user_id(request)
    folder = _photo_dir(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{int(time.time())}_{uuid.uuid4().hex[:8]}{ext}"
    path.write_bytes(data)
    meal_photo_service.add_photo(conn, user_id, str(path), datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    flash(request, "Photo saved.")
    return redirect("/photos")


def _own_photo(request: Request, conn, photo_id: int):
    row = meal_photo_service.get_photo(conn, photo_id)
    if row is None or row["telegram_user_id"] != current_user_id(request):
        raise HTTPException(status_code=404)
    return row


@router.get("/photos/{photo_id}/file", dependencies=page_deps)
def photo_file(request: Request, photo_id: int, conn=Depends(get_conn)):
    row = _own_photo(request, conn, photo_id)
    path = Path(row["file_path"]).resolve()
    root = Path(config.MEAL_PHOTOS_DIR).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404)
    media = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
    return FileResponse(path, media_type=media.get(path.suffix.lower(), "application/octet-stream"),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})


@router.post("/photos/{photo_id}/delete", dependencies=post_deps)
def photo_delete(request: Request, photo_id: int, conn=Depends(get_conn)):
    row = _own_photo(request, conn, photo_id)
    conn.execute("DELETE FROM meal_photos WHERE id = ?", (photo_id,))
    conn.commit()
    path = Path(row["file_path"]).resolve()
    if Path(config.MEAL_PHOTOS_DIR).resolve() in path.parents:
        path.unlink(missing_ok=True)
    flash(request, "Photo deleted.")
    return redirect("/photos")
