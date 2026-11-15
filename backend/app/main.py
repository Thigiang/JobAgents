"""The FastAPI application. Start it from the backend/ folder with:

    .venv/bin/uvicorn app.main:app --reload

then open http://127.0.0.1:8000/docs to see and try every endpoint.
"""

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .auth import router as auth_router
from .config import get_settings
from .db import get_db
from .routes_jobs import router as jobs_router
from .routes_matches import router as matches_router
from .routes_profile import router as profile_router
from .routes_resumes import router as resumes_router
from .routes_scoring import router as scoring_router
from .routes_tailoring import router as tailoring_router
from .routes_apply import router as apply_router
from .routes_billing import router as billing_router

app = FastAPI(
    title="JobAgents API",
    version="0.9.0",
    description="Backend for the JobAgents website. Stage 1: the shared job database. "
                "Stage 2: accounts, and each user's saved jobs. "
                "Stage 4: each user's profile (search settings) and resumes. "
                "Stage 5: AI scoring of each user's matches, with spending limits.",
)

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@app.middleware("http")
async def block_cross_site_writes(request: Request, call_next):
    """CSRF protection. A malicious website could try to make a logged-in visitor's browser send a request
    here (say, "delete my account"); the browser would attach the login cookie. Browsers label every request
    with the page it came from (the Origin header), so requests that change something are refused unless
    they come from this site or the website's own pages (allowed_origins).
    Requests without an Origin header come from programs, not browser pages, and carry no cookie by accident."""
    origin = request.headers.get("origin")
    if request.method in UNSAFE_METHODS and origin:
        own = f"{request.url.scheme}://{request.url.netloc}"
        if origin != own and origin not in get_settings().allowed_origins:
            return JSONResponse({"detail": "Request blocked: it came from another website."}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def limit_upload_size(request: Request, call_next):
    """Refuse oversized uploads before reading them, so nobody can fill the disk with one huge request.
    (The real website will also cap request sizes at its front door, Stage 9.)"""
    limit = get_settings().max_resume_bytes + 64 * 1024  # the file plus room for the form around it
    length = request.headers.get("content-length")
    if request.method in UNSAFE_METHODS and length and length.isdigit() and int(length) > limit:
        return JSONResponse({"detail": "This file is too large. Resumes can be up to 2 MB."}, status_code=413)
    return await call_next(request)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"   # browsers must not guess file types
    response.headers["X-Frame-Options"] = "DENY"             # other sites can't show our pages inside theirs
    response.headers["Referrer-Policy"] = "same-origin"      # don't leak our URLs to other sites
    return response


# CORS: lets the React app (a different address while developing) read the API's answers, with cookies.
# Added last so it runs first, before the checks above.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(jobs_router)
app.include_router(auth_router)
app.include_router(matches_router)
app.include_router(profile_router)
app.include_router(resumes_router)
app.include_router(scoring_router)
app.include_router(tailoring_router)
app.include_router(apply_router)
app.include_router(billing_router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")  # the website itself comes in Stage 3; for now, the API's docs page


@app.get("/api/health", tags=["system"], summary="Is the server up, and can it reach the database?")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
