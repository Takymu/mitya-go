import sys
from collections import Counter

import pytest

from planner.kernel.changes import Put
from planner.kernel.records import Engineer, Plan, Point, PositionFact, StatusFact
from planner.kernel.runtime import day
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.view import RuntimeView
from planner.kernel.settings import Layer
from planner.kernel.views import Detour, PathsView, PlanRef, PlanView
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
from tests.kernel.test_views import FIXTURES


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


@pytest.mark.parametrize("engineer_ids", [("e1",), (), ("missing",)])
def test_path_batches_trace_only_requested_engineers(runtime, selected, monkeypatch, engineer_ids):
    complete = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})
    calls = []
    traced = RuntimeView.traced

    def counted(view, mode, points):
        calls.append(points)
        return traced(view, mode, points)

    monkeypatch.setattr(RuntimeView, "traced", counted)

    found = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id, "engineer_ids": engineer_ids})

    assert found.plan == complete.plan
    assert found.legs == {key: value for key, value in complete.legs.items() if key in engineer_ids}
    assert found.estimated == {key: value for key, value in complete.estimated.items() if key in engineer_ids}
    assert len(calls) == len(found.legs)


def test_path_batches_exclude_other_engineers_detours(runtime, monkeypatch):
    mark = Point(55.755, 37.61)
    facts = [
        Put(StatusFact("e1", "o1", "departed", 32400)),
        Put(PositionFact("e1", 32700, mark)),
        Put(StatusFact("e1", "o1", "interrupted", 32700)),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)
    complete = drawn(runtime, PLUGINS, {"e1": ("o1",), "e2": ("o2",)}, planned_from=545)
    assert "e1" in complete.detours
    calls = []
    traced = RuntimeView.traced

    def counted(view, mode, points):
        calls.append(points)
        return traced(view, mode, points)

    monkeypatch.setattr(RuntimeView, "traced", counted)

    found = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id, "plan_id": "manual", "engineer_ids": ["e2"]})

    assert found.legs == {"e2": complete.legs["e2"]}
    assert found.detours == {}
    assert len(calls) == 1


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


def test_detour_after_emergency_gives_past_line_and_turn_point(runtime):
    mark = Point(55.755, 37.61)
    facts = [
        Put(StatusFact("e1", "o1", "departed", 32400)),
        Put(PositionFact("e1", 32700, mark, source="emergency-dispatch")),
        Put(StatusFact("e1", "o1", "interrupted", 32700)),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o3")}, planned_from=545)

    assert found.detours == {"e1": (Detour(at_s=32700, point=mark, line=(place(DEPOT), place(mark))),)}
    assert found.legs["e1"][0][0] == place(mark)


def test_detour_starts_at_the_last_finished_visit_and_later_interruptions_are_not_drawn(runtime):
    mark, later = Point(55.765, 37.61), Point(55.77, 37.62)
    facts = [
        Put(StatusFact("e1", "o1", "finished", 32000)),
        Put(StatusFact("e1", "o2", "departed", 32400)),
        Put(PositionFact("e1", 32700, mark)),
        Put(StatusFact("e1", "o2", "interrupted", 32700)),
        Put(PositionFact("e1", 36000, later)),
        Put(StatusFact("e1", "o3", "interrupted", 36000)),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)
    o1, o2, o3 = (place(order.point) for order in ORDERS[:3])

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o2", "o3")}, planned_from=545)

    assert found.detours == {"e1": (Detour(at_s=32700, point=mark, line=(o1, place(mark))),)}
    assert found.legs["e1"] == ((place(DEPOT), o1), (place(mark), o2), (o2, o3))


def test_leg_without_provider_geometry_is_estimated(runtime, selected, monkeypatch):
    straight = answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})
    monkeypatch.setitem(sys.modules, ROADS.__name__, ROADS)

    roads = drawn(runtime, ROADS_PLUGINS, {"e1": ("o1", "o3")})

    assert straight.estimated == {"e1": (True, True), "e2": (True, True)}
    assert roads.estimated == {"e1": (False, True)}
    assert all(len(found.estimated[e]) == len(found.legs[e]) for found in (straight, roads) for e in found.legs)


def test_a_visit_frozen_by_the_selected_plan_starts_the_rest_without_field_facts(runtime, selected):
    o1, o3 = place(ORDERS[0].point), place(ORDERS[2].point)

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o3")}, planned_from=560)

    assert found.legs["e1"] == ((place(DEPOT), o1), (o1, o3))


def test_detour_starts_at_a_visit_the_selected_plan_completed_without_field_facts(runtime, selected):
    mark = Point(55.765, 37.61)
    facts = [Put(PositionFact("e1", 35400, mark)), Put(StatusFact("e1", "o3", "interrupted", 35400))]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)
    o1, o3 = place(ORDERS[0].point), place(ORDERS[2].point)

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o3")}, planned_from=590)

    assert found.detours == {"e1": (Detour(at_s=35400, point=mark, line=(o1, place(mark))),)}
    assert found.legs["e1"] == ((place(DEPOT), o1), (place(mark), o3))


def test_an_interruption_after_arrival_is_not_a_detour(runtime):
    door = ORDERS[0].point
    facts = [
        Put(StatusFact("e1", "o1", "departed", 32400)),
        Put(StatusFact("e1", "o1", "arrived", 33000)),
        Put(PositionFact("e1", 34200, door)),
        Put(StatusFact("e1", "o1", "interrupted", 34200)),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)

    found = drawn(runtime, PLUGINS, {"e1": ("o3",)}, planned_from=600)

    assert found.detours == {}


def test_a_tracked_engineer_turns_at_his_last_fix_before_the_interruption(runtime):
    fix = Point(55.755, 37.61)
    facts = [
        Put(StatusFact("e1", "o1", "departed", 32400)),
        Put(PositionFact("e1", 32690, fix, source="field-http.tracker")),
        Put(StatusFact("e1", "o1", "interrupted", 32700, source="emergency-dispatch")),
    ]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", facts, CLOCK)

    found = drawn(runtime, PLUGINS, {"e1": ("o1", "o3")}, planned_from=545)

    assert found.detours == {"e1": (Detour(at_s=32700, point=fix, line=(place(DEPOT), place(fix))),)}
    assert found.legs["e1"][0][0] == place(fix)


def test_a_read_scans_the_day_facts_once_whatever_the_number_of_engineers(runtime, selected, monkeypatch):
    more = [Put(Engineer(id=f"e{index}", name="Сидоров", mode="car")) for index in range(3, 9)]
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.add", more, CLOCK)
    answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})
    scans = Counter()
    scan = RuntimeView.all

    def counted(view, kind):
        scans[kind] += 1
        return scan(view, kind)

    monkeypatch.setattr(RuntimeView, "all", counted)

    answer(runtime, DISPATCHER, "kernel.paths", {"day_id": DAY.id})

    assert scans[StatusFact] == scans[PositionFact] == 1


def test_the_frontend_fixture_has_the_shape_kernel_paths_returns():
    paths = PathsView.model_validate_json((FIXTURES / "paths-view.json").read_text(encoding="utf-8"))
    plan = PlanView.model_validate_json((FIXTURES / "plan-view.json").read_text(encoding="utf-8"))

    assert (paths.plan.id, paths.plan.version) == (plan.plan.id, plan.plan.version)
    assert all(
        len(line) == 2 for e, flags in paths.estimated.items() for line, flag in zip(paths.legs[e], flags) if flag
    )
    assert all(detour.at_s <= plan.plan.planned_from * 60 for found in paths.detours.values() for detour in found)
