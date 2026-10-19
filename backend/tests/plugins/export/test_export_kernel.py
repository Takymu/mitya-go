import json

import pytest
from planner.kernel.changes import Put
from planner.kernel.records import StatusFact
from planner.kernel.runtime import day
from planner.kernel.runtime.view import open_view

from tests.plugins.kpi_industry.kernel import CLOCK, DAY, DISPATCHER, committed, make_runtime, plan_view


def test_the_kernel_exports_a_replanned_plan_with_times_and_the_parent_comparison(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("export",))
    first = committed(runtime)
    plan = committed(runtime, base_id=first.id)
    view = plan_view(runtime, plan)
    exporter = view.registry.named("exporters", "export.json")

    found = exporter.value(view.scoped("export"))
    body = json.loads(found.content)

    assert found.filename == f"plan-2026-10-19-{plan.id}-v{plan.version}.json"
    assert [row["исполнитель"] for row in body["исполнители"]] == ["Иванов", "Петров"]
    assert [
        (stop["заявка"], stop["адрес"], stop["окно"], stop["прибытие"], stop["окончание"], stop["пробег_км"])
        for stop in body["исполнители"][0]["заявки"]
    ] == [
        ("o1", "ул. Мира, 1", "09:00-18:00", "09:03", "09:33", 1.11),
        ("o3", "ул. Мира, 3", "09:00-18:00", "09:38", "10:08", 2.22),
    ]
    assert body["итого"]["назначено_заявок"] == 4 and body["не_назначены"] == []
    assert {"показатель": "Поставлено заявок", "наш_план": 4, "базовый": 4, "разница": 0} in body[
        "сравнение_с_базовым_вариантом"
    ]


@pytest.mark.xfail(
    strict=True,
    reason="база: этапы визита в работе после последнего факта берутся из плана не раньше этого факта (a9de2d5) "
    "без сдвига на плановый переезд и работу, поэтому выезд после планового конца даёт начало_работ, "
    "равное выезду, и 0 мин работы",
)
def test_a_late_departure_keeps_the_planned_travel_and_work_time(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("export",))
    plan = committed(runtime)
    day.select(runtime, DISPATCHER, plan.id)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(StatusFact("e1", "o1", "departed", 600 * 60))], CLOCK)
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 601 * 60), plan.params, plan)

    body = json.loads(view.registry.named("exporters", "export.json").value(view.scoped("export")).content)

    stops = {stop["заявка"]: stop for row in body["исполнители"] for stop in row["заявки"]}
    assert (stops["o1"]["прибытие"], stops["o1"]["начало_работ"], stops["o1"]["рабочее_время_мин"]) == (
        "10:03",
        "10:03",
        30,
    )
