"""Dashboard HTML serving endpoint."""
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

_DASHBOARD_PATH = Path(__file__).parent.parent / "dashboard" / "index.html"


@router.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
async def dashboard() -> HTMLResponse:
    """AI Multi-Trader ダッシュボードを返す。"""
    html = _DASHBOARD_PATH.read_text(encoding="utf-8")
    return HTMLResponse(content=html)
