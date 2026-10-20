import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from planner.kernel import KERNEL
from planner.kernel.api import Export
from planner.kernel.messages import message
from planner.kernel.runtime import commands, day, http
from planner.kernel.settings import Layer
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_end_to_end import DAY, DISPATCHER, PLUGINS, module

runtime = end_to_end.runtime


def routes_file(view):
    lines = (f"{engineer};{','.join(orders)}" for engineer, orders in sorted(view.plan.routes.items()))
    title = view.text(message(KERNEL, "undo.nothing"))
    return Export(f"план {view.plan.id}.csv", "text/csv", "\n".join((title, *lines)).encode())


EXPORTER = module("toy-export", lambda api: api.add("exporters", routes_file, key="csv"))


@pytest.fixture
def plan(runtime, monkeypatch):
    monkeypatch.setitem(sys.modules, EXPORTER.__name__, EXPORTER)
    params = day.params_for(runtime, (Layer(name="plan", plugins=(*PLUGINS, "toy-export")),))
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    return day.commit(runtime, request, day.compute(runtime, request))


@pytest.fixture
def client(runtime):
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    return TestClient(app, headers={"X-Session": "s1"})


def test_an_export_of_a_plan_is_the_exporter_file_as_an_attachment(plan, client):
    response = client.get("/api/exports/toy-export.csv", params={"plan_id": plan.id, "lang": "en"})

    name = f"%D0%BF%D0%BB%D0%B0%D0%BD%20{plan.id}.csv"
    assert response.status_code == 200
    assert response.content == b"Nothing to undo\ne1;o1,o3\ne2;o2,o4"
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == f"attachment; filename*=UTF-8''{name}"


def test_an_export_of_a_day_takes_its_selected_plan(runtime, plan, client):
    day.select(runtime, DISPATCHER, plan.id)

    response = client.get("/api/exports/toy-export.csv", params={"day_id": DAY.id})

    assert response.status_code == 200 and response.content.startswith("Отменять нечего\n".encode())
    assert plan.id in response.headers["content-disposition"]


@pytest.mark.parametrize(
    ("name", "params", "key"),
    [
        ("toy-export.pdf", {}, "kernel.export.unknown"),
        ("toy-export.csv", {"plan_id": "nope"}, "kernel.plan.missing"),
    ],
)
def test_an_unknown_export_or_plan_is_404_with_the_kernel_reason(plan, client, name, params, key):
    response = client.get(f"/api/exports/{name}", params={"plan_id": plan.id} | params)

    assert response.status_code == 404 and response.json()["detail"]["key"] == key
