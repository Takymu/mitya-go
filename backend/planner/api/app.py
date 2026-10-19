"""HTTP API сервиса планирования: сборка приложения из маршрутов."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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

app = FastAPI(
    title="Планирование маршрутов инженеров",
    description="ЛЦТ 2026, задача №3 «билайн бизнес»",
    version="1.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(OSError)
async def storage_error(request, exc):
    return JSONResponse(status_code=503, content={"detail": "Не удалось прочитать или сохранить данные на диске. Изменение не подтверждено; повторите действие после восстановления хранилища."})


@app.exception_handler(PlanningConflict)
async def planning_conflict(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})

for module in (scenarios, plans, manual, saved_routes, geometry_routes, export, stage2):
    app.include_router(module.router)
app.include_router(kernel.router())
static.mount_frontend(app)
