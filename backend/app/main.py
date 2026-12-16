import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import models  # noqa: F401 - register tables
from app.api.routes import addon, auth, explore, insights, integrations, library, signin
from app.config import get_settings
from app.db import Base, engine
from app.worker import run_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


async def init_db() -> None:
    """Dev convenience: create tables directly. In production run `alembic upgrade head` instead."""
    if get_settings().environment != "production":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    stop = asyncio.Event()
    task = None
    if get_settings().embedded_worker:
        task = asyncio.create_task(run_scheduler(stop), name="scheduler")
    yield
    stop.set()
    if task:
        await asyncio.wait([task], timeout=10)
    await engine.dispose()


app = FastAPI(title=get_settings().app_name, lifespan=lifespan)
for r in (auth, signin, library, explore, insights, integrations):
    app.include_router(r.router)
app.include_router(addon.addon)
app.include_router(addon.api)


@app.get("/api/health")
async def health():
    return {"ok": True}


# Serve the built SPA (single-container deploys). In dev, Vite serves the UI and proxies /api.
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        candidate = FRONTEND_DIST / path
        if path and path != "index.html" and candidate.is_file() and FRONTEND_DIST in candidate.resolve().parents:
            return FileResponse(candidate)
        # Always revalidate the page itself, so browsers and the Android app pick up new releases at once.
        # (The files under /assets have content hashes in their names, so they are safe to cache.)
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
