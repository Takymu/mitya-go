import pytest
from planner.kernel.records import Engineer, Order, Point

from tests.plugins.time_windows.kernel import RULES, TOYS, compute, make_runtime

SHIFT = {"shift_start": 600, "shift_end": 1080}
ENGINEERS = (
    Engineer(id="e1", name="Иванов", mode="car", fields={"skills": ["connection"], **SHIFT}),
    Engineer(id="e2", name="Петров", mode="foot", fields={"skills": ["local"], **SHIFT}),
)
ORDERS = (
    Order(
        id="o1",
        point=Point(55.76, 37.60),
        fields={
            "skill": "connection",
            "work_type": "Подключение",
            "window_start": 600,
            "window_end": 720,
            "duration_min": 60,
        },
    ),
    Order(id="o2", point=Point(55.755, 37.60), fields={"skill": "local", "window_start": 600, "window_end": 900}),
    Order(id="o3", point=Point(55.752, 37.60), fields={"skill": "local", "window_start": 840, "window_end": 960}),
)


def starts(evaluation):
    return {route_id: tuple(visit.start for visit in route.visits) for route_id, route in evaluation.routes.items()}


def test_a_small_day_goes_through_the_kernel_with_skills_windows_and_lunch(tmp_path, monkeypatch):
    runtime = make_runtime(tmp_path, monkeypatch, ENGINEERS, ORDERS)

    outcome = compute(runtime)

    assert all(runtime.registry(outcome.plan.params.plugins).statuses[plugin].enabled for plugin in RULES)
    assert outcome.plan.notes == () and outcome.evaluation.violations == () and outcome.evaluation.unassigned == ()
    assert outcome.plan.routes == {"e1": ("o1",), "e2": ("o2", "o3")}
    assert starts(outcome.evaluation) == {"e1": (603,), "e2": (607, 840)}
    assert {route_id: route.break_span for route_id, route in outcome.evaluation.routes.items()} == {
        "e1": (780, 825),
        "e2": (780, 825),
    }


@pytest.mark.slow
def test_the_ortools_engine_plans_the_small_day_within_skills_windows_equipment_and_lunch(tmp_path, monkeypatch):
    toys = tuple(plugin for plugin in TOYS if plugin.MANIFEST.id != "toy-engine")
    kernel = {"time_limit_s": 3, "no_improve_s": 1}
    runtime = make_runtime(tmp_path, monkeypatch, ENGINEERS, ORDERS, toys, ("engine-ortools",), kernel)

    outcome = compute(runtime)

    assert outcome.plan.engine == "engine-ortools@1.0.0" and outcome.plan.notes == ()
    assert outcome.evaluation.violations == () and outcome.evaluation.unassigned == ()
    assert outcome.plan.routes["e1"] == ("o1",)
    assert all(route.break_span for route in outcome.evaluation.routes.values() if route.visits)
