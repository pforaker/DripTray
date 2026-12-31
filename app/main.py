from contextlib import asynccontextmanager
import logging
import os
import secrets
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.database import APP_VERSION, UPLOAD_DIR, init_db
from app.routers import auth_routes, log_routes, vehicle_routes

BASE_DIR = Path(__file__).resolve().parent

SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = secrets.token_hex(32)
    logging.warning("SECRET_KEY environment variable not set! Using an auto-generated random secret key. Sessions will be invalidated on restart.")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite database tables and run safe schema migrations on startup."""
    init_db()
    yield

app = FastAPI(title="DripTray", version=APP_VERSION, lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    same_site="lax",
    https_only=os.getenv("COOKIE_SECURE", "false").lower() == "true",
)

# Mount static PWA assets and persistent user upload directory
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

# Register modular feature routers
app.include_router(auth_routes.router)
app.include_router(vehicle_routes.router)
app.include_router(log_routes.router)

@app.get("/api/version")
def api_version() -> dict:
    """Return running app version and open-source license metadata."""
    return {"app": "DripTray", "version": APP_VERSION, "license": "GPL-3.0-or-later"}

@app.get("/license", response_class=HTMLResponse)
def view_license() -> str:
    """Render the full GNU GPLv3 license text in the browser."""
    lic_path = BASE_DIR / "LICENSE"
    body = lic_path.read_text() if lic_path.exists() else "GNU General Public License v3.0 (GPLv3)"
    return f"<html><body style='background:#020617;color:#cbd5e1;font-family:monospace;padding:2rem;white-space:pre-wrap;'>{body}</body></html>"

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Serve the SVG app icon when browsers request /favicon.ico directly."""
    return RedirectResponse("/static/icon.svg", status_code=302)
