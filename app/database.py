# SQLite database connection, schema initialization, and safe column migrations.
import os
import sqlite3
from pathlib import Path

APP_VERSION = "1.0.0"

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "driptray.db"
UPLOAD_DIR = DATA_DIR / "uploads"

def get_db() -> sqlite3.Connection:
    """Open a SQLite connection with Row dict access, WAL mode, timeout, and foreign key enforcement."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db() -> None:
    """Create core tables if missing and apply non-destructive schema upgrades."""
    conn = get_db()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        api_key TEXT UNIQUE,
        is_admin INTEGER DEFAULT 0,
        garage_name TEXT,
        is_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS garages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS user_garages (
        user_id INTEGER NOT NULL,
        garage_id INTEGER NOT NULL,
        role TEXT DEFAULT 'member',
        PRIMARY KEY (user_id, garage_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (garage_id) REFERENCES garages(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS vehicles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        garage_id INTEGER,
        name TEXT NOT NULL,
        year INTEGER,
        make TEXT,
        model TEXT,
        vin TEXT,
        license_plate TEXT,
        odometer INTEGER DEFAULT 0,
        fuel_type TEXT DEFAULT 'Gasoline',
        requires_def INTEGER DEFAULT 0,
        is_archived INTEGER DEFAULT 0,
        is_starred INTEGER DEFAULT 0,
        odo_remind_days INTEGER,
        last_odo_date TEXT,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (garage_id) REFERENCES garages(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS fuel_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vehicle_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        odometer INTEGER NOT NULL,
        gallons REAL NOT NULL,
        price_per_gallon REAL,
        total_cost REAL,
        full_tank INTEGER DEFAULT 1,
        def_gallons REAL DEFAULT 0,
        def_cost REAL DEFAULT 0,
        station TEXT,
        notes TEXT,
        attachment_path TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS service_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vehicle_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        odometer INTEGER NOT NULL,
        category TEXT NOT NULL,
        title TEXT NOT NULL,
        parts_used TEXT,
        cost REAL DEFAULT 0,
        shop_or_diy TEXT DEFAULT 'DIY',
        notes TEXT,
        attachment_path TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS repairs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vehicle_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        odometer INTEGER NOT NULL,
        issue TEXT NOT NULL,
        parts_replaced TEXT,
        cost REAL DEFAULT 0,
        notes TEXT,
        attachment_path TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vehicle_id INTEGER NOT NULL,
        title TEXT NOT NULL,
        category TEXT DEFAULT 'Maintenance',
        interval_miles INTEGER,
        interval_months INTEGER,
        last_done_date TEXT,
        last_done_odometer INTEGER,
        default_parts TEXT,
        show_reminder INTEGER DEFAULT 1,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS odometer_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vehicle_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        odometer INTEGER NOT NULL,
        source TEXT DEFAULT 'Manual',
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
    );
    """)

    # Non-destructive column migrations for existing v0.1.0 databases
    u_cols = [r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()]
    if "garage_name" not in u_cols:
        cur.execute("ALTER TABLE users ADD COLUMN garage_name TEXT")
    if "is_active" not in u_cols:
        cur.execute("ALTER TABLE users ADD COLUMN is_active INTEGER DEFAULT 1")

    v_cols = [r[1] for r in cur.execute("PRAGMA table_info(vehicles)").fetchall()]
    if "garage_id" not in v_cols:
        cur.execute("ALTER TABLE vehicles ADD COLUMN garage_id INTEGER")
    if "is_archived" not in v_cols:
        cur.execute("ALTER TABLE vehicles ADD COLUMN is_archived INTEGER DEFAULT 0")
    if "is_starred" not in v_cols:
        cur.execute("ALTER TABLE vehicles ADD COLUMN is_starred INTEGER DEFAULT 0")
    if "odo_remind_days" not in v_cols:
        cur.execute("ALTER TABLE vehicles ADD COLUMN odo_remind_days INTEGER")
    if "last_odo_date" not in v_cols:
        cur.execute("ALTER TABLE vehicles ADD COLUMN last_odo_date TEXT")

    # Seed garages and user_garages for existing users and vehicles
    users_without_garage = cur.execute("""
        SELECT u.id, u.garage_name, u.username FROM users u
        WHERE NOT EXISTS (SELECT 1 FROM user_garages ug WHERE ug.user_id = u.id)
    """).fetchall()

    for u in users_without_garage:
        g_name = u["garage_name"] or f"{u['username']}'s Garage"
        cur.execute("INSERT INTO garages (name) VALUES (?)", (g_name,))
        g_id = cur.lastrowid
        cur.execute("INSERT INTO user_garages (user_id, garage_id, role) VALUES (?, ?, 'owner')", (u["id"], g_id))

    vehicles_without_garage = cur.execute("SELECT id, user_id FROM vehicles WHERE garage_id IS NULL").fetchall()
    for v in vehicles_without_garage:
        ug = cur.execute("SELECT garage_id FROM user_garages WHERE user_id = ? LIMIT 1", (v["user_id"],)).fetchone()
        if ug:
            cur.execute("UPDATE vehicles SET garage_id = ? WHERE id = ?", (ug["garage_id"], v["id"]))
        else:
            u_info = cur.execute("SELECT username, garage_name FROM users WHERE id = ?", (v["user_id"],)).fetchone()
            g_name = (u_info["garage_name"] if u_info else None) or "Default Garage"
            cur.execute("INSERT INTO garages (name) VALUES (?)", (g_name,))
            g_id = cur.lastrowid
            cur.execute("INSERT INTO user_garages (user_id, garage_id, role) VALUES (?, ?, 'owner')", (v["user_id"], g_id))
            cur.execute("UPDATE vehicles SET garage_id = ? WHERE id = ?", (g_id, v["id"]))

    r_cols = [r[1] for r in cur.execute("PRAGMA table_info(reminders)").fetchall()]
    if "default_parts" not in r_cols:
        cur.execute("ALTER TABLE reminders ADD COLUMN default_parts TEXT")
    if "show_reminder" not in r_cols:
        cur.execute("ALTER TABLE reminders ADD COLUMN show_reminder INTEGER DEFAULT 1")

    rep_cols = [r[1] for r in cur.execute("PRAGMA table_info(repairs)").fetchall()]
    for col, col_def in [("category", "TEXT DEFAULT 'General'"), ("symptom", "TEXT"), ("repair_action", "TEXT"), ("shop_or_diy", "TEXT DEFAULT 'DIY'")]:
        if col not in rep_cols:
            cur.execute(f"ALTER TABLE repairs ADD COLUMN {col} {col_def}")

    conn.commit()
    conn.close()
