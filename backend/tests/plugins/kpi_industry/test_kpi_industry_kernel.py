from dataclasses import replace

from planner.kernel.changes import Put
from planner.kernel.records import StatusFact
from planner.kernel.runtime import day

from tests.plugins.kpi_industry.kernel import CLOCK, DAY, DISPATCHER, committed, make_runtime, plan_view, request


def test_the_kernel_adds_the_industry_rows_to_the_plan_evaluation(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("kpi-industry",))
    outcome = day.compute(runtime, request(runtime))
    view = plan_view(runtime, outcome.plan)

    rows = {metric.key: metric for metric in outcome.evaluation.metrics if metric.key.startswith("kpi-industry.")}

    assert runtime.registry(outcome.plan.params.plugins).statuses["kpi-industry"].enabled
    assert rows["kpi-industry.orders-per-engineer"].value == 2
    assert view.text(rows["kpi-industry.emergencies-in-norm"].label) == "Аварии в норме 120 мин"
    assert rows["kpi-industry.emergencies-in-norm"].value == 1


def test_an_emergency_on_the_way_is_measured_by_its_planned_work_start(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("kpi-industry",))
    plan = committed(runtime)
    day.select(runtime, DISPATCHER, plan.id)
    departed = StatusFact("e1", "o1", "departed", 540 * 60)
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(departed)], CLOCK)

    outcome = day.compute(runtime, replace(request(runtime, plan.id), at_s=541 * 60))

    visits = {visit.order_id: visit for route in outcome.evaluation.routes.values() for visit in route.visits}
    rows = {metric.key: metric.value for metric in outcome.evaluation.metrics}
    assert (visits["o1"].start, visits["o1"].frozen) == (543, True)
    assert rows["kpi-industry.emergencies-in-norm"] == 1


def test_an_emergency_on_site_before_its_planned_start_is_measured_by_that_start(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ("kpi-industry",))
    plan = committed(runtime)
    day.select(runtime, DISPATCHER, plan.id)
    field = [StatusFact("e1", "o1", "departed", 540 * 60), StatusFact("e1", "o1", "arrived", 542 * 60)]
    runtime.store.apply(DAY.id, DISPATCHER, "kernel.facts", [Put(fact) for fact in field], CLOCK)

    outcome = day.compute(runtime, replace(request(runtime, plan.id), at_s=542 * 60 + 30))

    visits = {visit.order_id: visit for route in outcome.evaluation.routes.values() for visit in route.visits}
    rows = {metric.key: metric.value for metric in outcome.evaluation.metrics}
    assert (visits["o1"].arrive, visits["o1"].start, visits["o1"].frozen) == (542, 543, True)
    assert rows["kpi-industry.emergencies-in-norm"] == 1
