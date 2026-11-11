"""The FastAPI application. Start it from the backend/ folder with:

    .venv/bin/uvicorn app.main:app --reload

then open http://127.0.0.1:8000/docs to see and try every endpoint.
"""
from fastapi import Depends, FastAPI
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .routes_jobs import router as jobs_router

app = FastAPI(
    title="JobAgents API",
    version="0.1.0",
    description="Backend for the JobAgents website. Stage 1: the shared job database (read-only, no accounts yet).",
)
app.include_router(jobs_router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")  # the website itself comes in Stage 3; for now, the API's docs page


@app.get("/api/health", tags=["system"], summary="Is the server up, and can it reach the database?")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
