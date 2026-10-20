import json
import sys
import threading
import time
from dataclasses import asdict, dataclass
from functools import cache

from planner.kernel.changes import Block, Committed, Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Plan, PositionFact
from planner.kernel.runtime import loader
from planner.kernel.runtime.day import KERNEL_ACTOR
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.terms import DropPrice
from planner.kernel.vocabulary import Solution, Supports

from tests.kernel.runtime import test_end_to_end as end_to_end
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
