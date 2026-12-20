import json
import sys
import threading
import time
from dataclasses import asdict, dataclass, replace
from functools import cache

from planner.kernel.changes import Block, Committed, Put
from planner.kernel.editor import Operation
from planner.kernel.messages import message
from planner.kernel.records import Event, Plan, PositionFact
from planner.kernel.runtime import commands, day, loader
from planner.kernel.runtime.commands import operations, tick
from planner.kernel.runtime.day import KERNEL_ACTOR, PlanRequest, commit, compute, select
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.vocabulary import Solution, Supports

from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_auto_replan import drafts, settle, wait_for_drafts
from tests.kernel.runtime.test_compute_operation import serve
from tests.kernel.runtime.test_end_to_end import (
    CLOCK,
    DAY,
    DEPOT,
    DISPATCHER,
    ENGINEERS,
    ORDERS,
    PLUGINS,
    TOYS,
    module,
)
from tests.kernel.runtime.test_search_limit import SLOW_PLUGINS, searching  # noqa: F401
from tests.plugins.coverage_tiers.kernel import TOY_ENGINE, TOY_PROVIDERS, engineer, make_runtime, order
from tests.plugins.coverage_tiers.kernel import params as fleet_params

runtime = end_to_end.runtime
selected = end_to_end.selected
DELAY = Event(id="ev1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
SEEDS = ({"settings": {"kernel": {"seed": 1}}}, {"settings": {"kernel": {"seed": 2}}})


@dataclass(frozen=True)
class BySeed:
    def solve(self, instance, progress, view):
        """Seed 1 ставит три рядовые заявки без аварии o1, seed 2 только аварию."""
        orders = ("o2", "o3", "o4") if instance.search.seed == 1 else ("o1",)
        return Solution(instance_id=instance.id, routes={"e1": orders})


@dataclass(frozen=True)
class Same:
    def solve(self, instance, progress, view):
        """Одна и та же цена при любом seed."""
        return Solution(instance_id=instance.id, routes={"e1": ("o1",)})


def urgent(view, nodes):
    return [DropPrice(order_id, "emergency" if order_id == "o1" else "main", 1000) for order_id in nodes.order_node]


ENGINE = {"requires": ("instance", "travel-time"), "provides": ("engine",)}
FEATURES = Supports(features=frozenset({"order-window", "route-window", "drop-price"}))
STUBS = (
    module("toy-urgent", lambda api: api.add("objective", urgent), uses=("drop-price",)),
    module("toy-by-seed", lambda api: api.add("engine", BySeed()), supports=FEATURES, **ENGINE),
    module("toy-same", lambda api: api.add("engine", Same()), supports=FEATURES, **ENGINE),
)


def stubbed(tmp_path, monkeypatch, engine):
    for plugin in (*TOYS, *STUBS):
        monkeypatch.setitem(sys.modules, plugin.__name__, plugin)
    plugins = ("toy-start", "toy-travel", "toy-duration", "toy-urgent", engine)
    deployer = Layer(name="deployer", plugins=plugins, settings={"kernel": {"tiers": ["emergency", "main"]}})
    registry = cache(lambda plugins: loader.load(plugins, deployer, tmp_path / "data", tmp_path / "cache"))
    store = open_store(tmp_path / "store", registry(plugins).record_types())
    store.apply(DAY.id, DISPATCHER, "kernel.import", [Put(DAY), *map(Put, ENGINEERS), *map(Put, ORDERS)], CLOCK)
    return Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)


def started(client, args, request_id="c1", **fields):
    body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": request_id, "args": args} | fields
    return client.post("/api/operations/kernel.compute", json=body).json()


def states(client, operation, while_running=None, seconds=5):
    seen = [operation]
    if while_running:
        while_running(operation["id"])
    deadline = time.monotonic() + seconds
    while seen[-1]["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        seen.append(client.get(f"/api/operations/{operation['id']}").json())
    return seen


def finished(client, args, **fields):
    return states(client, started(client, args, **fields))[-1]


def plans_of(runtime, state):
    committed = Committed.model_validate_json(state["result"])
    records = runtime.store.records(DAY.id)
    return committed, [records.get(Plan, plan_id) for plan_id in committed.result["plans"]]


def tree_rows(client):
    tree = client.post("/api/queries/kernel.tree", json={}).json()
    return {row["plan"]["id"]: row["recommended"] for row in tree["folders"][0]["days"][0]["plans"]}


def test_event_variants_share_a_group_the_base_and_the_event_minute(runtime, selected):
    client = serve(runtime)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.fire", [Put(DELAY)], CLOCK)
    base = {"plan_id": selected.id, "expected_version": selected.version, "at": DELAY.at}

    state = finished(client, {"events": ["ev1"], "variants": list(SEEDS)}, **base)

    committed, plans = plans_of(runtime, state)
    taken = [entry for entry in runtime.store.journal(DAY.id) if entry.action == "kernel.event"]
    assert state["state"] == "done" and len(plans) == 2
    assert len({plan.group_id for plan in plans}) == 1 and {plan.parent_id for plan in plans} == {selected.id}
    assert len({plan.basis for plan in plans}) == 1 and {plan.planned_from for plan in plans} == {DELAY.at}
    assert [plan.seed for plan in plans] == [1, 2] and committed.plan_id in committed.result["plans"]
    assert len(taken) == 1 and taken[0].changes == (Put(DELAY),)


def test_the_variant_that_places_the_emergency_is_recommended(tmp_path, monkeypatch):
    stub = stubbed(tmp_path, monkeypatch, "toy-by-seed")
    client = serve(stub)

    state = finished(client, {"variants": list(SEEDS)})

    committed, (more, urgent_one) = plans_of(stub, state)
    assert (more.routes["e1"], urgent_one.routes["e1"]) == (("o2", "o3", "o4"), ("o1",))
    assert committed.plan_id == urgent_one.id and committed.version == urgent_one.version
    assert tree_rows(client) == {more.id: False, urgent_one.id: True}


def test_event_hooks_answer_in_the_layer_of_each_variant_that_has_the_plugin(runtime, selected):
    client = serve(runtime)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.fire", [Put(DELAY)], CLOCK)
    base = {"plan_id": selected.id, "expected_version": selected.version, "at": DELAY.at}
    without = [plugin for plugin in PLUGINS if plugin != "toy-emergency"]
    variants = [{"plugins": without, **SEEDS[0]}, {"plugins": list(PLUGINS), **SEEDS[1]}]

    state = finished(client, {"events": ["ev1"], "variants": variants}, **base)

    _, plans = plans_of(runtime, state)
    hooked = Put(PositionFact("e1", 36000, DEPOT))
    assert state["state"] == "done"
    assert [hooked in runtime.store.layer(plan.id) for plan in plans] == [False, True]


def test_an_event_refused_by_the_set_of_a_later_variant_is_not_taken(runtime, selected, monkeypatch):
    gate = module("toy-gate", lambda api: api.on("before:event", lambda moment, view: Block(message("toy-gate", "no"))))
    monkeypatch.setitem(sys.modules, gate.__name__, gate)
    client = serve(runtime)
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.fire", [Put(DELAY)], CLOCK)
    journal = runtime.store.journal(DAY.id)
    base = {"plan_id": selected.id, "expected_version": selected.version, "at": DELAY.at}
    variants = [SEEDS[0], {"plugins": [*PLUGINS, "toy-gate"], **SEEDS[1]}]

    state = finished(client, {"events": ["ev1"], "variants": variants}, **base)

    assert (state["state"], state["message"]["key"]) == ("failed", "toy-gate.no")
    assert runtime.store.journal(DAY.id) == journal


def test_a_variant_without_the_pricing_plugin_is_priced_on_the_scale_of_the_first(tmp_path, monkeypatch):
    stub = stubbed(tmp_path, monkeypatch, "toy-by-seed")
    client = serve(stub)
    priced = ["toy-start", "toy-travel", "toy-duration", "toy-urgent", "toy-by-seed"]
    unpriced = [plugin for plugin in priced if plugin != "toy-urgent"]
    variants = [{"plugins": priced, "settings": {"kernel": {"seed": 2}}}, {"plugins": unpriced, **SEEDS[0]}]

    state = finished(client, {"variants": variants})

    committed, (urgent_one, more) = plans_of(stub, state)
    assert (urgent_one.routes["e1"], more.routes["e1"]) == (("o1",), ("o2", "o3", "o4"))
    assert committed.plan_id == urgent_one.id
    assert tree_rows(client) == {urgent_one.id: True, more.id: False}


def test_equal_cost_recommends_the_first_written_variant(tmp_path, monkeypatch):
    stub = stubbed(tmp_path, monkeypatch, "toy-same")
    client = serve(stub)

    state = finished(client, {"variants": list(SEEDS)})

    committed, (first, second) = plans_of(stub, state)
    assert committed.plan_id == first.id
    assert tree_rows(client) == {first.id: True, second.id: False}


def test_a_single_plan_is_never_marked_recommended(runtime):
    client = serve(runtime)

    state = finished(client, {})

    committed, plans = plans_of(runtime, state)
    assert [plan.id for plan in plans] == [committed.plan_id]
    assert tree_rows(client) == {committed.plan_id: False}


def test_a_cancel_during_the_second_variant_ends_cancelled_without_records(runtime, monkeypatch):
    calls = []
    second = threading.Event()

    def wait_on_second(attempt, view):
        calls.append(1)
        if len(calls) == 2:
            second.set()
            while not view.cancel.is_set():
                time.sleep(0.001)
        return attempt()

    waiting = module("toy-wait", lambda api: api.add("strategy", wait_on_second))
    monkeypatch.setitem(sys.modules, waiting.__name__, waiting)
    client = serve(runtime)
    journal = runtime.store.journal(DAY.id)

    def cancel(operation_id):
        second.wait(5)
        client.post(f"/api/operations/{operation_id}/cancel")

    args = {"plugins": [*PLUGINS, "toy-wait"], "variants": list(SEEDS)}
    state = states(client, started(client, args), while_running=cancel)[-1]

    assert state["state"] == "cancelled" and len(calls) == 2
    assert runtime.store.journal(DAY.id) == journal


def test_a_fact_written_during_the_first_variant_keeps_one_basis_for_the_group(runtime, monkeypatch):
    def tick_once(attempt, view):
        if not runtime.store.records(DAY.id).all(PositionFact):
            runtime.store.apply(DAY.id, KERNEL_ACTOR, "kernel.facts", [Put(PositionFact("e1", 30000, DEPOT))], CLOCK)
        return attempt()

    clock = module("toy-clock", lambda api: api.add("strategy", tick_once))
    monkeypatch.setitem(sys.modules, clock.__name__, clock)

    state = finished(serve(runtime), {"plugins": [*PLUGINS, "toy-clock"], "variants": list(SEEDS)})

    _, plans = plans_of(runtime, state)
    assert state["state"] == "done" and [plan.basis for plan in plans] == [1, 1]


def test_a_refused_later_variant_leaves_no_plan_of_the_group(runtime, monkeypatch):
    def refuse_seed_two(moment, view):
        return Block(message("toy-gate", "no")) if moment.plan.seed == 2 else None

    gate = module("toy-gate", lambda api: api.on("before:commit", refuse_seed_two))
    monkeypatch.setitem(sys.modules, gate.__name__, gate)
    journal = runtime.store.journal(DAY.id)

    state = finished(serve(runtime), {"plugins": [*PLUGINS, "toy-gate"], "variants": list(SEEDS)})

    assert (state["state"], state["message"]["key"]) == ("failed", "toy-gate.no")
    assert runtime.store.journal(DAY.id) == journal and not list(runtime.store.records(DAY.id).all(Plan))


def test_a_refused_later_variant_takes_back_the_event_body_of_the_group(runtime, selected, monkeypatch):
    def refuse_seed_two(moment, view):
        return Block(message("toy-gate", "no")) if moment.plan.seed == 2 else None

    gate = module("toy-gate", lambda api: api.on("before:commit", refuse_seed_two))
    monkeypatch.setitem(sys.modules, gate.__name__, gate)
    base = {"plan_id": selected.id, "expected_version": selected.version, "at": DELAY.at}
    args = {"plugins": [*PLUGINS, "toy-gate"], "events": [asdict(DELAY)], "variants": list(SEEDS)}

    state = finished(serve(runtime), args, **base)

    assert (state["state"], state["message"]["key"]) == ("failed", "toy-gate.no")
    assert runtime.store.records(DAY.id).get(Event, DELAY.id) is None


def test_progress_of_two_variants_never_goes_back_and_ends_at_one(runtime, searching):  # noqa: F811
    client = serve(runtime)
    args = {"plugins": SLOW_PLUGINS, "settings": {"kernel": {"time_limit_s": 1}}, "variants": list(SEEDS)}

    seen = states(client, started(client, args), seconds=10)

    progress = [state["progress"] or 0 for state in seen]
    assert seen[-1]["state"] == "done" and len(json.loads(seen[-1]["result"])["result"]["plans"]) == 2
    assert any(0.5 < value < 1 for value in progress)
    assert progress == sorted(progress) and progress[-1] == 1


def test_compute_progress_uses_actual_budgets_and_engine_fractions(runtime, monkeypatch):
    runner = operations(runtime)
    runner.states["progress"] = Operation(id="progress", kind="kernel.compute", actor=DISPATCHER)
    progress = commands._ComputeProgress(runner, "progress", (2, 8))
    progress.index, progress.started, progress.name = 1, 100, "search"
    monkeypatch.setattr(commands.time, "monotonic", lambda: 101)

    progress._publish()

    state = runner.get("progress")
    assert state.progress == 0.1
    assert state.message.params == {"name": "search", "index": 1, "total": 2, "remaining_s": 9}
    progress.report(0.75)
    assert runner.get("progress").progress == 0.15
    progress.report(0.25)
    assert runner.get("progress").progress == 0.15
    monkeypatch.setattr(commands.time, "monotonic", lambda: 120)
    progress._publish()
    assert runner.get("progress").progress == 0.2


def test_completed_variants_are_visible_before_the_atomic_commit(runtime, monkeypatch):
    first, second, release_first, release_second = (threading.Event() for _ in range(4))
    calls = []

    def wait_without_reporting(attempt, view):
        calls.append(1)
        arrived, release = (first, release_first) if len(calls) == 1 else (second, release_second)
        arrived.set()
        release.wait(5)
        return attempt()

    waiting = module("toy-wait", lambda api: api.add("strategy", wait_without_reporting))
    monkeypatch.setitem(sys.modules, waiting.__name__, waiting)
    client = serve(runtime)
    journal = runtime.store.journal(DAY.id)
    operation = started(client, {"plugins": [*PLUGINS, "toy-wait"], "variants": list(SEEDS)})
    try:
        assert first.wait(5)
        time.sleep(0.15)
        searching_state = client.get(f"/api/operations/{operation['id']}").json()
        assert 0 < searching_state["progress"] < 1
        release_first.set()
        assert second.wait(5)
        state = client.get(f"/api/operations/{operation['id']}").json()
        preview = json.loads(state["result"])
        assert state["state"] == "running" and 0 < state["progress"] < 1
        assert (preview["variant_index"], preview["variant_total"]) == (2, 2)
        assert len(preview["previews"]) == 1
        built = preview["previews"][0]
        assert built["variant_index"] == 1 and built["plan"]["id"]
        assert built["routes"] and built["metrics"] and built["orders"] and built["engineers"]
        assert {"fields", "window", "service_min"} <= built["orders"][0].keys()
        assert {"mode", "vehicle_id", "fields", "ready_at", "window"} <= built["engineers"][0].keys()
        assert runtime.store.journal(DAY.id) == journal
        assert not list(runtime.store.records(DAY.id).all(Plan))
    finally:
        release_first.set()
        release_second.set()
    done = states(client, operation)[-1]
    _, plans = plans_of(runtime, done)
    assert plans[0].id == built["plan"]["id"] and done["progress"] == 1


def test_variants_longer_together_than_one_compute_are_refused_before_the_search(runtime):
    journal = runtime.store.journal(DAY.id)
    variants = [{"settings": {"kernel": {"time_limit_s": 400, "seed": seed}}} for seed in (1, 2)]

    state = finished(serve(runtime), {"variants": variants})

    assert (state["state"], state["message"]) == (
        "failed",
        {"key": "kernel.compute.budget", "params": {"max_s": 600}},
    )
    assert runtime.store.journal(DAY.id) == journal


def test_variants_off_the_layer_schema_are_422(runtime):
    response = serve(runtime).post(
        "/api/operations/kernel.compute",
        json={"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1", "args": {"variants": [{"x": 1}]}},
    )

    assert response.status_code == 422


def fleet_runtime(tmp_path, monkeypatch, extra=(), count=3, placed=3):
    plugins = (*TOY_PROVIDERS, "fleet-size", TOY_ENGINE, *(plugin.MANIFEST.id for plugin in extra))
    orders = (order("o1", 1_000), order("o2", 2_000), order("o3", 3_000))[:placed]
    engineers = tuple(engineer(f"e{index}") for index in range(1, count + 1))
    return make_runtime(tmp_path, monkeypatch, orders, engineers, plugins, extra_toys=extra)


def used(plan):
    return sum(bool(orders) for orders in plan.routes.values())


def test_neighbours_add_x_minus_one_and_x_plus_one_to_the_group(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    client = serve(runtime)

    state = finished(client, {"settings": {"fleet-size": {"engineers": 2}}})

    committed, plans = plans_of(runtime, state)
    middle, fewer = plans[:2]
    assert [used(plan) for plan in plans] == [2, 1, 3]
    assert [plan.name for plan in plans] == ["План 08:00", "Меньше инженеров", "Больше инженеров"]
    assert len({plan.group_id for plan in plans}) == 1
    assert [plan.parent_id for plan in plans[1:]] == [middle.id, middle.id]
    assert committed.plan_id == fewer.id
    assert tree_rows(client) == {plan.id: plan.id == fewer.id for plan in plans}


def test_neighbours_recommend_x_minus_one_on_the_default_path_at_the_same_coverage(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    client = serve(runtime)

    committed, plans = plans_of(runtime, finished(client, {}))

    assert [used(plan) for plan in plans] == [3, 2]
    assert [sum(map(len, plan.routes.values())) for plan in plans] == [3, 3]
    assert [plan.name for plan in plans] == ["План 08:00", "Меньше инженеров"]
    assert committed.plan_id == plans[1].id


def test_neighbours_keep_x_recommended_on_a_tie(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch, placed=1)
    client = serve(runtime)

    committed, plans = plans_of(runtime, finished(client, {}))

    assert [plan.routes for plan in plans[1:]] == [plans[0].routes]
    assert committed.plan_id == plans[0].id
    assert tree_rows(client) == {plan.id: plan.id == plans[0].id for plan in plans}


def test_a_failed_neighbour_keeps_x_with_a_note(tmp_path, monkeypatch):
    calls = []

    def refuse_second(attempt, view):
        calls.append(1)
        return Block(message("toy-gate", "no")) if len(calls) == 2 else attempt()

    gate = module("toy-gate", lambda api: api.add("strategy", refuse_second))
    monkeypatch.setitem(sys.modules, gate.__name__, gate)
    runtime = fleet_runtime(tmp_path, monkeypatch, extra=(gate,))

    state = finished(serve(runtime), {"settings": {"fleet-size": {"engineers": 2}}})

    _, plans = plans_of(runtime, state)
    assert state["state"] == "done" and [used(plan) for plan in plans] == [2, 3]
    assert message("kernel", "neighbour.skipped", engineers=1) in plans[0].notes


def test_neighbours_count_in_the_compute_budget(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    journal = runtime.store.journal(DAY.id)
    settings = {"kernel": {"time_limit_s": 250}, "fleet-size": {"engineers": 2}}

    state = finished(serve(runtime), {"settings": settings})

    assert (state["state"], state["message"]["key"]) == ("failed", "kernel.compute.budget")
    assert runtime.store.journal(DAY.id) == journal


def test_an_automatic_replan_computes_no_neighbours(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    request = PlanRequest(day_id=DAY.id, actor=DISPATCHER, params=fleet_params(runtime, {}))
    plan = commit(runtime, request, compute(runtime, request))
    select(runtime, DISPATCHER, plan.id)
    stored = runtime.store.records(DAY.id).get(Plan, plan.id)
    stale = message("duration-variable", "stale", order="o1")
    marked = replace(stored, version=stored.version + 1, notes=(*stored.notes, stale))
    runtime.store.apply(DAY.id, DISPATCHER, "toy-edit.mark", [Put(marked)], CLOCK)
    runner = operations(runtime)

    tick(runtime, {}, runner)
    wait_for_drafts(runtime)
    settle(runner)

    assert len(drafts(runtime)) == 1
    assert len(list(runtime.store.records(DAY.id).all(Plan))) == 2


def test_neighbours_skip_x_minus_one_at_one_engineer(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    client = serve(runtime)

    committed, plans = plans_of(runtime, finished(client, {"settings": {"fleet-size": {"engineers": 1}}}))

    assert [used(plan) for plan in plans] == [1, 2]
    assert committed.plan_id == plans[0].id


def test_neighbours_skip_x_plus_one_at_every_open_engineer(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch)
    client = serve(runtime)

    committed, plans = plans_of(runtime, finished(client, {"settings": {"fleet-size": {"engineers": 3}}}))

    assert [used(plan) for plan in plans] == [3, 2]
    assert committed.plan_id == plans[1].id


def test_neighbours_leave_a_single_plan_when_no_neighbour_fits(tmp_path, monkeypatch):
    runtime = fleet_runtime(tmp_path, monkeypatch, count=1)
    client = serve(runtime)

    committed, plans = plans_of(runtime, finished(client, {"settings": {"fleet-size": {"engineers": 1}}}))

    assert [plan.id for plan in plans] == [committed.plan_id]
    assert tree_rows(client) == {committed.plan_id: False}


def test_a_cancel_between_neighbours_writes_no_plan(tmp_path, monkeypatch):
    calls = []
    second = threading.Event()

    def wait_on_second(attempt, view):
        calls.append(1)
        if len(calls) == 2:
            second.set()
            while not view.cancel.is_set():
                time.sleep(0.001)
        return attempt()

    waiting = module("toy-wait", lambda api: api.add("strategy", wait_on_second))
    monkeypatch.setitem(sys.modules, waiting.__name__, waiting)
    runtime = fleet_runtime(tmp_path, monkeypatch, extra=(waiting,))
    client = serve(runtime)
    journal = runtime.store.journal(DAY.id)

    def cancel(operation_id):
        second.wait(5)
        preview = json.loads(client.get(f"/api/operations/{operation_id}").json()["result"])
        assert len(preview["previews"]) == 1
        assert preview["variant_total"] == 3
        client.post(f"/api/operations/{operation_id}/cancel")

    args = {"settings": {"fleet-size": {"engineers": 2}}}
    state = states(client, started(client, args), while_running=cancel)[-1]

    assert state["state"] == "cancelled" and len(calls) == 2
    result = json.loads(state["result"])
    assert len(result["previews"]) == 1
    assert [row["state"] for row in result["variants"]] == ["done", "cancelled", "cancelled"]
    assert runtime.store.journal(DAY.id) == journal
    assert not list(runtime.store.records(DAY.id).all(Plan))


def test_neighbours_report_progress_up_to_one(tmp_path, monkeypatch):
    def paced(attempt, view):
        view.report(0.5)
        time.sleep(0.05)
        return attempt()

    pacing = module("toy-paced", lambda api: api.add("strategy", paced))
    monkeypatch.setitem(sys.modules, pacing.__name__, pacing)
    client = serve(fleet_runtime(tmp_path, monkeypatch, extra=(pacing,)))

    seen = states(client, started(client, {"settings": {"fleet-size": {"engineers": 2}}}), seconds=10)

    progress = [state["progress"] or 0 for state in seen]
    assert seen[-1]["state"] == "done"
    assert any(0.3 < value < 0.9 for value in progress)
    assert progress == sorted(progress) and progress[-1] == 1


def test_named_queue_can_cancel_waiting_and_running_variants_without_losing_the_rest(runtime, monkeypatch):
    entered = threading.Event()
    calls = []

    def wait_first(attempt, view):
        calls.append(view.kernel.seed)
        if len(calls) == 1:
            entered.set()
            deadline = time.monotonic() + 5
            while not view.cancel.is_set() and time.monotonic() < deadline:
                time.sleep(0.001)
        return attempt()

    waiting = module("toy-row-wait", lambda api: api.add("strategy", wait_first))
    monkeypatch.setitem(sys.modules, waiting.__name__, waiting)
    client = serve(runtime)
    names = ("Первый", "Второй", "Третий")
    variants = [{"name": name, "settings": {"kernel": {"seed": index}}} for index, name in enumerate(names, 1)]
    operation = started(client, {"plugins": [*PLUGINS, "toy-row-wait"], "variants": variants})
    try:
        assert entered.wait(5)
        running = json.loads(client.get(f"/api/operations/{operation['id']}").json()["result"])
        assert [row["name"] for row in running["variants"]] == list(names)
        assert [row["state"] for row in running["variants"]] == ["running", "queued", "queued"]
        assert all(row["remaining_s"] > 0 for row in running["variants"])
        queued = client.post(f"/api/operations/{operation['id']}/cancel?variant_index=3").json()
        assert json.loads(queued["result"])["variants"][2]["state"] == "cancelled"
        client.post(f"/api/operations/{operation['id']}/cancel?variant_index=1")
        final = states(client, operation)[-1]
        _, plans = plans_of(runtime, final)
        assert final["state"] == "done"
        assert [(plan.name, plan.seed) for plan in plans] == [("Второй", 2)]
        assert calls == [1, 2]
    finally:
        client.post(f"/api/operations/{operation['id']}/cancel")


def test_streamed_solutions_have_a_stable_preview_id_until_commit(runtime, monkeypatch):
    first, second, release_first, release_second = (threading.Event() for _ in range(4))
    monkeypatch.setattr(day, "PREVIEW_INTERVAL_S", 0)

    class Streaming:
        def solve(self, instance, progress, view):
            answer = end_to_end.Greedy().solve(instance, progress, view)
            progress(answer)
            first.set()
            release_first.wait(5)
            progress(answer)
            second.set()
            release_second.wait(5)
            return answer

    streaming = module("toy-stream", lambda api: api.add("engine", Streaming()), supports=FEATURES, **ENGINE)
    monkeypatch.setitem(sys.modules, streaming.__name__, streaming)
    client = serve(runtime)
    plugins = [plugin for plugin in PLUGINS if plugin != "toy-engine"] + ["toy-stream"]
    operation = started(client, {"plugins": plugins, "variants": [{"name": "Поток"}]})
    try:
        assert first.wait(5)
        live = json.loads(client.get(f"/api/operations/{operation['id']}").json()["result"])
        assert live["variants"][0]["state"] == "running"
        preview = live["previews"][0]
        assert preview["routes"] and preview["metrics"] and preview["plan"]["id"]
        release_first.set()
        assert second.wait(5)
        improved = json.loads(client.get(f"/api/operations/{operation['id']}").json()["result"])
        assert improved["previews"][0]["plan"]["id"] == preview["plan"]["id"]
        assert not list(runtime.store.records(DAY.id).all(Plan))
    finally:
        release_first.set()
        release_second.set()
    final = states(client, operation)[-1]
    _, (plan,) = plans_of(runtime, final)
    assert plan.id == preview["plan"]["id"] and plan.name == "Поток"


def test_live_previews_evaluate_at_most_once_a_second(runtime, monkeypatch):
    from types import SimpleNamespace

    now = [100.0]
    evaluating_live = [False]
    live_evaluations = []
    evaluate = day.RuntimeView.evaluate

    def counted(view, *args, **kwargs):
        if evaluating_live[0]:
            live_evaluations.append(now[0])
        return evaluate(view, *args, **kwargs)

    class Streaming:
        def solve(self, instance, progress, view):
            answer = end_to_end.Greedy().solve(instance, progress, view)
            for at in (100.0, 100.1, 101.1):
                now[0] = at
                evaluating_live[0] = True
                progress(answer)
                evaluating_live[0] = False
            return answer

    monkeypatch.setattr(day, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(day.RuntimeView, "evaluate", counted)
    streaming = module("toy-preview-cadence", lambda api: api.add("engine", Streaming()), supports=FEATURES, **ENGINE)
    monkeypatch.setitem(sys.modules, streaming.__name__, streaming)
    plugins = [plugin for plugin in PLUGINS if plugin != "toy-engine"] + ["toy-preview-cadence"]

    final = finished(serve(runtime), {"plugins": plugins, "variants": [{"name": "Поток"}]})

    assert final["state"] == "done"
    assert live_evaluations == [100.0, 101.1]
    _, (plan,) = plans_of(runtime, final)
    assert plan.name == "Поток"
