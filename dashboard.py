"""JobClaw web dashboard — read-only view of applications and stats.

Run:
  python run.py --dashboard
  # or directly:
  uvicorn dashboard:app --reload

Access at http://localhost:8000
For remote access via Cloudflare Tunnel:
  cloudflared tunnel --url http://localhost:8000
"""

from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from jobclaw.tracking import get_all_applications, get_all_skipped, get_stats, init_db

DB_PATH = Path("jobclaw.db")
DASHBOARD_HTML = Path(__file__).parent / "dashboard.html"

app = FastAPI(title="JobClaw Dashboard", docs_url=None, redoc_url=None)


@app.on_event("startup")
def startup():
    init_db(DB_PATH)


@app.get("/", response_class=HTMLResponse)
def index():
    return DASHBOARD_HTML.read_text()


@app.get("/api/stats")
def api_stats():
    return JSONResponse(get_stats(DB_PATH))


@app.get("/api/applications")
def api_applications(limit: int = 200, status: str = ""):
    rows = get_all_applications(DB_PATH)
    if status:
        rows = [r for r in rows if r.get("status", "") == status]
    return JSONResponse(rows[:limit])


@app.get("/api/skipped")
def api_skipped(limit: int = 200):
    rows = get_all_skipped(DB_PATH)
    return JSONResponse(rows[:limit])
