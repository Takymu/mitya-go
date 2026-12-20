import json
import time
from functools import cache

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from planner.kernel.changes import Put
from planner.kernel.messages import Message
from planner.kernel.records import Order, Plan
from planner.kernel.runtime import commands, day, http, loader
from planner.kernel.runtime.assembly import fold_tiers, tier_weights
from planner.kernel.runtime.store import open_store
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import Layer, merge_layers
from planner.kernel.vocabulary import (
    FEATURES,
    Limits,
    PairSpec,
    Supports,
    TravelMatrix,
    cost_bound,
)
from planner.paths import DATA_DIR
from planner.plugins.coverage_tiers import MANIFEST
from planner.plugins.manual_edit.edits import Pin

from tests.plugins.coverage_tiers.kernel import (
    CLOCK,
    DAY,
    DISPATCHER,
    TOY_ENGINE,
    TOY_PROVIDERS,
    engineer,
    make_runtime,
    order,
    planned,
    view_of,
)
from tests.plugins.rating.test_rating import MINE

PLUGINS = (*TOY_PROVIDERS, "coverage-tiers", "fleet-size", TOY_ENGINE)
STEERED = (*TOY_PROVIDERS, "manual-edit", "coverage-tiers", "fleet-size", "toy-reviews", "rating", TOY_ENGINE)
DECISION_30 = ("emergency", "coverage", "engineers", "km")
MERGES = {"rating": "bounded", "pinned": "weighted"}
LARGEST_ROUTES = 256
LARGEST_ORDERS = 1000
MIX_STEP = 50
LONGEST_M = 200_000
LIMITS = MANIFEST.settings["properties"]
MORNING_S = 8 * 3600
ORTOOLS_TOTAL = 2**62
PRIORITY = {"rating": {"priority": True}}
DEMO_WEIGHTS_BEFORE = {
    "km": 1,
    "engineers": 1_816_861,
    "rating": 23_619_193,
    "coverage": 23_619_193,
    "pinned": 25_886_635_528,
    "emergency": 25_886_635_528,
}
STRONGEST = {name: LIMITS[name]["maximum"] for name in ("connection_weight", "late_per_min", "live_late_per_min")}
KINDS = (
    order("burst", 2_000, priority="urgent", priority_tier=1, window_start=600, reported_live=True),
    order("connect", 3_000, priority="normal", priority_tier=2),
    order("repair", 4_000, priority="normal", priority_tier=3),
)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    return make_runtime(tmp_path, monkeypatch, KINDS, (engineer("e1"),), PLUGINS)


@pytest.fixture
def steered(tmp_path, monkeypatch):
    """Каждая заявка закреплена manual-edit, у единственного инженера базовый класс рейтинга."""
    runtime = make_runtime(tmp_path, monkeypatch, KINDS, (engineer("e1"),), STEERED, MINE)
    runtime.store.apply(DAY.id, DISPATCHER, "manual-edit.pin", [Put(Pin(item.id)) for item in KINDS], CLOCK)
    return runtime


def largest(instance, emergencies):
    """Экземпляр предельного размера движка из цен плагинов: emergencies аварий, один ремонт, остальное подключения."""
    kinds = {spec.id: spec for spec in instance.orders}
    counts = {"burst": emergencies, "connect": LARGEST_ORDERS - emergencies - 1, "repair": 1}
    orders = tuple(
        kinds[kind].model_copy(update={"id": f"{kind}-{index:04}"})
        for kind, count in counts.items()
        for index in range(count)
    )
    routes = tuple(instance.routes[0].model_copy(update={"id": f"e{index:03}"}) for index in range(LARGEST_ROUTES))
    far = TravelMatrix(time_min=((0, 400), (400, 0)), distance_m=((0, LONGEST_M), (LONGEST_M, 0)))
    return instance.model_copy(update={"orders": orders, "routes": routes, "travel": {"car": far}, "initial": {}})


def drops(folded, kind):
    return [sum(spec.drop.values()) for spec in folded.orders if spec.id.startswith(kind)]


def test_the_six_tiers_stay_strict_at_the_largest_instance_of_any_mix_with_the_strongest_settings(runtime):
    kinds = view_of(runtime, {"coverage-tiers": STRONGEST}).instance()
    for emergencies in range(MIX_STEP, LARGEST_ORDERS, MIX_STEP):
        assert_strict(fold_tiers(largest(kinds, emergencies), "any-engine", Supports(features=FEATURES)))


def assert_strict(result):
    assert isinstance(result, tuple), result
    folded, notes = result
    assert notes == ()
    total = cost_bound(folded)
    emergency, connection, repair = drops(folded, "burst"), drops(folded, "connect"), drops(folded, "repair")
    engineer_price = [sum(spec.fixed.values()) for spec in folded.routes]
    below_emergency = total - sum(emergency)
    below_coverage = below_emergency - sum(connection) - sum(repair)
    below_engineers = below_coverage - sum(engineer_price)
    assert min(emergency) > below_emergency
    assert min(repair) > below_coverage and max(connection) == 10 * min(repair)
    assert min(engineer_price) > below_engineers > 0


def rated(instance, template):
    """Цены рейтинга пар и непостановки обычных заявок при этом числе заявок."""
    lowest = len(instance.orders) + 2
    priced = {pair.order: dict(pair.price) for pair in template.pairs}
    assert priced == {"connect": {"rating": 5}, "repair": {"rating": 5}}
    return instance.model_copy(
        update={
            "orders": tuple(
                spec if spec.id.startswith("burst") else spec.model_copy(update={"drop": {**spec.drop, "rating": lowest}})
                for spec in instance.orders
            ),
            "pairs": tuple(
                PairSpec(route=route.id, order=spec.id, price={"rating": lowest})
                for route in instance.routes
                for spec in instance.orders
                if not spec.id.startswith("burst")
            )
        }
    )


def test_six_tiers_fold_by_merging_rating_and_pins_at_the_largest_instance_up_to_550_emergencies(steered):
    view = view_of(steered, {"coverage-tiers": STRONGEST, "rating": {"priority": True}})
    kinds = view.instance()

    assert kinds.tiers == ("emergency", "pinned", "coverage", "rating", "engineers", "km")
    assert all(spec.drop.get("pinned") == 1 for spec in kinds.orders)
    for emergencies in (MIX_STEP, LARGEST_ORDERS // 4, LARGEST_ORDERS // 2, 550):
        given = rated(largest(kinds, emergencies), kinds)
        result = fold_tiers(given, "any-engine", Supports(features=FEATURES), view.kernel.tier_merges)
        assert isinstance(result, tuple), (emergencies, result)
        assert [note.key for note in result[1]] == ["kernel.tier.bounded", "kernel.tier.weighted"]
        assert_ordered(result[0], result[1][1].params["k"])


def test_from_600_emergencies_all_pinned_at_the_largest_instance_are_still_refused_after_both_merges(steered):
    view = view_of(steered, {"coverage-tiers": STRONGEST, "rating": {"priority": True}})
    given = rated(largest(view.instance(), 600), view.instance())

    result = fold_tiers(given, "any-engine", Supports(features=FEATURES), view.kernel.tier_merges)

    assert result == Message(key="kernel.tier.overflow", params={"engine": "any-engine"})


def assert_ordered(folded, k):
    """Авария больше всего, ремонт больше инженеров, рейтинга и км; рейтинг в инженере; закрепление как k ремонтов."""
    total = cost_bound(folded)
    emergency, connection, repair = drops(folded, "burst"), drops(folded, "connect"), drops(folded, "repair")
    coverage_unit = (max(connection) - min(repair)) // 9
    engineer_price = [sum(spec.fixed.values()) for spec in folded.routes]
    rating_by_order = {}
    for pair in folded.pairs:
        rating_by_order[pair.order] = max(rating_by_order.get(pair.order, 0), sum(pair.price.values()))
    rating_drop = sum(rating_by_order.values())
    pin = min(repair) - coverage_unit - max(rating_by_order.values())
    emergency_unit = min(emergency) - pin
    rating = 2 * rating_drop
    assert emergency_unit > total - len(emergency) * emergency_unit
    assert coverage_unit > total - sum(emergency) - sum(connection) - sum(repair) + rating_drop
    assert 0 < rating <= min(engineer_price)
    assert pin == k * coverage_unit


@pytest.mark.xfail(
    strict=True,
    reason="kernel.tier.overflow: одна цена pinned у каждой заявки на 256 x 1000 без приоритета качества"
    " уже даёт больше INT64_MAX (около 9 x при 5% аварий); нужна другая свёртка в ядре",
)
def test_six_tiers_fold_without_overflow_at_the_largest_instance_with_pins_alone(steered):
    kinds = view_of(steered, {}).instance()

    assert not kinds.pairs and all(spec.drop.get("pinned") == 1 for spec in kinds.orders)
    for emergencies in range(MIX_STEP, LARGEST_ORDERS, MIX_STEP):
        folded = fold_tiers(largest(kinds, emergencies), "any-engine", Supports(features=FEATURES))
        assert isinstance(folded, Instance), folded


def test_without_pins_and_rating_priority_the_six_tiers_fold_to_the_objective_of_four(runtime):
    six = largest(view_of(runtime, {"coverage-tiers": STRONGEST}).instance(), LARGEST_ORDERS // 2)
    four = six.model_copy(update={"tiers": DECISION_30})

    assert six.tiers == ("emergency", "pinned", "coverage", "rating", "engineers", "km")
    assert fold_tiers(six, "any-engine", Supports(features=FEATURES), MERGES) == fold_tiers(
        four, "any-engine", Supports(features=FEATURES)
    )


def test_a_day_with_pins_keeps_the_pin_price_in_the_deployer_tiers(steered):
    plan, evaluation = planned(steered)

    assert not [note for note in plan.notes if note.params.get("plugin") == "manual-edit"]
    assert evaluation.cost["pinned"] == 0 and evaluation.unassigned == ()


def scenario(tmp_path, name, pinned=False):
    """Встроенный день name через импорт data-beeline по runtime/deployer.json без deployer.local.json, часы 08:00."""
    shipped = tmp_path / "deployer.json"
    shipped.write_bytes(loader.DEPLOYER_FILE.read_bytes())
    deployer = loader.deployer_layer(shipped)
    loaded = cache(lambda plugins: loader.load(plugins, deployer, DATA_DIR, tmp_path / "cache"))

    def registry(plugins):
        return loaded(tuple(dict.fromkeys(plugins)))

    store = open_store(tmp_path / "store", registry(merge_layers((deployer,)).plugins).record_types())
    runtime = Runtime(store=store, registry=registry, deployer=deployer, clock=lambda: CLOCK)
    app = FastAPI()
    app.include_router(http.router(runtime, commands.operations(runtime)))
    client = TestClient(app, headers={"X-Session": DISPATCHER.id})
    imported = finished(client, client.post("/api/imports/data-beeline.scenario-json", files=[("files", (name, b""))]))
    day_id = json.loads(imported["result"])["day_id"]
    clock = {"name": "kernel.clock", "request_id": "clock", "day_id": day_id, "args": {"at_s": MORNING_S}}
    assert client.post("/api/commands", json=clock).status_code == 200
    if pinned:
        pins = [Put(Pin(item.id)) for item in store.records(day_id).all(Order)]
        store.apply(day_id, DISPATCHER, "manual-edit.pin", pins, CLOCK)
    return runtime, client, day_id


def finished(client, response):
    operation = response.json()
    deadline = time.monotonic() + 120
    while operation["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.05)
        operation = client.get(f"/api/operations/{operation['id']}").json()
    assert operation["state"] == "done", operation
    return operation


def scenario_instance(runtime, day_id, settings=None):
    params = day.params_for(runtime, (Layer(name="plan", settings=settings or {}),))
    view = open_view(runtime, DISPATCHER, day.state_at(runtime, day_id, MORNING_S), params, None)
    return view.instance(), view.kernel.tier_merges


def test_the_demo_default_folds_with_the_same_tier_weights_as_before_the_merges(tmp_path):
    runtime, _, day_id = scenario(tmp_path, "demo")
    instance, merges = scenario_instance(runtime, day_id)

    assert tier_weights(instance, ORTOOLS_TOTAL, merges) == (DEMO_WEIGHTS_BEFORE, ())


def test_all_yugo_vostok_orders_pinned_with_rating_priority_fold_for_or_tools_with_rating_inside_engineers(tmp_path):
    runtime, _, day_id = scenario(tmp_path, "yugo-vostok", pinned=True)
    instance, merges = scenario_instance(runtime, day_id, PRIORITY)

    ortools = Supports(features=FEATURES, limits=Limits(total=ORTOOLS_TOTAL))

    result = fold_tiers(instance, "engine-ortools", ortools, merges)

    assert sum(spec.drop.get("pinned", 0) for spec in instance.orders) == 83
    assert isinstance(result, tuple), result
    assert result[1] == (Message(key="kernel.tier.bounded", params={"tier": "rating", "into": "engineers"}),)


@pytest.mark.slow
def test_all_yugo_vostok_orders_pinned_with_rating_priority_give_a_plan_with_the_merge_note(tmp_path):
    runtime, client, day_id = scenario(tmp_path, "yugo-vostok", pinned=True)
    # OR-Tools drops zone-return, so exercise its bound using a supported zone
    # switch price. The production default engine is configurable (also Rust).
    settings = {
        **PRIORITY,
        "zones": {"switch_m": 240_000, "return_m": 0},
        "kernel": {"engine": "engine-ortools", "time_limit_s": 5, "no_improve_s": 2},
    }
    call = {"name": "kernel.compute", "request_id": "compute", "day_id": day_id, "args": {"settings": settings}}

    computed = finished(client, client.post("/api/operations/kernel.compute", json=call))

    plan = runtime.store.records(day_id).get(Plan, json.loads(computed["result"])["plan_id"])
    keys = [note.key for note in plan.notes]
    assert "kernel.tier.bounded" in keys and "kernel.tier.overflow" not in keys
    assert plan.engine.startswith("engine-ortools@") and any(plan.routes.values())
