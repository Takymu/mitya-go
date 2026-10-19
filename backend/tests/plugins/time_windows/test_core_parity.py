from dataclasses import dataclass

import pytest
from planner.core.baseline import plan as baseline
from planner.core.models import PlanParams, Transport
from planner.core.validate import Geo
from planner.core.validate import evaluate as core_evaluate
from planner.ingest.store import load
from planner.kernel.api import StartPoint
from planner.kernel.records import Engineer, Order, Point
from planner.kernel.vocabulary import TravelMatrix

from tests.kernel.runtime.test_end_to_end import module
from tests.plugins.time_windows.kernel import make_runtime, view_of

MODES = tuple(transport.value for transport in Transport)
VERDICTS = {
    "NO_SKILL": "allowed",
    "NO_TRANSPORT": "allowed",
    "NO_EQUIPMENT": "capacity",
    "WINDOW": "order-window",
    "SHIFT": "route-window",
    "LUNCH": "break",
}


@dataclass(frozen=True)
class GeoTravel:
    geo: Geo
    mode: str

    def matrix(self, points, view):
        index = {coords: node for node, coords in enumerate(self.geo.travel.points)}
        nodes = [index[point.lat, point.lon] for point in points]
        minutes = self.geo.travel.time_min(Transport(self.mode))
        metres = self.geo.travel.distance_m()
        return TravelMatrix(
            time_min=tuple(tuple(int(minutes[i, j]) for j in nodes) for i in nodes),
            distance_m=tuple(tuple(int(metres[i, j]) for j in nodes) for i in nodes),
        )

    def path(self, points, view):
        return None


def geo_toys(geo):
    def travel(api):
        for mode in MODES:
            api.add("travel-time", GeoTravel(geo, mode), key=mode)

    def start(engineer, view):
        return StartPoint(Point(engineer.fields["start"]["lat"], engineer.fields["start"]["lon"]))

    return (
        module("geo-start", lambda api: api.add("start-point", start), provides=("start-point",)),
        module("geo-travel", travel, provides=tuple(f"travel-time:{mode}" for mode in MODES)),
        module(
            "geo-duration",
            lambda api: api.add("duration", lambda order, view: order.fields["duration_min"]),
            provides=("duration",),
        ),
    )


def engineer_record(engineer):
    fields = {
        "skills": [skill.value for skill in engineer.skills],
        "shift_start": engineer.shift_start_min,
        "shift_end": engineer.shift_end_min,
        "start": {"lat": engineer.start.lat, "lon": engineer.start.lon},
    }
    return Engineer(id=engineer.id, name=engineer.name, mode=engineer.transport.value, fields=fields)


def order_record(order):
    fields = {
        "skill": order.skill.value,
        "work_type": order.work_type,
        "hd_type": order.description,
        "window_start": order.window_start_min,
        "window_end": order.window_end_min,
        "duration_min": order.duration_min,
        "priority": order.priority.value,
    }
    if order.required_transport is not None:
        fields["required_mode"] = order.required_transport.value
    if isinstance(order.attributes.get("equipment"), dict):
        fields["equipment"] = order.attributes["equipment"]
    return Order(id=order.id, point=Point(order.lat, order.lon), fields=fields)


@pytest.fixture(scope="module")
def demo():
    scenario = load("demo")
    return scenario, Geo(scenario)


@pytest.fixture
def runtime(demo, tmp_path, monkeypatch):
    monkeypatch.delenv("OSRM_URL", raising=False)
    scenario, geo = demo
    engineers = tuple(map(engineer_record, scenario.engineers))
    return make_runtime(tmp_path, monkeypatch, engineers, tuple(map(order_record, scenario.orders)), geo_toys(geo))


def round_robin(scenario):
    engineers = [engineer.id for engineer in scenario.engineers[:3]]
    orders = sorted(scenario.orders, key=lambda order: order.window_start_min)
    return {
        engineer_id: [order.id for order in orders[index :: len(engineers)]]
        for index, engineer_id in enumerate(engineers)
    }


def hhmm(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def core_result(geo, assignment):
    routes, violations = core_evaluate(geo, assignment, lunch=True)
    verdicts = {(VERDICTS[found.code], found.order_id, found.engineer_id) for found in violations}
    starts = {stop.order_id: stop.start for route in routes for stop in route.stops}
    lunches = {
        route.engineer_id: (route.lunch_break.start, route.lunch_break.finish) for route in routes if route.lunch_break
    }
    return verdicts, starts, lunches


def kernel_result(evaluation):
    verdicts = {
        (found.message.key.removeprefix("kernel.violation."), found.order_id, found.engineer_id)
        for found in evaluation.violations
        if found.message.key.removeprefix("kernel.violation.") in set(VERDICTS.values())
    }
    routes = evaluation.routes.values()
    starts = {visit.order_id: hhmm(visit.start) for route in routes for visit in route.visits}
    lunches = {route.engineer_id: tuple(map(hhmm, route.break_span)) for route in routes if route.break_span}
    return verdicts, starts, lunches


def test_a_feasible_demo_plan_gets_the_same_times_and_lunches_from_both_validators(demo, runtime):
    scenario, geo = demo
    plan = baseline(scenario, geo, params=PlanParams(lunch=True))
    assignment = {route.engineer_id: route.order_ids for route in plan.routes}

    kernel = kernel_result(view_of(runtime).evaluate(assignment))

    assert kernel == core_result(geo, assignment)
    assert kernel[0] == set() and kernel[2]


def test_a_broken_demo_plan_gets_the_same_verdicts_except_a_lunch_on_a_route_that_is_late_anyway(demo, runtime):
    scenario, geo = demo
    assignment = round_robin(scenario)

    kernel, _, _ = kernel_result(view_of(runtime).evaluate(assignment))
    core, _, _ = core_result(geo, assignment)

    late = {engineer_id for kind, _, engineer_id in core if kind in ("order-window", "route-window")}
    assert {kind for kind, _, _ in kernel} == set(VERDICTS.values())
    assert kernel <= core
    assert all(kind == "break" and engineer_id in late for kind, _, engineer_id in core - kernel)
