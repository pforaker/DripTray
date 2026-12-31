# Password hashing, API token generation, and session/Bearer authentication helpers.
import secrets
from typing import Optional
import bcrypt
from fastapi import HTTPException, Request
from app.database import get_db

def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with a random salt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

def verify_password(password: str, hashed: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))

def generate_api_key() -> str:
    """Generate a URL-safe personal Bearer API token prefixed with dt_."""
    return f"dt_{secrets.token_urlsafe(32)}"

def get_current_user(request: Request) -> Optional[dict]:
    """Resolve the active user via Authorization Bearer token or signed web session cookie."""
    # 1. Check Bearer API key (used by phone shortcuts and AI assistants)
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "").strip()
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE api_key = ? AND COALESCE(is_active, 1) = 1", (token,)).fetchone()
        conn.close()
        if user:
            return dict(user)

    # 2. Fall back to browser session cookie
    user_id = request.session.get("user_id")
    if user_id:
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ? AND COALESCE(is_active, 1) = 1", (user_id,)).fetchone()
        conn.close()
        if user:
            return dict(user)

    return None

def require_user(request: Request) -> dict:
    """FastAPI dependency enforcing an authenticated, active user."""
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user
