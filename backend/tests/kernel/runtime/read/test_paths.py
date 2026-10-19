import sys

from planner.kernel.changes import Put
from planner.kernel.records import Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import day
from planner.kernel.runtime.read import answer
from planner.kernel.settings import Layer
from planner.kernel.views import PathsView, PlanRef
from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DEPOT,
    DISPATCHER,
    ORDERS,
    PLUGINS,
    StraightLine,
    module,
    runtime,
    selected,
    stored,
)


def place(point):
    return (point.lat, point.lon)


class Roads(StraightLine):
    def path(self, points, view):
        first = points[0]
        return [(place(first), (first.lat, first.lon + 0.01), place(points[1])), *(None for _ in points[2:])]


ROADS = module("toy-roads", lambda api: api.add("travel-time", Roads(), key="car"), provides=("travel-time:car",))
ROADS_PLUGINS = tuple("toy-roads" if plugin == "toy-travel" else plugin for plugin in PLUGINS)


def drawn(runtime, plugins, routes, **fields):
    params = day.params_for(runtime, (Layer(name="plan", plugins=plugins),))
    basis = runtime.store.journal(DAY.id)[-1].seq
    plan = Plan(id="manual", day_id=DAY.id, version=1, routes=routes, params=params, basis=basis, **fields)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.draw", [Put(plan)], CLOCK)
    return answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id, "plan_id": plan.id})


def test_day_without_plan_has_no_lines(runtime):
    found = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})

    assert found == PathsView(plan=None, legs={})


def test_without_road_lines_each_leg_is_a_straight_segment_to_its_visit(runtime, selected):
    plan = stored(runtime, selected.id)
    o1, o2, o3, o4 = (place(order.point) for order in ORDERS)

    found = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})

    assert found.plan == PlanRef(id=plan.id, version=plan.version)
    assert found.legs == {
        "e1": ((place(DEPOT), o1), (o1, o3)),
        "e2": ((place(DEPOT), o2), (o2, o4)),
    }


def test_road_lines_come_from_the_travel_provider_and_silent_legs_stay_straight(runtime, monkeypatch):
    monkeypatch.setitem(sys.modules, ROADS.__name__, ROADS)
    request = day.PlanRequest(
        day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, (Layer(name="plan", plugins=ROADS_PLUGINS),))
    )
    plan = day.commit(runtime, request, day.compute(runtime, request))
    o1, o2, o3, o4 = (place(order.point) for order in ORDERS)
    bend = (DEPOT.lat, DEPOT.lon + 0.01)

    found = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id, "plan_id": plan.id})

    assert found.legs == {
        "e1": ((place(DEPOT), bend, o1), (o1, o3)),
        "e2": ((place(DEPOT), bend, o2), (o2, o4)),
    }


def test_an_engineer_without_visits_has_no_lines(runtime, monkeypatch):
    monkeypatch.setitem(sys.modules, ROADS.__name__, ROADS)

    found = drawn(runtime, ROADS_PLUGINS, {"e1": ("o2",), "e2": ()})

    assert found.legs == {"e1": ((place(DEPOT), (DEPOT.lat, DEPOT.lon + 0.01), place(ORDERS[1].point)),)}


def test_a_known_position_wins_over_the_start_point(runtime):
    mark = Point(55.70, 37.50)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", [Put(PositionFact("e1", 30000, mark))], CLOCK)

    found = drawn(runtime, PLUGINS, {"e1": ("o1",)}, planned_from=540)

    assert found.legs == {"e1": ((place(mark), place(ORDERS[0].point)),)}


def test_done_visits_are_drawn_from_the_day_start_and_the_rest_from_the_last_of_them(runtime):
    steps = [("o1", "started", 32400), ("o1", "finished", 34200), ("o2", "started", 34800), ("o2", "finished", 36000)]
    facts = [Put(StatusFact("e1", order_id, status, at_s)) for order_id, status, at_s in steps]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)
    o1, o2, o3 = (place(order.point) for order in ORDERS[:3])

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o2", "o3")}, planned_from=610)

    assert found.legs == {"e1": ((place(DEPOT), o1), (o1, o2), (o2, o3))}
