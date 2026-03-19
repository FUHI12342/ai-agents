"""Trader API server for SHANON integration.

Run: uvicorn trader.api.server:app --host 0.0.0.0 --port 8501
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .routes_status import router as status_router
from .routes_results import router as results_router
from .routes_control import router as control_router
from .routes_market import router as market_router
from .routes_dashboard import router as dashboard_router
from .routes_risk import router as risk_router
from .routes_game import router as game_router

app = FastAPI(
    title="AI Multi-Trader API",
    description="Trading system API for SHANON integration",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # SHANON backend
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(status_router,    prefix="/api/trader", tags=["status"])
app.include_router(results_router,   prefix="/api/trader", tags=["results"])
app.include_router(control_router,   prefix="/api/trader", tags=["control"])
app.include_router(market_router,    prefix="/api/trader", tags=["market"])
app.include_router(dashboard_router, prefix="/api/trader", tags=["dashboard"])
app.include_router(risk_router,      prefix="/api/trader", tags=["risk"])
app.include_router(game_router,      prefix="/api/trader", tags=["game"])


@app.get("/api/trader/health")
async def health():
    """ヘルスチェック"""
    return {"status": "ok", "service": "ai-multi-trader"}
