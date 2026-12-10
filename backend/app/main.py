from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.models  # noqa: F401 - ensures all SQLAlchemy models are registered
from app.api.routes import (
    agent,
    applications,
    auth,
    automation,
    dashboard,
    jobs,
    notifications,
    profile,
    resumes,
    sandbox,
    security,
)
from app.core.config import settings
from app.db.migrations import run_additive_migrations
from app.db.session import Base, engine
from app.services.automation_worker import automation_worker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    run_additive_migrations(engine)
    automation_worker.start()
    try:
        yield
    finally:
        await automation_worker.stop()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for router in (
    auth.router,
    profile.router,
    jobs.router,
    resumes.router,
    applications.router,
    automation.router,
    dashboard.router,
    notifications.router,
    security.router,
    sandbox.router,
    agent.router,
):
    app.include_router(router, prefix=settings.API_V1_PREFIX)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.APP_NAME}

