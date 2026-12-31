# Vehicle logging routes: Fuel/DEF, Service, Repairs, Reminders, and AI Vision.
from datetime import date
from typing import Optional
from fastapi import Request, APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from app.ai_vision import parse_images_with_ai, parse_text_command_with_ai
from app.auth import require_user
from app.database import get_db
from app.helpers import get_authorized_vehicle, save_upload, to_float, to_int, update_vehicle_odo

router = APIRouter()

@router.post("/vehicles/{vehicle_id}/fuel")
def add_fuel(vehicle_id: int, log_date: str = Form(...), odometer: int = Form(...), gallons: Optional[str] = Form(None), price_per_gallon: Optional[str] = Form(None), total_cost: Optional[str] = Form(None), def_gallons: Optional[str] = Form(None), def_cost: Optional[str] = Form(None), station: str = Form(""), notes: str = Form(""), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    conn = get_db()
    veh = get_authorized_vehicle(conn, vehicle_id, user)
    gal_val, ppg_val, tc_val = to_float(gallons, 0.0) or 0.0, to_float(price_per_gallon), to_float(total_cost)
    dg_val = (to_float(def_gallons, 0.0) or 0.0) if veh["requires_def"] else 0.0
    dc_val = (to_float(def_cost, 0.0) or 0.0) if veh["requires_def"] else 0.0
    if gal_val <= 0 and dg_val <= 0:
        conn.close()
        return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)
    if tc_val is None and ppg_val is not None:
        tc_val = round(gal_val * ppg_val, 2)
    att = save_upload(vehicle_id, photo)
    conn.execute("INSERT INTO fuel_logs (vehicle_id, date, odometer, gallons, price_per_gallon, total_cost, def_gallons, def_cost, station, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (vehicle_id, log_date, odometer, gal_val, ppg_val, tc_val, dg_val, dc_val, station, notes, att))
    update_vehicle_odo(conn, vehicle_id, odometer)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/fuel/{log_id}/edit")
def edit_fuel(vehicle_id: int, log_id: int, log_date: str = Form(...), odometer: int = Form(...), gallons: Optional[str] = Form(None), total_cost: Optional[str] = Form(None), def_gallons: Optional[str] = Form(None), def_cost: Optional[str] = Form(None), notes: str = Form(""), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    conn = get_db()
    veh = get_authorized_vehicle(conn, vehicle_id, user)
    gal_val, tc_val = to_float(gallons, 0.0) or 0.0, to_float(total_cost)
    dg_val = (to_float(def_gallons, 0.0) or 0.0) if veh["requires_def"] else 0.0
    dc_val = (to_float(def_cost, 0.0) or 0.0) if veh["requires_def"] else 0.0
    if gal_val <= 0 and dg_val <= 0:
        conn.close()
        return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)
    att = save_upload(vehicle_id, photo)
    if att:
        conn.execute("UPDATE fuel_logs SET date=?, odometer=?, gallons=?, total_cost=?, def_gallons=?, def_cost=?, notes=?, attachment_path=? WHERE id=? AND vehicle_id=?", (log_date, odometer, gal_val, tc_val, dg_val, dc_val, notes, att, log_id, vehicle_id))
    else:
        conn.execute("UPDATE fuel_logs SET date=?, odometer=?, gallons=?, total_cost=?, def_gallons=?, def_cost=?, notes=? WHERE id=? AND vehicle_id=?", (log_date, odometer, gal_val, tc_val, dg_val, dc_val, notes, log_id, vehicle_id))
    update_vehicle_odo(conn, vehicle_id, odometer)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/fuel/{log_id}/delete")
def delete_fuel(vehicle_id: int, log_id: int, user: dict = Depends(require_user)):
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM fuel_logs WHERE id=? AND vehicle_id=?", (log_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

# --- Preventative Service Records ---
@router.post("/vehicles/{vehicle_id}/service")
def add_service(vehicle_id: int, log_date: str = Form(...), odometer: int = Form(...), category: str = Form(...), title: str = Form(...), parts_used: str = Form(""), cost: Optional[str] = Form(None), shop_or_diy: str = Form("DIY"), notes: str = Form(""), reminder_id: Optional[str] = Form(None), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    """Log a preventative service record and auto-reset any linked maintenance reminder."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    att = save_upload(vehicle_id, photo)
    conn.execute("INSERT INTO service_records (vehicle_id, date, odometer, category, title, parts_used, cost, shop_or_diy, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (vehicle_id, log_date, odometer, category, title, parts_used, to_float(cost, 0.0), shop_or_diy, notes, att))
    update_vehicle_odo(conn, vehicle_id, odometer)
    rid = to_int(reminder_id)
    if rid:
        conn.execute("UPDATE reminders SET last_done_date=?, last_done_odometer=? WHERE id=? AND vehicle_id=?", (log_date, odometer, rid, vehicle_id))
    else:
        conn.execute("UPDATE reminders SET last_done_date=?, last_done_odometer=? WHERE vehicle_id=? AND LOWER(title)=LOWER(?)", (log_date, odometer, vehicle_id, title.strip()))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/service/{rec_id}/edit")
def edit_service(vehicle_id: int, rec_id: int, log_date: str = Form(...), odometer: int = Form(...), category: str = Form(...), title: str = Form(...), parts_used: str = Form(""), cost: Optional[str] = Form(None), notes: str = Form(""), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    att, c_val = save_upload(vehicle_id, photo), to_float(cost, 0.0)
    if att:
        conn.execute("UPDATE service_records SET date=?, odometer=?, category=?, title=?, parts_used=?, cost=?, notes=?, attachment_path=? WHERE id=? AND vehicle_id=?", (log_date, odometer, category, title, parts_used, c_val, notes, att, rec_id, vehicle_id))
    else:
        conn.execute("UPDATE service_records SET date=?, odometer=?, category=?, title=?, parts_used=?, cost=?, notes=? WHERE id=? AND vehicle_id=?", (log_date, odometer, category, title, parts_used, c_val, notes, rec_id, vehicle_id))
    update_vehicle_odo(conn, vehicle_id, odometer)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/service/{rec_id}/delete")
def delete_service(vehicle_id: int, rec_id: int, user: dict = Depends(require_user)):
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM service_records WHERE id=? AND vehicle_id=?", (rec_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

# --- Repairs ---
@router.post("/vehicles/{vehicle_id}/repairs")
def add_repair(vehicle_id: int, log_date: str = Form(...), odometer: int = Form(...), category: str = Form("General"), symptom: str = Form(""), issue: str = Form(...), repair_action: str = Form(""), parts_replaced: str = Form(""), cost: Optional[str] = Form(None), shop_or_diy: str = Form("DIY"), notes: str = Form(""), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    """Log an unscheduled repair with symptom, diagnosis, repair action, parts replaced, and DIY/Shop tag."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    att = save_upload(vehicle_id, photo)
    conn.execute("INSERT INTO repairs (vehicle_id, date, odometer, category, symptom, issue, repair_action, parts_replaced, cost, shop_or_diy, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (vehicle_id, log_date, odometer, category, symptom, issue, repair_action, parts_replaced, to_float(cost, 0.0), shop_or_diy, notes, att))
    update_vehicle_odo(conn, vehicle_id, odometer)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/repairs/{rep_id}/edit")
def edit_repair(vehicle_id: int, rep_id: int, log_date: str = Form(...), odometer: int = Form(...), category: str = Form("General"), symptom: str = Form(""), issue: str = Form(...), repair_action: str = Form(""), parts_replaced: str = Form(""), cost: Optional[str] = Form(None), shop_or_diy: str = Form("DIY"), notes: str = Form(""), photo: Optional[UploadFile] = File(None), user: dict = Depends(require_user)):
    """Edit an existing repair record."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    att, c_val = save_upload(vehicle_id, photo), to_float(cost, 0.0)
    if att:
        conn.execute("UPDATE repairs SET date=?, odometer=?, category=?, symptom=?, issue=?, repair_action=?, parts_replaced=?, cost=?, shop_or_diy=?, notes=?, attachment_path=? WHERE id=? AND vehicle_id=?", (log_date, odometer, category, symptom, issue, repair_action, parts_replaced, c_val, shop_or_diy, notes, att, rep_id, vehicle_id))
    else:
        conn.execute("UPDATE repairs SET date=?, odometer=?, category=?, symptom=?, issue=?, repair_action=?, parts_replaced=?, cost=?, shop_or_diy=?, notes=? WHERE id=? AND vehicle_id=?", (log_date, odometer, category, symptom, issue, repair_action, parts_replaced, c_val, shop_or_diy, notes, rep_id, vehicle_id))
    update_vehicle_odo(conn, vehicle_id, odometer)
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/repairs/{rep_id}/delete")
def delete_repair(vehicle_id: int, rep_id: int, user: dict = Depends(require_user)):
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM repairs WHERE id=? AND vehicle_id=?", (rep_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

# --- Maintenance Reminders ---
@router.post("/vehicles/{vehicle_id}/reminders")
def add_reminder(vehicle_id: int, title: str = Form(...), category: str = Form("Oil & Filter"), interval_miles: Optional[str] = Form(None), interval_months: Optional[str] = Form(None), last_done_date: str = Form(""), last_done_odometer: Optional[str] = Form(None), default_parts: str = Form(""), show_reminder: Optional[str] = Form(None), notes: str = Form(""), user: dict = Depends(require_user)):
    """Create a scheduled maintenance interval and/or saved vehicle fluid/part spec."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("INSERT INTO reminders (vehicle_id, title, category, interval_miles, interval_months, last_done_date, last_done_odometer, default_parts, show_reminder, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (vehicle_id, title.strip(), category, to_int(interval_miles), to_int(interval_months), last_done_date or date.today().isoformat(), to_int(last_done_odometer), default_parts.strip(), 1 if show_reminder else 0, notes))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/reminders/{rem_id}/edit")
def edit_reminder(vehicle_id: int, rem_id: int, title: str = Form(...), category: str = Form("Oil & Filter"), interval_miles: Optional[str] = Form(None), interval_months: Optional[str] = Form(None), last_done_date: str = Form(""), last_done_odometer: Optional[str] = Form(None), default_parts: str = Form(""), show_reminder: Optional[str] = Form(None), notes: str = Form(""), user: dict = Depends(require_user)):
    """Update an existing maintenance interval, part numbers, or alert toggle."""
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("UPDATE reminders SET title=?, category=?, interval_miles=?, interval_months=?, last_done_date=?, last_done_odometer=?, default_parts=?, show_reminder=?, notes=? WHERE id=? AND vehicle_id=?", (title.strip(), category, to_int(interval_miles), to_int(interval_months), last_done_date or date.today().isoformat(), to_int(last_done_odometer), default_parts.strip(), 1 if show_reminder else 0, notes, rem_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/reminders/{rem_id}/done")
def complete_reminder(vehicle_id: int, rem_id: int, user: dict = Depends(require_user)):
    conn = get_db()
    v = get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("UPDATE reminders SET last_done_date=?, last_done_odometer=? WHERE id=? AND vehicle_id=?", (date.today().isoformat(), v["odometer"] or 0, rem_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

@router.post("/vehicles/{vehicle_id}/reminders/{rem_id}/delete")
def delete_reminder(vehicle_id: int, rem_id: int, user: dict = Depends(require_user)):
    conn = get_db()
    get_authorized_vehicle(conn, vehicle_id, user)
    conn.execute("DELETE FROM reminders WHERE id=? AND vehicle_id=?", (rem_id, vehicle_id))
    conn.commit()
    conn.close()
    return RedirectResponse(f"/?vehicle_id={vehicle_id}", status_code=302)

# --- AI Vision Photo Ingestion & Preview Endpoints ---

@router.post("/api/ai-preview")
async def ai_preview_scan(
    photos: list[UploadFile] = File(...),
    note: str = Form(""),
    user: dict = Depends(require_user),
):
    """Parse 1 or 2 photos (e.g. pump screen + odometer) via AI Vision and return extracted JSON for UI pre-fill."""
    valid_photos = [ph for ph in photos if ph and ph.filename]
    if not valid_photos:
        raise HTTPException(status_code=400, detail="Please attach at least one photo.")
    img_pairs = []
    for ph in valid_photos[:2]:
        data = await ph.read()
        img_pairs.append((data, ph.content_type or "image/jpeg"))
    try:
        parsed = await parse_images_with_ai(img_pairs, note)
    except Exception as exc:
        return JSONResponse(status_code=400, content={"error": f"AI Vision error: {exc}"})
    if "error" in parsed:
        return JSONResponse(status_code=400, content=parsed)
    return {"status": "ok", "extracted": parsed}

@router.post("/api/ai-log")
async def ai_assistant_log(
    photos: list[UploadFile] = File(...),
    vehicle_name: str = Form(""),
    note: str = Form(""),
    user: dict = Depends(require_user),
):
    """Parse 1 or 2 photos via AI Vision and save directly to the matching vehicle's logs (for phone shortcuts)."""
    valid_photos = [ph for ph in photos if ph and ph.filename]
    if not valid_photos:
        raise HTTPException(status_code=400, detail="No photo uploaded")

    conn = get_db()
    vehicles = conn.execute("SELECT * FROM vehicles WHERE user_id = ? AND COALESCE(is_archived, 0) = 0", (user["id"],)).fetchall()
    if not vehicles:
        conn.close()
        raise HTTPException(status_code=400, detail="No active vehicles found for user")

    target = next((v for v in vehicles if vehicle_name and vehicle_name.lower() in v["name"].lower()), vehicles[0])
    img_pairs = []
    for ph in valid_photos[:2]:
        data = await ph.read()
        ph.file.seek(0)
        img_pairs.append((data, ph.content_type or "image/jpeg"))

    att_path = save_upload(target["id"], valid_photos[0])
    try:
        parsed = await parse_images_with_ai(img_pairs, note)
    except Exception as exc:
        conn.close()
        return JSONResponse(status_code=400, content={"error": f"AI Vision error: {exc}"})

    if "error" in parsed:
        conn.close()
        return JSONResponse(status_code=400, content=parsed)

    rec_type = parsed.get("record_type") or "fuel"
    log_date = parsed.get("date") or date.today().isoformat()
    odo = parsed.get("odometer") or target["odometer"] or 0

    if rec_type == "fuel":
        dg = (parsed.get("def_gallons") or 0) if target["requires_def"] else 0
        dc = (parsed.get("def_cost") or 0) if target["requires_def"] else 0
        conn.execute("INSERT INTO fuel_logs (vehicle_id, date, odometer, gallons, price_per_gallon, total_cost, def_gallons, def_cost, station, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], log_date, odo, parsed.get("gallons") or 0, parsed.get("price_per_gallon"), parsed.get("total_cost"), dg, dc, parsed.get("station_or_shop") or "", parsed.get("notes") or note, att_path))
    elif rec_type == "service":
        conn.execute("INSERT INTO service_records (vehicle_id, date, odometer, category, title, parts_used, cost, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], log_date, odo, parsed.get("category") or "Oil & Filter", parsed.get("title") or "AI Logged Service", parsed.get("parts_used") or "", parsed.get("total_cost") or 0, parsed.get("notes") or note, att_path))
    else:
        conn.execute("INSERT INTO repairs (vehicle_id, date, odometer, category, symptom, issue, repair_action, parts_replaced, cost, notes, attachment_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], log_date, odo, parsed.get("category") or "Engine / Fuel", parsed.get("symptom") or "", parsed.get("title") or "AI Logged Repair", parsed.get("repair_action") or "", parsed.get("parts_used") or "", parsed.get("total_cost") or 0, parsed.get("notes") or note, att_path))

    update_vehicle_odo(conn, target["id"], odo)
    conn.commit()
    conn.close()
    return {"status": "logged", "vehicle": target["name"], "extracted": parsed, "attachment": att_path}

@router.post("/api/ai-command")
async def ai_voice_text_command(request: Request, user: dict = Depends(require_user)):
    """Execute one or more natural-language voice/text logging commands (JSON or Form text)."""
    ct = request.headers.get("content-type", "")
    if "application/json" in ct:
        body = await request.json()
        cmd_text = (body.get("text") or body.get("command") or "").strip()
    else:
        form = await request.form()
        cmd_text = (form.get("text") or form.get("command") or "").strip()

    if not cmd_text:
        raise HTTPException(status_code=400, detail="Command text is required")

    conn = get_db()
    if user["is_admin"]:
        vehicles = conn.execute("SELECT * FROM vehicles WHERE COALESCE(is_archived, 0) = 0").fetchall()
    else:
        vehicles = conn.execute("SELECT * FROM vehicles WHERE user_id = ? AND COALESCE(is_archived, 0) = 0", (user["id"],)).fetchall()
    if not vehicles:
        conn.close()
        raise HTTPException(status_code=400, detail="No active vehicles found")

    try:
        parsed = await parse_text_command_with_ai(cmd_text, [v["name"] for v in vehicles])
    except Exception as exc:
        conn.close()
        return JSONResponse(status_code=400, content={"error": f"AI error: {exc}"})

    if "error" in parsed:
        conn.close()
        return JSONResponse(status_code=400, content=parsed)

    results = []
    for act in parsed.get("actions", []):
        vname = (act.get("vehicle_name") or "").lower()
        target = next((v for v in vehicles if vname and (vname in v["name"].lower() or v["name"].lower() in vname)), vehicles[0])
        atype = act.get("action_type") or "odometer"
        dt = act.get("date") or date.today().isoformat()
        odo = int(act["odometer"]) if act.get("odometer") else (target["odometer"] or 0)

        if atype == "odometer" and act.get("odometer"):
            conn.execute("INSERT INTO odometer_logs (vehicle_id, date, odometer, source, notes) VALUES (?, ?, ?, 'Voice/AI', ?)", (target["id"], dt, odo, act.get("notes") or cmd_text))
            update_vehicle_odo(conn, target["id"], odo)
            results.append(f"{target['name']}: Odometer -> {odo:,} mi")
        elif atype == "fuel":
            dg = (act.get("def_gallons") or 0) if target["requires_def"] else 0
            dc = (act.get("def_cost") or 0) if target["requires_def"] else 0
            conn.execute("INSERT INTO fuel_logs (vehicle_id, date, odometer, gallons, total_cost, def_gallons, def_cost, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], dt, odo, act.get("gallons") or 0, act.get("total_cost"), dg, dc, act.get("notes") or cmd_text))
            update_vehicle_odo(conn, target["id"], odo)
            results.append(f"{target['name']}: Fuel {act.get('gallons') or 0} gal (${act.get('total_cost') or 0})")
        elif atype == "service":
            conn.execute("INSERT INTO service_records (vehicle_id, date, odometer, category, title, parts_used, cost, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], dt, odo, act.get("category") or "Oil & Filter", act.get("title") or "Voice Logged Service", act.get("parts_used") or "", act.get("total_cost") or 0, act.get("notes") or cmd_text))
            update_vehicle_odo(conn, target["id"], odo)
            results.append(f"{target['name']}: Service '{act.get('title')}'")
        elif atype == "repair":
            conn.execute("INSERT INTO repairs (vehicle_id, date, odometer, category, symptom, issue, repair_action, parts_replaced, cost, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (target["id"], dt, odo, act.get("category") or "Engine / Fuel", act.get("symptom") or "", act.get("title") or "Voice Logged Repair", act.get("repair_action") or "", act.get("parts_used") or "", act.get("total_cost") or 0, act.get("notes") or cmd_text))
            update_vehicle_odo(conn, target["id"], odo)
            results.append(f"{target['name']}: Repair '{act.get('title')}'")

    conn.commit()
    conn.close()
    return {"status": "ok", "summary": results, "raw": parsed}
