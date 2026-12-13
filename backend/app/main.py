import asyncio
import contextlib
import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import agents, auth, connectors, runs, workflows, workspaces
from app.config import settings
from app.db import SessionLocal
from app.engine.executor import tick
from app.errors import Refusal, refusal_handler

log = logging.getLogger("agent_manager")


async def _worker() -> None:
    """Carries runs that were left mid-flight (a restart) and tells admins about overdue approvals."""
    while True:
        try:
            with SessionLocal() as db:
                await asyncio.to_thread(tick, db)
        except Exception:      # the loop must outlive any one bad pass
            log.exception("worker pass failed")
        await asyncio.sleep(settings.worker_interval_seconds)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_worker()) if settings.worker_interval_seconds > 0 else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Agent Manager", version=settings.version, lifespan=lifespan)
app.add_exception_handler(Refusal, refusal_handler)


@app.exception_handler(RequestValidationError)
async def validation_handler(_, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    return JSONResponse(status_code=422, content={"code": "INPUT-INVALID", "message": f"{where}: {first.get('msg', 'invalid')}" if where else "The request was not understood.", "context": {}})


@app.get("/api/health")
def health():
    return {"status": "ok", "name": "Agent Manager", "version": settings.version}


for r in (auth.router, workspaces.router, connectors.router, agents.router, workflows.router, runs.router):
    app.include_router(r)
