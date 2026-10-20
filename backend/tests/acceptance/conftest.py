"""Обвязка приёмки: реестр деплойера, отдельное хранилище, HTTP-клиент ядра и короткие вызовы расчёта."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from functools import cache
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel.changes import Actor, CommandCall, Put
from planner.kernel.runtime import commands, http, loader
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.paths import DATA_DIR
from planner.plugins.execution_facts import Feedback

from tests.acceptance.toy import DAYS

EMERGENCY = "emergency-dispatch"
RATING = "rating"
RECOMMENDATIONS = "recommendations"
DURATION = "duration-variable"
HOME = "start-home"
EXPORT = "export"

BASE = (
    "manual-edit",
    "data-beeline",
    "coverage-tiers",
    "skills-equipment",
    "time-windows",
    "lunch-break",
    "start-office",
    "travel-roads",
    "travel-basic",
    "duration-normative",
    "execution-facts",
    "fleet-size",
    "engine-ortools",
)
DUR = ("duration-variable", *BASE)
RATE = (*BASE, RATING, RECOMMENDATIONS)
EMG = (*BASE, EMERGENCY)
HOME_START = ("start-home", *BASE)
STAGE2 = (*BASE, EMERGENCY, RATING, RECOMMENDATIONS, "start-home", "duration-variable", EXPORT)
SETTINGS = {"kernel": {"engine": "engine-ortools", "time_limit_s": 2, "no_improve_s": 2, "seed": 42}}
SESSION = "s1"
ACTOR = Actor(kind="session", id=SESSION)
IDS = count(1)
CLOCK = "2026-08-18T08:00:00+03:00"


class Client:
    """HTTP-клиент дня: импорт, расчёт, команды, запросы и выбор."""

    def __init__(self, http_client: TestClient):
        self.http = http_client

    def operation(self, operation_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + 120
        state = self.http.get(f"/api/operations/{operation_id}").json()
        while state["state"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            state = self.http.get(f"/api/operations/{operation_id}").json()
        assert state["state"] != "running", state
        return state

    def committed(self, operation_id: str) -> dict[str, Any]:
        state = self.operation(operation_id)
        assert state["state"] == "done", state
        return json.loads(state["result"])

    def load(self, name: str, content: bytes | None = None) -> str:
        filename = f"{name}.json" if name in DAYS else name
        body = DAYS[name] if content is None and name in DAYS else content or b""
        response = self.http.post(
            "/api/imports/data-beeline.scenario-json",
            files={"files": (filename, body)},
        )
        assert response.status_code == 200, response.text
        return self.committed(response.json()["id"])["day_id"]

    def compute(
        self,
        day_id: str,
        plugins: tuple[str, ...] = BASE,
        settings: dict[str, Any] | None = None,
        plan_id: str | None = None,
        version: int | None = None,
        at: int | None = None,
        events: tuple[Any, ...] = (),
        variants: tuple[dict[str, Any], ...] = (),
        request_id: str | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"plugins": list(plugins), "settings": settings or SETTINGS}
        if events:
            args["events"] = list(events)
        if variants:
            args["variants"] = list(variants)
        call = CommandCall(
            name="kernel.compute",
            day_id=day_id,
            plan_id=plan_id,
            expected_version=version,
            at=at,
            request_id=request_id or f"compute-{next(IDS)}",
            args=args,
        )
        response = self.http.post("/api/operations/kernel.compute", content=call.model_dump_json())
        assert response.status_code == 200, response.text
        return self.committed(response.json()["id"])

    def select(self, day_id: str, plan_id: str, version: int) -> dict[str, Any]:
        call = CommandCall(
            name="kernel.select",
            day_id=day_id,
            plan_id=plan_id,
            expected_version=version,
            request_id=f"select-{next(IDS)}",
        )
        response = self.http.post("/api/commands", content=call.model_dump_json())
        assert response.status_code == 200, response.text
        return response.json()

    def command(
        self,
        name: str,
        day_id: str | None = None,
        args: dict[str, Any] | None = None,
        plan_id: str | None = None,
        version: int | None = None,
        at: int | None = None,
        request_id: str | None = None,
    ) -> Any:
        call = CommandCall(
            name=name,
            args=args or {},
            day_id=day_id,
            plan_id=plan_id,
            expected_version=version,
            at=at,
            request_id=request_id or f"call-{next(IDS)}",
        )
        return self.http.post("/api/commands", content=call.model_dump_json())

    def edit(self, *args: Any, **kwargs: Any) -> Any:
        return self.command(*args, **kwargs)

    def query(self, name: str, args: dict[str, Any] | None = None) -> Any:
        return self.http.post(f"/api/queries/{name}", json=args or {})

    def plan(self, day_id: str, plan_id: str | None = None) -> dict[str, Any]:
        response = self.query("kernel.plan", {"day_id": day_id, "plan_id": plan_id})
        assert response.status_code == 200, response.text
        return response.json()

    def day(self, day_id: str, at_s: int | None = None) -> dict[str, Any]:
        args = {"day_id": day_id} | ({} if at_s is None else {"at_s": at_s})
        response = self.query("kernel.day", args)
        assert response.status_code == 200, response.text
        return response.json()

    def paths(self, day_id: str, plan_id: str | None = None) -> dict[str, Any]:
        response = self.query("kernel.paths", {"day_id": day_id, "plan_id": plan_id})
        assert response.status_code == 200, response.text
        return response.json()

    def card(self, day_id: str, plan_id: str | None = None, **args: Any) -> dict[str, Any]:
        response = self.query("kernel.card", {"day_id": day_id, "plan_id": plan_id, **args})
        assert response.status_code == 200, response.text
        return response.json()

    def compare(self, a: str, b: str, shift_min: int = 15) -> dict[str, Any]:
        response = self.query("kernel.compare", {"a": a, "b": b, "shift_min": shift_min})
        assert response.status_code == 200, response.text
        return response.json()

    def clock(self, day_id: str, minute: int) -> Any:
        return self.command("kernel.clock", day_id=day_id, args={"at_s": minute * 60})


class Clock:
    """Часы процесса и время симуляции дня: at выставляет день командой kernel.clock."""

    def __init__(self, state: dict[str, str], client: Client):
        self._state = state
        self._client = client

    def set(self, moment: str) -> None:
        self._state["now"] = f"{moment}:00+03:00" if len(moment) == 5 else moment

    def at(self, day_id: str, minute: int) -> None:
        response = self._client.clock(day_id, minute * 60)
        assert response.status_code == 200, response.text


@pytest.fixture
def state() -> dict[str, str]:
    return {"now": CLOCK}


@pytest.fixture
def deployer() -> loader.Layer:
    return loader.deployer_layer()


@pytest.fixture
def runtime(tmp_path: Path, state: dict[str, str], deployer: loader.Layer) -> Runtime:
    @cache
    def registry(plugins: tuple[str, ...]) -> loader.Registry:
        return loader.load(plugins, deployer, DATA_DIR, tmp_path / "cache")

    store = open_store(tmp_path / "store", registry(deployer.plugins).record_types())
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: state["now"])


@pytest.fixture
def operations(runtime: Runtime) -> commands.Operations:
    return commands.operations(runtime)


def serve(runtime: Runtime) -> Client:
    """HTTP-клиент над готовым Runtime: для перезапуска на той же папке хранилища."""
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return Client(TestClient(app, headers={"X-Session": SESSION}))


@pytest.fixture
def client(runtime: Runtime) -> Client:
    return serve(runtime)


@pytest.fixture
def clock(state: dict[str, str], client: Client) -> Clock:
    return Clock(state, client)


@pytest.fixture
def store(runtime: Runtime):
    return runtime.store


def seed_reviews(store, day_id: str, engineer_id: str, stars: list[int], workforce: str = "toy") -> None:
    """Отзывы инженера прямо в хранилище: по записи на оценку, как их пишет execution-facts.feedback."""
    changes = [
        Put(
            Feedback(
                id=f"seed:{engineer_id}:{number}",
                engineer_id=engineer_id,
                person=f"{workforce}:{engineer_id}",
                order_id=f"seed-{number}",
                stars=value,
                comment="",
                run=day_id,
                at=CLOCK,
            )
        )
        for number, value in enumerate(stars)
    ]
    store.apply(day_id, ACTOR, "kernel.seed", changes, CLOCK)


def rated(store, day_id: str, reviews: dict[str, list[int] | dict[int, int]]) -> None:
    for engineer_id, stars in reviews.items():
        values = stars if isinstance(stars, list) else [score for score, count in stars.items() for _ in range(count)]
        seed_reviews(store, day_id, engineer_id, values)


def visits(plan: dict[str, Any], engineer_id: str) -> list[dict[str, Any]]:
    return plan["routes"][engineer_id]["visits"]


def placed(plan: dict[str, Any]) -> list[str]:
    return [visit["order_id"] for route in plan["routes"].values() for visit in route["visits"]]


def unplaced(plan: dict[str, Any]) -> list[str]:
    return [row["order_id"] for row in plan["unassigned"]]


def metric(plan: dict[str, Any], key: str) -> float | None:
    return next((item["value"] for item in plan["metrics"] if item["key"] == key), None)


def reason(plan: dict[str, Any], order_id: str) -> dict[str, Any] | None:
    return next((row["reason"] for row in plan["unassigned"] if row["order_id"] == order_id), None)
