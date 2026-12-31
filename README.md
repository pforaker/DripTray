# DripTray

**Self-hosted, offline-capable vehicle fuel, DEF, preventative maintenance, and repair tracker** built with FastAPI, SQLite, and local Tailwind CSS. Designed for DIY mechanics, multi-vehicle households, and home servers (Docker / Unraid).

## Key Features
- **100% Offline-Capable LAN Web App & PWA:** Zero external CDN dependencies; works on air-gapped networks and installs to mobile home screens.
- **Multi-User Garages & Admin Fleet Management:** Each user gets their own garage (plus optional public self-registration toggle), rig archiving/restoring, and single-rig or full-garage transfers.
- **Fuel & Conditional DEF Tracking:** Automatic Avg MPG, Last Fill-Up MPG, DEF economy (`mi/gal`), Total Spend, and Operating Cost per Mile.
- **Maintenance Intervals & Fluid/Part Specs:** Store oil capacities, filter part numbers, and mileage/month cycles per vehicle—with 1-click pre-filled service logging and pulsing `DUE SOON` / `OVERDUE` alerts.
- **Structured Repair Troubleshooting Logs:** Track *Vehicle System*, *Reported Issue*, *Diagnosis*, *Repair Action*, *Parts Replaced*, *DIY vs. Shop*, and receipt/part photos.
- **Odometer Check-Ins:** Manual or AI-verified dash photo mileage check-ins with optional recurring reminders and full edit/delete history.
- **Optional AI Vision & Voice/Text Logging:** Connect Google Gemini, OpenAI, OpenRouter, or local Ollama in Admin Settings to scan pump screens/receipts (`POST /api/ai-log`) or dictate multi-rig updates (`POST /api/ai-command`).

## Quick Start (Docker Compose)
```yaml
services:
  driptray:
    build: .
    container_name: driptray
    restart: unless-stopped
    ports:
      - "8080:8080"
    volumes:
      - ./data:/data
    environment:
      - SECRET_KEY=change-this-to-a-random-secret
```
Run `docker compose up -d --build`, open `http://localhost:8080`, and create your initial Admin account.

## Unraid Installation
1. Copy `unraid/my-DripTray.xml` into `/boot/config/plugins/dockerMan/templates-user/` on your Unraid flash drive (or configure a new container pointing to `/mnt/user/appdata/driptray` mapped to `/data` on port `8080`).
2. Replace `YOUR_GITHUB_USER` in the repository field with your GitHub Container Registry path.

## License
Licensed under the **GNU General Public License v3.0 (GPLv3)** — see `app/LICENSE` or `/license` in the web UI.
