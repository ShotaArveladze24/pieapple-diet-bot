"""Weekly grocery list: planned meals' ingredients merged by name, tickable."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response

import todo_service
from web.deps import flash, get_conn, page_deps, post_deps, redirect, render

router = APIRouter()


def _week(value: str | None) -> date:
    try:
        return todo_service.monday_of(date.fromisoformat(value)) if value else todo_service.monday_of(date.today())
    except ValueError:
        return todo_service.monday_of(date.today())


@router.get("/grocery", dependencies=page_deps)
def grocery_page(request: Request, week: str | None = None, conn=Depends(get_conn)):
    monday = _week(week)
    data = todo_service.build_grocery_list(conn, monday)
    open_items = [i for i in data["items"] if not i["checked"]]
    done_items = [i for i in data["items"] if i["checked"]]
    return render(
        request, "grocery.html", active="grocery", data=data, open_items=open_items, done_items=done_items,
        monday=monday, prev_week=(monday - timedelta(days=7)).isoformat(),
        next_week=(monday + timedelta(days=7)).isoformat(),
        this_week=todo_service.monday_of(date.today()).isoformat(),
    )


@router.post("/grocery/tick", dependencies=post_deps)
async def grocery_tick(request: Request, week_start: str = Form(...), item_key: str = Form(...),
                       checked: str = Form("1"), conn=Depends(get_conn)):
    try:
        date.fromisoformat(week_start)
    except ValueError:
        raise HTTPException(status_code=404) from None
    todo_service.set_grocery_checked(conn, week_start, item_key, checked == "1")
    if request.headers.get("x-requested-with") == "fetch":
        return Response(status_code=204)
    return redirect(f"/grocery?week={week_start}")


@router.post("/grocery/reset", dependencies=post_deps)
def grocery_reset(request: Request, week_start: str = Form(...), conn=Depends(get_conn)):
    try:
        date.fromisoformat(week_start)
    except ValueError:
        raise HTTPException(status_code=404) from None
    todo_service.reset_grocery_checks(conn, week_start)
    flash(request, "All items unticked.")
    return redirect(f"/grocery?week={week_start}")
