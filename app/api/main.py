"""FastAPI app: the agent's HTTP surface + static web chat UI.

Endpoints
  POST /api/chat            conversational agent turn (used by the web UI)
  GET  /api/hubs            list hubs
  GET  /api/rankings        deterministic ranking (region/hazard filters)
  GET  /api/hubs/{id}/score full WDRS breakdown for a hub
  GET  /api/health          liveness + whether the LLM key is configured
"""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import alerts
from app.agent import orchestrator
from app.agent.llm import MissingAPIKey
from app.config import GEMINI_API_KEY, GEMINI_MODEL
from app.db import store
from app.scoring import service

WEB_DIR = Path(__file__).resolve().parent.parent.parent / "web"

app = FastAPI(title="Weather Risk Intelligence Agent", version="1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


def _seed_if_empty() -> None:
    """Safety net for a fresh deploy whose DB shipped empty (e.g. the pre-seeded
    cache was not committed). Fetches + scores every hub in a background thread so
    the server starts accepting requests immediately rather than blocking on the
    network. A no-op when scores already exist (the normal case)."""
    try:
        if store.all_latest_scores():
            return
    except Exception:
        return

    def _work() -> None:
        from app.config import load_hubs
        from app.scoring import engine
        for hub in load_hubs():
            try:
                r = engine.score_hub(hub)
                store.save_score(hub["id"], r["overall"], r["band"], r)
            except Exception:
                continue

    threading.Thread(target=_work, daemon=True).start()


@app.on_event("startup")
def _startup() -> None:
    store.init_db()
    _seed_if_empty()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "llm_configured": bool(GEMINI_API_KEY),
            "model": GEMINI_MODEL}


@app.get("/api/hubs")
def list_hubs() -> dict:
    return {"hubs": service.list_hubs()}


@app.get("/api/rankings")
def rankings(region: str | None = None, hazard: str | None = None,
             limit: int | None = None) -> dict:
    return service.rank_hubs(region, hazard, limit)


@app.get("/api/hubs/{hub_id}/score")
def hub_score(hub_id: str) -> dict:
    try:
        return service.explain_hub(hub_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown hub '{hub_id}'")


@app.post("/api/alerts/check")
def alerts_check() -> dict:
    """Re-score all hubs and return any that crossed the risk-change threshold
    (also dispatches to the webhook if ALERT_WEBHOOK_URL is set)."""
    return alerts.check_alerts()


@app.post("/api/chat")
def chat(req: ChatRequest) -> dict:
    session_id = req.session_id or uuid.uuid4().hex
    try:
        result = orchestrator.chat(session_id, req.message)
    except MissingAPIKey as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    return {"session_id": session_id, **result}


# Static web UI at root (mounted last so /api/* wins).
app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
