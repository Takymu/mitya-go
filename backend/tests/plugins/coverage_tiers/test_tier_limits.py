import pytest
from planner.kernel.changes import Put
from planner.kernel.runtime.assembly import fold_tiers
from planner.kernel.vocabulary import FEATURES, Instance, PairSpec, Supports, TravelMatrix, cost_bound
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
LARGEST_ROUTES = 256
LARGEST_ORDERS = 1000
MIX_STEP = 50
LONGEST_M = 200_000
LIMITS = MANIFEST.settings["properties"]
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


def assert_strict(folded):
    assert isinstance(folded, Instance)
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
    """Цена рейтинга каждой пары маршрута и не аварийной заявки, как её даёт плагин rating при этом числе заявок."""
    lowest = len(instance.orders) + 2
    priced = {pair.order: dict(pair.price) for pair in template.pairs}
    assert priced == {"connect": {"rating": 5}, "repair": {"rating": 5}}
    return instance.model_copy(
        update={
            "pairs": tuple(
                PairSpec(route=route.id, order=spec.id, price={"rating": lowest})
                for route in instance.routes
                for spec in instance.orders
                if not spec.id.startswith("burst")
            )
        }
    )


@pytest.mark.xfail(
    strict=True,
    reason="kernel.tier.overflow: шесть строгих ярусов с ценами rating и pinned на 256 x 1000"
    " дают около 1e10 x INT64_MAX; более точный cost_bound пар не спасает, нужна другая свёртка в ядре",
)
def test_six_tiers_fold_without_overflow_at_the_largest_instance_with_rating_priority_and_pins(steered):
    settings = {"coverage-tiers": STRONGEST, "rating": {"priority": True}}
    kinds = view_of(steered, settings).instance()

    assert kinds.tiers == ("emergency", "pinned", "coverage", "rating", "engineers", "km")
    assert all(spec.drop.get("pinned") == 1 for spec in kinds.orders)
    for emergencies in range(MIX_STEP, LARGEST_ORDERS, MIX_STEP):
        folded = fold_tiers(rated(largest(kinds, emergencies), kinds), "any-engine", Supports(features=FEATURES))
        assert isinstance(folded, Instance), folded


def test_without_pins_and_rating_priority_the_six_tiers_fold_to_the_objective_of_four(runtime):
    six = largest(view_of(runtime, {"coverage-tiers": STRONGEST}).instance(), LARGEST_ORDERS // 2)
    four = six.model_copy(update={"tiers": DECISION_30})

    assert six.tiers == ("emergency", "pinned", "coverage", "rating", "engineers", "km")
    assert fold_tiers(six, "any-engine", Supports(features=FEATURES)) == fold_tiers(
        four, "any-engine", Supports(features=FEATURES)
    )


def test_a_day_with_pins_keeps_the_pin_price_in_the_deployer_tiers(steered):
    plan, evaluation = planned(steered)

    assert not [note for note in plan.notes if note.params.get("plugin") == "manual-edit"]
    assert evaluation.cost["pinned"] == 0 and evaluation.unassigned == ()
