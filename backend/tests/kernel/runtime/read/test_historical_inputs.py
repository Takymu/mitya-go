import sys
from dataclasses import replace

from planner.kernel.changes import Put
from planner.kernel.evaluation import Explanation
from planner.kernel.messages import message
from planner.kernel.records import Order
from planner.kernel.runtime import commands, day
from planner.kernel.runtime.read import answer
from tests.kernel.runtime.test_end_to_end import CLOCK, DAY, DISPATCHER, module, move_call, runtime


def test_plan_details_cards_and_paths_keep_the_calculation_inputs(runtime, monkeypatch):
    def register(api):
        api.add("duration", lambda order, view: order.fields.get("duration", 30))
        api.add("explanations", lambda evaluation, view: (Explanation(message("toy-duration", "service", minutes=view.duration(view.get(Order, "o1"))), order_id="o1"),))

    duration = module("toy-duration", register, provides=("duration",))
    monkeypatch.setitem(sys.modules, duration.__name__, duration)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    args = {"day_id": DAY.id, "plan_id": plan.id}
    before = answer(runtime, DISPATCHER, "kernel.plan", args)
    paths = answer(runtime, DISPATCHER, "kernel.paths", args)
    card = answer(runtime, DISPATCHER, "kernel.card", {**args, "order_id": "o1"})
    order = runtime.store.records(DAY.id).get(Order, "o1")
    changed = replace(order, point=replace(order.point, lat=order.point.lat + 1), fields={"duration": 60})
    runtime.store.apply(DAY.id, DISPATCHER, "factors.update", (Put(changed),), CLOCK)

    found = answer(runtime, DISPATCHER, "kernel.plan", args)

    assert found.orders == before.orders
    assert found.routes == before.routes
    assert answer(runtime, DISPATCHER, "kernel.paths", args) == paths
    assert answer(runtime, DISPATCHER, "kernel.card", {**args, "order_id": "o1"}) == card
    assert runtime.store.records(DAY.id).get(Order, "o1") == changed


def test_historical_plan_reads_keep_later_route_edits(runtime):
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    commands.execute(runtime, move_call(plan), DISPATCHER)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": plan.id})

    assert found.plan.version == plan.version + 1
    assert tuple(visit.order_id for visit in found.routes["e2"].visits) == ("o2", "o4", "o1")


def test_selected_child_keeps_the_ancestor_inputs_flushed_into_the_day(runtime, monkeypatch):
    duration = module("toy-duration", lambda api: api.add("duration", lambda order, view: order.fields.get("duration", 30)), provides=("duration",))
    monkeypatch.setitem(sys.modules, duration.__name__, duration)
    params = day.params_for(runtime, ())
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=params)
    parent = day.commit(runtime, request, day.compute(runtime, request))
    order = runtime.store.records(DAY.id).get(Order, "o1")
    runtime.store.set_layer(parent.id, (Put(replace(order, fields={"duration": 60})),))
    request = replace(request, base_id=parent.id)
    child = day.commit(runtime, request, day.compute(runtime, request))
    day.select(runtime, DISPATCHER, child.id)
    runtime.store.apply(DAY.id, DISPATCHER, "factors.update", (Put(replace(order, fields={"duration": 90})),), CLOCK)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": child.id})

    assert next(order.service_min for order in found.orders if order.id == "o1") == 60


def test_route_edits_use_the_inputs_that_were_evaluated_for_the_new_version(runtime, monkeypatch):
    duration = module("toy-duration", lambda api: api.add("duration", lambda order, view: order.fields.get("duration", 30)), provides=("duration",))
    monkeypatch.setitem(sys.modules, duration.__name__, duration)
    request = day.PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=day.params_for(runtime, ()))
    plan = day.commit(runtime, request, day.compute(runtime, request))
    order = runtime.store.records(DAY.id).get(Order, "o1")
    runtime.store.apply(DAY.id, DISPATCHER, "factors.update", (Put(replace(order, fields={"duration": 60})),), CLOCK)
    commands.execute(runtime, move_call(plan), DISPATCHER)
    runtime.store.apply(DAY.id, DISPATCHER, "factors.update", (Put(replace(order, fields={"duration": 90})),), CLOCK)

    found = answer(runtime, DISPATCHER, "kernel.plan", {"day_id": DAY.id, "plan_id": plan.id})

    assert next(order.service_min for order in found.orders if order.id == "o1") == 60
    visit = next(visit for visit in found.routes["e2"].visits if visit.order_id == "o1")
    assert visit.finish - visit.start == 60
