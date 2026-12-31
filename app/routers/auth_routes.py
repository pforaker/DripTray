"""Authentication, account settings, and admin user/garage management routes."""

import sqlite3
from typing import Optional
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path

from app.auth import generate_api_key, get_current_user, hash_password, require_user, verify_password
from app.ai_vision import get_ai_config
from app.database import APP_VERSION, get_db
from app.helpers import make_garage_name

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

@router.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    """Render first-time admin setup screen if no users exist yet."""
    conn = get_db()
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        conn.close()
        return RedirectResponse("/login", status_code=302)
    conn.close()
    return templates.TemplateResponse("auth.html", {"request": request, "mode": "setup", "error": None, "version": APP_VERSION})

@router.post("/setup")
def setup_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    """Create the initial admin account and assign a fun auto-generated garage name."""
    conn = get_db()
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        conn.close()
        return RedirectResponse("/login", status_code=302)
    try:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, api_key, is_admin, garage_name) VALUES (?, ?, ?, 1, ?)",
            (username.strip(), hash_password(password), generate_api_key(), make_garage_name(username)),
        )
        conn.commit()
        request.session["user_id"] = cur.lastrowid
    except sqlite3.IntegrityError:
        conn.close()
        return RedirectResponse("/login", status_code=302)
    conn.close()
    return RedirectResponse("/", status_code=302)

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    """Render the sign-in screen."""
    return templates.TemplateResponse("auth.html", {"request": request, "mode": "login", "error": None, "version": APP_VERSION})

@router.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    """Authenticate active users and create a session cookie."""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    conn.close()
    if not user or not user["is_active"] or not verify_password(password, user["password_hash"]):
        return templates.TemplateResponse("auth.html", {"request": request, "mode": "login", "error": "Invalid or inactive account", "version": APP_VERSION})
    request.session["user_id"] = user["id"]
    return RedirectResponse("/", status_code=302)

@router.get("/logout")
def logout(request: Request):
    """Clear user session and redirect to login."""
    request.session.clear()
    return RedirectResponse("/login", status_code=302)

@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    """Render user password/API settings and admin user/garage management."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    conn = get_db()
    all_users = (
        conn.execute("SELECT id, username, is_admin, garage_name, COALESCE(is_active, 1) AS is_active, created_at FROM users ORDER BY id ASC").fetchall()
        if user["is_admin"] else []
    )
    conn.close()
    return templates.TemplateResponse(
        "settings.html",
        {"request": request, "user": user, "all_users": all_users, "ai_cfg": get_ai_config() if user["is_admin"] else {}, "msg": request.query_params.get("msg"), "err": request.query_params.get("err"), "version": APP_VERSION},
    )

@router.post("/settings/garage")
def update_garage_name(garage_name: str = Form(...), user: dict = Depends(require_user)):
    """Allow a user to rename their personal garage."""
    clean = garage_name.strip()
    if clean:
        conn = get_db()
        conn.execute("UPDATE users SET garage_name = ? WHERE id = ?", (clean, user["id"]))
        conn.commit()
        conn.close()
    return RedirectResponse("/settings?msg=Garage+name+updated", status_code=302)

@router.post("/settings/password")
def change_password(current_password: str = Form(...), new_password: str = Form(...), user: dict = Depends(require_user)):
    """Update the signed-in user's password after verifying their current password."""
    if not verify_password(current_password, user["password_hash"]):
        return RedirectResponse("/settings?err=Current+password+is+incorrect", status_code=302)
    conn = get_db()
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user["id"]))
    conn.commit()
    conn.close()
    return RedirectResponse("/settings?msg=Password+updated+successfully", status_code=302)

@router.post("/settings/api-key")
def regen_api_key(user: dict = Depends(require_user)):
    """Rotate the user's personal Bearer API token for mobile shortcuts."""
    conn = get_db()
    conn.execute("UPDATE users SET api_key = ? WHERE id = ?", (generate_api_key(), user["id"]))
    conn.commit()
    conn.close()
    return RedirectResponse("/settings?msg=New+API+key+generated", status_code=302)

@router.post("/settings/users")
def admin_add_user(username: str = Form(...), password: str = Form(...), is_admin: Optional[str] = Form(None), user: dict = Depends(require_user)):
    """Admin-only: Create a new user account with its own auto-named garage and API key."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, api_key, is_admin, garage_name) VALUES (?, ?, ?, ?, ?)",
            (username.strip(), hash_password(password), generate_api_key(), 1 if is_admin else 0, make_garage_name(username)),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return RedirectResponse("/settings?err=Username+already+exists", status_code=302)
    conn.close()
    return RedirectResponse("/settings?msg=User+created", status_code=302)

@router.post("/settings/users/{target_id}/garage")
def admin_rename_garage(target_id: int, garage_name: str = Form(...), user: dict = Depends(require_user)):
    """Admin-only: Rename any user's garage."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    clean = garage_name.strip()
    if clean:
        conn = get_db()
        conn.execute("UPDATE users SET garage_name = ? WHERE id = ?", (clean, target_id))
        conn.commit()
        conn.close()
    return RedirectResponse("/settings?msg=User+garage+renamed", status_code=302)

@router.post("/settings/users/{target_id}/transfer-garage")
def transfer_entire_garage(target_id: int, to_user_id: int = Form(...), user: dict = Depends(require_user)):
    """Admin-only: Reassign all vehicles from one user's garage to another user."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    if target_id == to_user_id:
        return RedirectResponse("/settings?err=Select+a+different+user", status_code=302)
    conn = get_db()
    dest = conn.execute("SELECT username FROM users WHERE id = ?", (to_user_id,)).fetchone()
    if not dest:
        conn.close()
        return RedirectResponse("/settings?err=Target+user+not+found", status_code=302)
    cur = conn.execute("UPDATE vehicles SET user_id = ? WHERE user_id = ?", (to_user_id, target_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/settings?msg=Transferred+{cur.rowcount}+rig(s)+to+{dest['username']}", status_code=302)

@router.post("/settings/users/{target_id}/toggle-active")
def admin_toggle_user_active(target_id: int, user: dict = Depends(require_user)):
    """Admin-only: Archive (deactivate) or restore a user without deleting their vehicle history."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    if target_id == user["id"]:
        return RedirectResponse("/settings?err=Cannot+archive+your+own+account", status_code=302)
    conn = get_db()
    target = conn.execute("SELECT COALESCE(is_active, 1) AS is_active FROM users WHERE id = ?", (target_id,)).fetchone()
    if target:
        conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (0 if target["is_active"] else 1, target_id))
        conn.commit()
    conn.close()
    return RedirectResponse("/settings?msg=User+status+updated", status_code=302)

@router.post("/settings/users/{target_id}/delete")
def admin_delete_user(target_id: int, user: dict = Depends(require_user)):
    """Admin-only: Permanently remove a user account."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    if target_id == user["id"]:
        return RedirectResponse("/settings?err=Cannot+delete+your+own+account", status_code=302)
    conn = get_db()
    conn.execute("DELETE FROM users WHERE id = ?", (target_id,))
    conn.commit()
    conn.close()
    return RedirectResponse("/settings?msg=User+removed", status_code=302)

@router.get("/help", response_class=HTMLResponse)
def help_page(request: Request):
    """Render the built-in interactive User Guide for using DripTray."""
    user = get_current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse("help.html", {"request": request, "user": user, "version": APP_VERSION})

@router.post("/settings/ai")
def admin_save_ai_settings(ai_base_url: str = Form(""), ai_api_key: str = Form(""), ai_model: str = Form(""), ai_enabled: Optional[str] = Form(None), user: dict = Depends(require_user)):
    """Admin-only: Save AI Vision provider URL, API key, model name, and enabled toggle in SQLite."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    conn = get_db()
    en_val = "1" if (ai_enabled and ai_base_url.strip() and ai_model.strip()) else "0"
    for k, v in [("ai_base_url", ai_base_url.strip()), ("ai_api_key", ai_api_key.strip()), ("ai_model", ai_model.strip()), ("ai_enabled", en_val)]:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    conn.commit()
    conn.close()
    return RedirectResponse("/settings?msg=AI+Vision+settings+saved", status_code=302)
