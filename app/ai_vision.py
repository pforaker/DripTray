# Universal OpenAI-compatible Vision parser (supports Gemini, OpenAI, OpenRouter, and local Ollama).
import base64
import json
import os
import httpx
from app.database import get_db

def get_ai_config() -> dict:
    """Load AI Vision provider config and enabled status from SQLite settings with env fallback."""
    conn = get_db()
    rows = dict(conn.execute("SELECT key, value FROM settings WHERE key IN ('ai_base_url', 'ai_api_key', 'ai_model', 'ai_enabled')").fetchall())
    conn.close()
    b_url = (rows.get("ai_base_url") or os.getenv("AI_BASE_URL", "")).strip().rstrip("/").replace("https://https://", "https://")
    api_k = (rows.get("ai_api_key") or os.getenv("AI_API_KEY", "")).strip()
    mod = (rows.get("ai_model") or os.getenv("AI_MODEL", "")).strip()
    flag = rows.get("ai_enabled", "1")
    is_on = bool(b_url and mod and flag != "0")
    return {"base_url": b_url, "api_key": api_k, "model": mod, "enabled": is_on}

async def parse_images_with_ai(images: list[tuple[bytes, str]], user_note: str = "") -> dict:
    """Send 1 or 2 photos (e.g., pump screen + dash odometer) to a Vision LLM and extract merged JSON fields."""
    cfg = get_ai_config()
    if not cfg["enabled"]:
        return {"error": "AI Vision is not configured. Set AI Base URL and Model in Settings (Admin)."}

    prompt = (
        "Extract vehicle log data from these photo(s) (fuel/DEF pump screen, dashboard odometer, or service/repair receipt). "
        "If multiple photos are provided (e.g., pump screen + dashboard odometer), combine their values into one unified record. "
        "Return ONLY valid JSON with these keys (use null if not visible): "
        "{\"record_type\": \"fuel|service|repair\", \"date\": \"YYYY-MM-DD\", \"odometer\": int, "
        "\"gallons\": float, \"price_per_gallon\": float, \"total_cost\": float, "
        "\"def_gallons\": float, \"def_cost\": float, \"station_or_shop\": str, "
        "\"category\": str, \"symptom\": str, \"title\": str, \"repair_action\": str, \"parts_used\": str, \"notes\": str}. "
        f"User context: {user_note}"
    )

    content_parts = [{"type": "text", "text": prompt}]
    for img_bytes, mime_type in images:
        b64_img = base64.b64encode(img_bytes).decode("utf-8")
        content_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64_img}"}})

    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": content_parts}],
        "temperature": 0.1,
    }

    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(f"{cfg['base_url']}/chat/completions", json=payload, headers=headers)
        resp.raise_for_status()
        raw = resp.json()["choices"][0]["message"]["content"].strip()

    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    return json.loads(raw)

async def parse_image_with_ai(image_bytes: bytes, mime_type: str, user_note: str = "") -> dict:
    """Backward-compatible single-image wrapper around parse_images_with_ai."""
    return await parse_images_with_ai([(image_bytes, mime_type)], user_note)

async def parse_text_command_with_ai(command_text: str, vehicle_names: list[str]) -> dict:
    """Parse natural-language voice/text commands into 1 or more structured vehicle log actions."""
    cfg = get_ai_config()
    if not cfg["base_url"] or not cfg["model"]:
        return {"error": "AI Vision/Text is not configured. Set AI Base URL and Model in Settings (Admin)."}

    prompt = (
        f"You are an assistant for DripTray vehicle maintenance tracker. User's vehicles: {vehicle_names}. "
        "Parse the user's command into a JSON object with a single key \"actions\" containing a list of 1 or more action objects. "
        "Each action object must have: "
        "{\"vehicle_name\": str (closest match from user's vehicles), "
        "\"action_type\": \"odometer|fuel|service|repair\", "
        "\"date\": \"YYYY-MM-DD or null\", "
        "\"odometer\": int or null, "
        "\"gallons\": float or null, \"total_cost\": float or null, "
        "\"def_gallons\": float or null, \"def_cost\": float or null, "
        "\"category\": str or null, \"symptom\": str or null, \"title\": str or null, "
        "\"repair_action\": str or null, \"parts_used\": str or null, \"notes\": str or null}. "
        f"Return ONLY valid JSON. User command: {command_text}"
    )

    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
    }
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(f"{cfg['base_url']}/chat/completions", json=payload, headers=headers)
        resp.raise_for_status()
        raw = resp.json()["choices"][0]["message"]["content"].strip()

    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    return json.loads(raw)
