"""FastAPI application entry point."""
from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import DEFAULT_ADMIN_PASSWORD, get_settings
from app.database import SessionLocal
from app.migrate import init_db
from app.routers import auth, batches, faculty, rooms, subjects, time_slots, timetable

settings = get_settings()
logger = logging.getLogger("uvicorn.error")


def seed_admin() -> None:
    """Create the admin user on first run if they don't exist yet."""
    from app.auth import get_password_hash
    from app.models import User, UserRole

    db = SessionLocal()
    try:
        if not db.query(User).filter(User.username == settings.admin_username).first():
            password = settings.admin_password
            if password == DEFAULT_ADMIN_PASSWORD:
                if settings.is_turso:
                    # Never put a published password on an internet-facing server.
                    password = secrets.token_urlsafe(12)
                    logger.warning(
                        "ADMIN_PASSWORD is not set. Created '%s' with the one-time password %s "
                        "- sign in and change it now.", settings.admin_username, password,
                    )
                else:
                    logger.warning("The admin password is the default. Change it after signing in.")
            admin = User(
                username=settings.admin_username,
                hashed_password=get_password_hash(password),
                role=UserRole.admin,
                is_active=True,
            )
            db.add(admin)
            db.commit()
            logger.info("Admin user '%s' created.", settings.admin_username)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_admin()
    yield


app = FastAPI(
    title="NitaTime API",
    version="1.0.0",
    description="College timetable management API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(IntegrityError)
def handle_integrity_error(request: Request, exc: IntegrityError):  # noqa: ARG001
    logger.warning("Rejected by a database constraint: %s", exc.orig)
    return JSONResponse(
        status_code=409, content={"detail": "This conflicts with something already saved."}
    )


@app.exception_handler(OperationalError)
def handle_operational_error(request: Request, exc: OperationalError):  # noqa: ARG001
    logger.error("Database error: %s", exc.orig)
    return JSONResponse(
        status_code=503, content={"detail": "The database is busy. Please try again."}
    )


# ── API Routers ────────────────────────────────────────────────────────────────
api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(batches.router)
api_router.include_router(subjects.router)
api_router.include_router(faculty.router)
api_router.include_router(rooms.router)
api_router.include_router(time_slots.router)
api_router.include_router(timetable.router)

@api_router.api_route("/health", methods=["GET", "HEAD"], tags=["health"])
def health_check():
    """Render health check endpoint — no auth required."""
    return {"status": "ok", "service": "NitaTime API"}

app.include_router(api_router)

# ── Frontend Serving ───────────────────────────────────────────────────────────
FRONTEND_DIST = (Path(__file__).resolve().parents[2] / "frontend" / "dist").resolve()


@app.api_route("/api/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def unknown_api_route(path: str):  # noqa: ARG001
    raise HTTPException(status_code=404, detail="Not found")


def find_frontend_file(full_path: str, dist: Path = FRONTEND_DIST) -> Path:
    """Return the requested built file, or index.html so React Router can handle the URL.

    Never leaves the build folder, whatever "..", "//" or symlinks say.
    """
    try:
        requested = (dist / full_path).resolve()
        if requested.is_relative_to(dist) and requested.is_file():
            return requested
    except (OSError, ValueError):
        pass
    return dist / "index.html"


if FRONTEND_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        return FileResponse(find_frontend_file(full_path))
