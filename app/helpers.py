from datetime import date
"""Reusable helper functions for form parsing, file uploads, access control, and analytics."""

import random
import uuid
from pathlib import Path
from typing import Optional
from fastapi import HTTPException, UploadFile
from app.database import UPLOAD_DIR

GARAGE_SUFFIXES = [
    "Grease Pit", "Wrench Cave", "Torque Barn", "Speed Shop",
    "Gearbox", "Motor Pool", "Oil Pan", "Pit Lane", "Bumper-to-Bumper Bay",
]

def make_garage_name(username: str) -> str:
    """Generate a playful default garage name for a new user."""
    clean = username.strip().capitalize()
    return f"{clean}'s {random.choice(GARAGE_SUFFIXES)}"

def to_float(val: Optional[str], default: Optional[float] = None) -> Optional[float]:
    """Safely parse optional HTML form strings into floats without 422 errors on empty fields."""
    if val is None or str(val).strip() == "":
        return default
    return float(val)

def to_int(val: Optional[str], default: Optional[int] = None) -> Optional[int]:
    """Safely parse optional HTML form strings into integers."""
    if val is None or str(val).strip() == "":
        return default
    return int(float(val))

def save_upload(vehicle_id: int, upload: Optional[UploadFile]) -> Optional[str]:
    """Save an uploaded receipt/pump photo under /data/uploads/<vehicle_id>/ and return its relative path."""
    if not upload or not upload.filename:
        return None
    ext = Path(upload.filename).suffix.lower() or ".jpg"
    rel_dir = Path(str(vehicle_id))
    (UPLOAD_DIR / rel_dir).mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    with open(UPLOAD_DIR / rel_dir / filename, "wb") as f:
        f.write(upload.file.read())
    return f"{vehicle_id}/{filename}"

def update_vehicle_odo(conn, vehicle_id: int, new_odo: int) -> None:
    """Advance the vehicle odometer only if the newly logged reading is higher than the current one."""
    if new_odo:
        conn.execute(
            "UPDATE vehicles SET odometer = MAX(COALESCE(odometer, 0), ?), last_odo_date = ? WHERE id = ?",
            (new_odo, date.today().isoformat(), vehicle_id),
        )

def get_authorized_vehicle(conn, vehicle_id: int, user: dict):
    """Fetch a vehicle and verify that the user has access to its garage or has admin privileges."""
    v = conn.execute("SELECT * FROM vehicles WHERE id = ?", (vehicle_id,)).fetchone()
    if not v:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    if not user["is_admin"]:
        has_access = conn.execute(
            "SELECT 1 FROM user_garages WHERE user_id = ? AND garage_id = ?",
            (user["id"], v["garage_id"])
        ).fetchone() if v["garage_id"] else None
        if not has_access and v["user_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Not authorized to access this vehicle")
    return v

def compute_vehicle_stats(vehicle, fuel_logs, service_records, repairs) -> dict:
    """Calculate Avg MPG, Last Fill-Up MPG, DEF economy, Total Spend, and Operating Cost/Mile."""
    stats = {
        "avg_mpg": None, "last_mpg": None, "total_spend": 0.0,
        "cost_per_mile": None, "tracked_miles": 0,
        "def_gal": 0.0, "def_cost": 0.0, "miles_per_def": None,
    }

    # Sum all fuel, DEF, maintenance, and repair dollars
    f_spend = sum((r["total_cost"] or 0) + (r["def_cost"] or 0) for r in fuel_logs)
    s_spend = sum((r["cost"] or 0) for r in service_records)
    r_spend = sum((r["cost"] or 0) for r in repairs)
    stats["total_spend"] = round(f_spend + s_spend + r_spend, 2)

    # Sort fuel fill-ups by odometer ascending so MPG math stays accurate even for backdated receipts
    fuel_fills = sorted(
        [r for r in fuel_logs if (r["gallons"] or 0) > 0 and (r["odometer"] or 0) > 0],
        key=lambda x: (x["odometer"], x["id"]),
    )
    if len(fuel_fills) >= 2:
        # Exclude baseline first fill-up gallons since that fuel was burned prior to the first reading
        span = fuel_fills[-1]["odometer"] - fuel_fills[0]["odometer"]
        gal_used = sum(r["gallons"] for r in fuel_fills[1:])
        if span > 0 and gal_used > 0:
            stats["avg_mpg"] = round(span / gal_used, 1)
        last_span = fuel_fills[-1]["odometer"] - fuel_fills[-2]["odometer"]
        if last_span > 0 and fuel_fills[-1]["gallons"] > 0:
            stats["last_mpg"] = round(last_span / fuel_fills[-1]["gallons"], 1)

    # Operating Cost / Mile spans earliest to latest odometer across all log categories
    all_odos = [r["odometer"] for r in (*fuel_logs, *service_records, *repairs) if (r["odometer"] or 0) > 0]
    if len(all_odos) >= 2:
        t_miles = max(all_odos) - min(all_odos)
        stats["tracked_miles"] = t_miles
        if t_miles > 0 and stats["total_spend"] > 0:
            stats["cost_per_mile"] = round(stats["total_spend"] / t_miles, 2)

    # DEF totals and miles-per-gallon rate for DEF-equipped diesel rigs
    if vehicle["requires_def"]:
        stats["def_gal"] = round(sum((r["def_gallons"] or 0) for r in fuel_logs), 2)
        stats["def_cost"] = round(sum((r["def_cost"] or 0) for r in fuel_logs), 2)
        def_fills = sorted(
            [r for r in fuel_logs if (r["def_gallons"] or 0) > 0 and (r["odometer"] or 0) > 0],
            key=lambda x: (x["odometer"], x["id"]),
        )
        if len(def_fills) >= 2:
            d_span = def_fills[-1]["odometer"] - def_fills[0]["odometer"]
            d_used = sum(r["def_gallons"] for r in def_fills[1:])
            if d_span > 0 and d_used > 0:
                stats["miles_per_def"] = round(d_span / d_used, 0)

    return stats

def recalc_vehicle_odo(conn, vehicle_id: int) -> None:
    """Recalculate vehicle odometer from the highest reading across all fuel, service, repair, and check-in logs."""
    row = conn.execute(
        """SELECT MAX(odo) AS max_odo FROM (
            SELECT MAX(odometer) AS odo FROM fuel_logs WHERE vehicle_id = ?
            UNION ALL SELECT MAX(odometer) FROM service_records WHERE vehicle_id = ?
            UNION ALL SELECT MAX(odometer) FROM repairs WHERE vehicle_id = ?
            UNION ALL SELECT MAX(odometer) FROM odometer_logs WHERE vehicle_id = ?
        )""",
        (vehicle_id, vehicle_id, vehicle_id, vehicle_id),
    ).fetchone()
    if row and row["max_odo"] is not None:
        last_dt = conn.execute("SELECT MAX(date) FROM odometer_logs WHERE vehicle_id = ?", (vehicle_id,)).fetchone()[0]
        conn.execute("UPDATE vehicles SET odometer = ?, last_odo_date = COALESCE(?, last_odo_date) WHERE id = ?", (row["max_odo"], last_dt, vehicle_id))
