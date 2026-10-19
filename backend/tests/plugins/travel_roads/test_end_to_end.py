import itertools

import httpx
from planner.core.models import Transport
from planner.core.travel import PROFILES, TravelModel
from planner.kernel.messages import message
from planner.kernel.runtime import day
from planner.kernel.runtime.view import open_view

from tests.kernel.runtime.test_end_to_end import DEPOT
from tests.plugins.travel_roads.kernel import (
    DAY,
    DISPATCHER,
    ORDERS,
    OSRM,
    FakeOsrm,
    grid_m,
    make_runtime,
)

POINTS = {order.id: order.point for order in ORDERS}


def test_a_day_with_car_foot_and_bike_engineers_is_planned_on_roads_and_straight_lines(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx, "get", FakeOsrm())
    runtime = make_runtime(tmp_path, monkeypatch, {"travel-roads": {"osrm_url": OSRM}})
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))

    plan = day.commit(runtime, request, day.compute(runtime, request))
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, DAY.id, 0), request.params, plan)
    evaluation = view.evaluate(plan.routes)
    car = [DEPOT, *(POINTS[order_id] for order_id in plan.routes["e1"])]
    foot = [DEPOT, POINTS[plan.routes["e2"][0]]]
    walked = TravelModel([(point.lat, point.lon) for point in foot]).distance_km(0, 1)

    assert sorted(plan.notes, key=lambda note: note.params["mode"]) == [
        message("travel-basic", "estimate", mode="bike"),
        message("travel-basic", "estimate", mode="foot"),
    ]
    assert all(plan.routes.values())
    assert evaluation.unassigned == () and evaluation.violations == ()
    assert evaluation.routes["e1"].distance_m == round(
        sum(grid_m((a.lon, a.lat), (b.lon, b.lat)) for a, b in itertools.pairwise(car))
    )
    assert evaluation.routes["e2"].visits[0].travel_min == round(PROFILES[Transport.FOOT].minutes(walked))
    assert [len(line) for line in view.path("car", car)] == [3] * (len(car) - 1)
