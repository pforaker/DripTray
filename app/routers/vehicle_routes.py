"""Garage Home overview and vehicle CRUD, archiving, and transfer routes."""

from datetime import date
from pathlib import Path
from typing import Optional
from app.ai_vision import get_ai_config, parse_images_with_ai
from fastapi import APIRouter, File, UploadFile, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.auth import get_current_user, require_user
from app.database import APP_VERSION, get_db
from app.helpers import recalc_vehicle_odo, compute_vehicle_stats, get_authorized_vehicle, make_garage_name, to_int

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    """Render either the Garage Home fleet overview or a selected vehicle's detail dashboard."""
    conn = get_db()
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        conn.close()
        return RedirectResponse("/setup", status_code=302)

    user = get_current_user(request)
    if not user:
        conn.close()
        return RedirectResponse("/login", status_code=302)

    # Ensure legacy user rows receive a default garage name
    if not user.get("garage_name"):
        gname = make_garage_name(user["username"])
        conn.execute("UPDATE users SET garage_name = ? WHERE id = ?", (gname, user["id"]))
        conn.commit()
        user["garage_name"] = gname

    # Admins can view all garages; regular users see garages they are members of
    if user["is_admin"]:
        vehicles = conn.execute(
            """SELECT v.*, u.username AS owner_name, COALESCE(g.name, u.garage_name, u.username || 's Garage') AS garage_name
               FROM vehicles v 
               JOIN users u ON v.user_id = u.id 
               LEFT JOIN garages g ON v.garage_id = g.id
               ORDER BY COALESCE(v.is_starred, 0) DESC, LOWER(v.name) ASC"""
        ).fetchall()
    else:
        vehicles = conn.execute(
            """SELECT v.*, u.username AS owner_name, COALESCE(g.name, u.garage_name, u.username || 's Garage') AS garage_name
               FROM vehicles v 
               JOIN users u ON v.user_id = u.id 
               LEFT JOIN garages g ON v.garage_id = g.id
               WHERE v.garage_id IN (SELECT garage_id FROM user_garages WHERE user_id = ?) 
                  OR v.user_id = ?
               ORDER BY COALESCE(v.is_starred, 0) DESC, LOWER(v.name) ASC""",
            (user["id"], user["id"]),
        ).fetchall()

    selected_id = request.query_params.get("vehicle_id")
    active_vehicle = next((v for v in vehicles if str(v["id"]) == str(selected_id)), None) if (vehicles and selected_id) else None

    fuel_logs, service_records, repairs, reminders, odometer_logs, garage_summary, other_rigs, archived_summary = [], [], [], [], [], [], [], []
    stats = {"avg_mpg": None, "last_mpg": None, "total_spend": 0.0, "cost_per_mile": None, "tracked_miles": 0, "def_gal": 0.0, "def_cost": 0.0, "miles_per_def": None}

    owned_garage_ids = [g["garage_id"] for g in conn.execute("SELECT garage_id FROM user_garages WHERE user_id = ? AND role = 'owner'", (user["id"],)).fetchall()]
    if not owned_garage_ids:
        ug = conn.execute("SELECT garage_id FROM user_garages WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone()
        if ug:
            owned_garage_ids = [ug["garage_id"]]

    if active_vehicle:
        vid = active_vehicle["id"]
        fuel_logs = conn.execute("SELECT * FROM fuel_logs WHERE vehicle_id = ? ORDER BY date DESC, id DESC", (vid,)).fetchall()
        service_records = conn.execute("SELECT * FROM service_records WHERE vehicle_id = ? ORDER BY date DESC, id DESC", (vid,)).fetchall()
        repairs = conn.execute("SELECT * FROM repairs WHERE vehicle_id = ? ORDER BY date DESC, id DESC", (vid,)).fetchall()
        reminders = conn.execute("SELECT * FROM reminders WHERE vehicle_id = ? ORDER BY id ASC", (vid,)).fetchall()
        odometer_logs = conn.execute("SELECT * FROM odometer_logs WHERE vehicle_id = ? ORDER BY date DESC, id DESC", (vid,)).fetchall()
        stats = compute_vehicle_stats(active_vehicle, fuel_logs, service_records, repairs)
    else:
        # Build fleet overview cards with reminder status badges and cumulative spend
        for v in vehicles:
            vid = v["id"]
            overdue, due_soon = 0, 0
            for r in conn.execute("SELECT * FROM reminders WHERE vehicle_id = ? AND COALESCE(show_reminder, 1) = 1", (vid,)).fetchall():
                if r["interval_miles"] and r["last_done_odometer"] is not None:
                    rem_mi = (r["last_done_odometer"] + r["interval_miles"]) - (v["odometer"] or 0)
                    if rem_mi <= 0:
                        overdue += 1
                    elif rem_mi <= 500:
                        due_soon += 1
            f_cost = conn.execute("SELECT COALESCE(SUM(total_cost), 0) + COALESCE(SUM(def_cost), 0) FROM fuel_logs WHERE vehicle_id = ?", (vid,)).fetchone()[0]
            s_cost = conn.execute("SELECT COALESCE(SUM(cost), 0) FROM service_records WHERE vehicle_id = ?", (vid,)).fetchone()[0]
            r_cost = conn.execute("SELECT COALESCE(SUM(cost), 0) FROM repairs WHERE vehicle_id = ?", (vid,)).fetchone()[0]
            item = {
                "vehicle": v,
                "overdue": overdue,
                "due_soon": due_soon,
                "total_spent": round((f_cost or 0) + (s_cost or 0) + (r_cost or 0), 2),
            }
            if v["is_archived"]:
                archived_summary.append(item)
            elif v["garage_id"] in owned_garage_ids or v["user_id"] == user["id"]:
                garage_summary.append(item)
            else:
                other_rigs.append(item)

    all_users = conn.execute("SELECT id, username, garage_name, COALESCE(is_active, 1) AS is_active FROM users ORDER BY username ASC").fetchall() if user["is_admin"] else []
    conn.close()

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "user": user,
            "vehicles": vehicles,
            "active_vehicle": active_vehicle,
            "stats": stats,
            "garage_summary": garage_summary,
            "other_rigs": other_rigs,
            "archived_summary": archived_summary,
            "all_users": all_users,
            "fuel_logs": fuel_logs,
            "service_records": service_records,
            "repairs": repairs,
            "reminders": reminders,
            "odometer_logs": odometer_logs,
            "today": date.today().isoformat(),
            "ai_enabled": get_ai_config()["enabled"],
            "version": APP_VERSION,
        },
    )

@router.post("/vehicles")
def add_vehicle(
    name: str = Form(...),
    year: Optional[str] = Form(None),
    make: str = Form(""),
    model: str = Form(""),
    vin: str = Form(""),
    license_plate: str = Form(""),
    odometer: int = Form(0),
    fuel_type: str = Form("Gasoline"),
    requires_def: Optional[str] = Form(None),
    odo_remind_days: Optional[str] = Form(None),
    user: dict = Depends(require_user),
):
    """Create a new vehicle inside the signed-in user's garage."""
    conn = get_db()
    ug = conn.execute("SELECT garage_id FROM user_garages WHERE user_id = ? LIMIT 1", (user["id"],)).fetchone()
    garage_id = ug["garage_id"] if ug else None
    if not garage_id:
        g_name = user.get("garage_name") or f"{user['username']}'s Garage"
        cur_g = conn.execute("INSERT INTO garages (name) VALUES (?)", (g_name,))
        garage_id = cur_g.lastrowid
        conn.execute("INSERT INTO user_garages (user_id, garage_id, role) VALUES (?, ?, 'owner')", (user["id"], garage_id))

    cur = conn.execute(
        """INSERT INTO vehicles (user_id, garage_id, name, year, make, model, vin, license_plate, odometer, fuel_type, requires_def, odo_remind_days, last_odo_date)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (user["id"], garage_id, name.strip(), to_int(year), make.strip(), model.strip(), vin.strip(), license_plate.strip(), odometer, fuel_type, 1 if requires_def else 0, to_int(odo_remind_days), date.today().isoformat()),
    )
    conn.commit()
    vid = cur.lastrowid
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vid}", status_code=302)

@router.post("/vehicles/{vehicle_id}/edit")
def edit_vehicle(
    vehicle_id: int,
    name: str = Form(...),
    year: Optional[str] = Form(None),
    make: str = Form(""),
    model: str = Form(""),
    vin: str = Form(""),
    license_plate: str = Form(""),
    odometer: int = Form(0),
    fuel_type: str = Form("Gasoline"),
    requires_def: Optional[str] = Form(None),
    odo_remind_days: Optional[str] = Form(None),
    user: dict = Depends(require_user),
):
    """Update vehicle specs, odometer, or DEF flag."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute(
        "UPDATE vehicles SET name=?, year=?, make=?, model=?, vin=?, license_plate=?, odometer=?, fuel_type=?, requires_def=?, odo_remind_days=? WHERE id=?",
        (name.strip(), to_int(year), make.strip(), model.strip(), vin.strip(), license_plate.strip(), odometer, fuel_type, 1 if requires_def else 0, to_int(odo_remind_days), vehicle_id),
    )
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/archive")
def toggle_archive_vehicle(vehicle_id: int, user: dict = Depends(require_user)):
    """Soft-archive or restore a vehicle while preserving all historical logs."""
    conn = get_db()
    v = get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("UPDATE vehicles SET is_archived = ? WHERE id = ?", (0 if v["is_archived"] else 1, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse("/", status_code=302)

@router.post("/vehicles/{vehicle_id}/transfer")
def transfer_vehicle(vehicle_id: int, new_user_id: int = Form(...), user: dict = Depends(require_user)):
    """Admin-only: Transfer a single vehicle to another user's garage."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    if not conn.execute("SELECT id FROM users WHERE id = ?", (new_user_id,)).fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Target user not found")
    
    target_ug = conn.execute("SELECT garage_id FROM user_garages WHERE user_id = ? LIMIT 1", (new_user_id,)).fetchone()
    target_garage_id = target_ug["garage_id"] if target_ug else None
    if not target_garage_id:
        t_user = conn.execute("SELECT username, garage_name FROM users WHERE id = ?", (new_user_id,)).fetchone()
        g_name = (t_user["garage_name"] if t_user else None) or "Garage"
        cur_g = conn.execute("INSERT INTO garages (name) VALUES (?)", (g_name,))
        target_garage_id = cur_g.lastrowid
        conn.execute("INSERT INTO user_garages (user_id, garage_id, role) VALUES (?, ?, 'owner')", (new_user_id, target_garage_id))

    conn.execute("UPDATE vehicles SET user_id = ?, garage_id = ? WHERE id = ?", (new_user_id, target_garage_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/delete")
def delete_vehicle(vehicle_id: int, user: dict = Depends(require_user)):
    """Admin-only: Permanently delete a vehicle and all cascaded records."""
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Only admins can permanently delete vehicles")
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
    conn.commit()
    conn.close()
    return RedirectResponse("/", status_code=302)

@router.post("/vehicles/{vehicle_id}/star")
def toggle_star_vehicle(vehicle_id: int, next_url: str = Form("/"), user: dict = Depends(require_user)):
    """Toggle favorite star status so frequently used vehicles appear first."""
    conn = get_db()
    v = get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("UPDATE vehicles SET is_starred = ? WHERE id = ?", (0 if v["is_starred"] else 1, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(next_url, status_code=302)

@router.post("/vehicles/{vehicle_id}/odometer")
def update_odometer_manual(vehicle_id: int, odometer: int = Form(...), log_date: str = Form(""), source: str = Form("Manual"), notes: str = Form(""), user: dict = Depends(require_user)):
    """Record a verified odometer check-in log and advance the vehicle's current mileage."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    dt = log_date or date.today().isoformat()
    conn.execute("INSERT INTO odometer_logs (vehicle_id, date, odometer, source, notes) VALUES (?, ?, ?, ?, ?)", (vehicle_id, dt, odometer, source or "Manual", notes.strip()))
    conn.execute("UPDATE vehicles SET odometer = MAX(COALESCE(odometer, 0), ?), last_odo_date = ? WHERE id = ?", (odometer, dt, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/odometer/{odo_id}/edit")
def edit_odometer_log(vehicle_id: int, odo_id: int, odometer: int = Form(...), log_date: str = Form(...), notes: str = Form(""), user: dict = Depends(require_user)):
    """Edit a logged odometer check-in entry and recalculate current vehicle mileage."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("UPDATE odometer_logs SET date = ?, odometer = ?, notes = ? WHERE id = ? AND vehicle_id = ?", (log_date, odometer, notes.strip(), odo_id, vehicle_id))
    recalc_vehicle_odo(conn, vehicle_id)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/odometer/{odo_id}/delete")
def delete_odometer_log(vehicle_id: int, odo_id: int, user: dict = Depends(require_user)):
    """Delete an erroneous odometer check-in entry and recalculate current vehicle mileage."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM odometer_logs WHERE id = ? AND vehicle_id = ?", (odo_id, vehicle_id))
    recalc_vehicle_odo(conn, vehicle_id)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/api/odometer-scan")
async def scan_odometer_preview(photo: UploadFile = File(...), user: dict = Depends(require_user)):
    """Extract odometer mileage from a dash photo via AI Vision without saving until user confirms."""
    img_bytes = await photo.read()
    try:
        parsed = await parse_images_with_ai([(img_bytes, photo.content_type or "image/jpeg")], "Extract ONLY the dashboard odometer mileage integer.")
    except Exception as exc:
        return JSONResponse(status_code=400, content={"error": f"AI Vision error: {exc}"})
    if "error" in parsed:
        return JSONResponse(status_code=400, content=parsed)
    if not parsed.get("odometer"):
        return JSONResponse(status_code=400, content={"error": "Could not read a clear odometer number from that photo."})
    return {"status": "ok", "odometer": int(parsed["odometer"])}
