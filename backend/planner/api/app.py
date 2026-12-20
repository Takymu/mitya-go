"""HTTP API сервиса планирования: сборка приложения из маршрутов."""

from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from planner.api import (
    export,
    geometry_routes,
    kernel,
    manual,
    plans,
    saved_routes,
    scenarios,
    stage2,
    static,
)
from planner.core.solver import PlanningConflict
from planner.dispatch import api as dispatch

app = FastAPI(
    title="МитяGo",
    description="Распределение заявок и планирование выездных работ",
    version="1.0",
)
DEVELOPMENT_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")

app.add_middleware(
    CORSMiddleware,
    allow_origins=DEVELOPMENT_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def trusted_browser_origin(request: Request, call_next):
    origin = request.headers.get("origin")
    same_origin = f"{request.url.scheme}://{request.url.netloc}"
    if (
        request.method not in {"GET", "HEAD", "OPTIONS"}
        and origin is not None
        and origin not in (*DEVELOPMENT_ORIGINS, same_origin)
    ):
        return JSONResponse(status_code=403, content={"detail": "Этот сайт не может изменять данные диспетчерской."})
    return await call_next(request)


@app.exception_handler(OSError)
async def storage_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Не удалось прочитать или сохранить данные на диске. Изменение не подтверждено; повторите действие после восстановления хранилища."})


@app.exception_handler(PlanningConflict)
async def planning_conflict(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})

app.include_router(dispatch.router)
if os.getenv("MITYA_QUICK") != "1":
    for module in (scenarios, plans, manual, saved_routes, geometry_routes, export, stage2):
        app.include_router(module.router)
    app.include_router(kernel.router())
else:
    @app.get("/planner", include_in_schema=False)
    def quick_mode():
        return RedirectResponse("/")

static.mount_frontend(app)
