"""To Do list: tasks (with due date/time, notes, Telegram reminder) and meal-prep ideas."""

from fastapi import APIRouter, Depends, Form, HTTPException, Request

import todo_service
from web.deps import flash, get_conn, page_deps, post_deps, redirect, render, safe_next

router = APIRouter()


@router.get("/todo", dependencies=page_deps)
def todo_page(request: Request, conn=Depends(get_conn)):
    return render(
        request, "todo.html", active="todo", open_tasks=todo_service.list_open(conn),
        done_tasks=todo_service.list_done(conn), suggestions=todo_service.suggest_prep(conn),
        is_overdue=todo_service.is_overdue,
    )


@router.post("/todo/add", dependencies=post_deps)
def todo_add(request: Request, title: str = Form(""), due_date: str = Form(""), due_time: str = Form(""),
             notes: str = Form(""), remind: str = Form(""), conn=Depends(get_conn)):
    try:
        todo_service.add_todo(conn, title, notes=notes, due_date=due_date or None, due_time=due_time or None,
                              remind=bool(remind))
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect("/todo")
    flash(request, "Task added.")
    return redirect("/todo")


@router.get("/todo/{todo_id}", dependencies=page_deps)
def todo_edit_page(request: Request, todo_id: int, conn=Depends(get_conn)):
    todo = todo_service.get_todo(conn, todo_id)
    if todo is None:
        raise HTTPException(status_code=404)
    return render(request, "todo_edit.html", active="todo", todo=todo)


@router.post("/todo/{todo_id}", dependencies=post_deps)
def todo_save(request: Request, todo_id: int, title: str = Form(""), due_date: str = Form(""),
              due_time: str = Form(""), notes: str = Form(""), remind: str = Form(""), conn=Depends(get_conn)):
    if todo_service.get_todo(conn, todo_id) is None:
        raise HTTPException(status_code=404)
    try:
        todo_service.update_todo(conn, todo_id, title, notes, due_date or None, due_time or None, bool(remind))
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/todo/{todo_id}")
    flash(request, "Task saved.")
    return redirect("/todo")


@router.post("/todo/{todo_id}/done", dependencies=post_deps)
def todo_done(request: Request, todo_id: int, done: str = Form("1"), conn=Depends(get_conn)):
    if todo_service.get_todo(conn, todo_id) is None:
        raise HTTPException(status_code=404)
    todo_service.set_done(conn, todo_id, done == "1")
    return redirect("/todo")


@router.post("/todo/{todo_id}/delete", dependencies=post_deps)
def todo_delete(request: Request, todo_id: int, conn=Depends(get_conn)):
    todo_service.delete_todo(conn, todo_id)
    flash(request, "Task deleted.")
    return redirect("/todo")


@router.post("/todo-clear-done", dependencies=post_deps)
def todo_clear_done(request: Request, conn=Depends(get_conn)):
    count = todo_service.clear_done(conn)
    flash(request, f"Cleared {count} finished task(s).")
    return redirect("/todo")


@router.post("/prep/accept", dependencies=post_deps)
def prep_accept(request: Request, meal_id: int = Form(...), rule_key: str = Form(...), conn=Depends(get_conn)):
    if todo_service.accept_prep(conn, meal_id, rule_key) is None:
        flash(request, "That suggestion no longer applies.", "error")
    else:
        flash(request, "Task added with a reminder.")
    return redirect("/todo")


@router.post("/prep/dismiss", dependencies=post_deps)
def prep_dismiss(request: Request, meal_id: int = Form(...), rule_key: str = Form(...), conn=Depends(get_conn)):
    todo_service.dismiss_prep(conn, meal_id, rule_key)
    flash(request, "Dismissed. It won't be suggested again.")
    return redirect("/todo")
