import json
from types import MappingProxyType

from planner.kernel.api import Nodes, StartPoint
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import Message
from planner.kernel.records import DayState, Engineer, EngineerState, Order, Plan, Point, Vehicle
from planner.kernel.runtime.assembly import (
    Frame,
    Terms,
    assemble,
    canonical,
    contributions,
    engine_order,
    fold_tiers,
    frame,
    incompatible,
    initial,
    merge,
    ranked,
    tier_weights,
)
from planner.kernel.runtime.loader import KERNEL_I18N, Contribution, Registry
from planner.kernel.runtime.view import render
from planner.kernel.settings import KernelSettings, VariantParams
from planner.kernel.terms import (
    Allowed,
    Break,
    Capacity,
    Demand,
    DistancePrice,
    DropPrice,
    ExtraService,
    FirstVisit,
    FixedPrice,
    ForbiddenPair,
    LegPrice,
    LoadSpread,
    MinutePrice,
    OrderWindow,
    PairPrice,
    Range,
    RouteWindow,
    SoftEnd,
    SoftStart,
    SyncVisit,
    ZoneReturn,
)
from planner.kernel.vocabulary import (
    FEATURES,
    BreakRule,
    ExtraSpec,
    Instance,
    LegSpec,
    Limits,
    OrderSpec,
    PairSpec,
    RouteSpec,
    Search,
    SoftBound,
    Supports,
    TravelMatrix,
    Window,
    ZoneSpec,
    cost_bound,
)
from tests.kernel.fakes import FakeView

SEARCH = Search(time_limit_s=20, no_improve_s=6, seed=42)
EVERYTHING = Supports(features=FEATURES)
TWO_NODES = TravelMatrix(time_min=((0, 10), (10, 0)), distance_m=((0, 1000), (1000, 0)))
HOME = Point(55.70, 37.60)
OFFICE = Point(55.75, 37.62)
FLAT = Point(55.80, 37.50)
SHOP = Point(55.72, 37.70)
BASE = Plan(id="p1", day_id="d", version=1, routes={"e1": ("o2", "o1")}, params=VariantParams())
FOUR_NODES = TravelMatrix(
    time_min=((0, 5, 10, 15), (5, 0, 10, 15), (10, 10, 0, 20), (15, 15, 20, 0)),
    distance_m=((0, 500, 1000, 1500), (500, 0, 1000, 1500), (1000, 1000, 0, 2000), (1500, 1500, 2000, 0)),
)


def instance(orders=(), routes=(), **fields):
    return Instance(id="i", travel={"car": TWO_NODES}, orders=orders, routes=routes, search=SEARCH, **fields)


def day(engineers=None, pool=(), at=0):
    return DayState(day_id="d", at=at, basis=0, pool=pool, engineers=MappingProxyType(engineers or {}), at_s=at * 60)


def square(points):
    zeros = tuple((0,) * len(points) for _ in points)
    return TravelMatrix(time_min=zeros, distance_m=zeros)


def registry(*added, uses=None, supports=None):
    plugins = tuple(dict.fromkeys(plugin_id for plugin_id, _, _ in added))
    uses = uses or {}
    supports = supports or {}
    points = {}
    for plugin_id, point, value in added:
        contribution = Contribution(plugin_id=plugin_id, point=point, key="", name=plugin_id, value=value)
        points[point] = (*points.get(point, ()), contribution)
    manifests = {
        plugin_id: Manifest(
            id=plugin_id,
            version="1.0.0",
            contract="1.0",
            uses=uses.get(plugin_id, ()),
            provides=("engine",) if plugin_id in supports else (),
            supports=supports.get(plugin_id),
        )
        for plugin_id in plugins
    }
    return Registry(
        plugins=plugins,
        statuses={plugin_id: PluginStatus(manifest=manifests[plugin_id], enabled=True) for plugin_id in plugins},
        points=points,
        hooks={},
        capabilities={},
        supports=supports,
        models={},
        settings={},
    )


def scoped(plugin_id):
    return FakeView(settings={"plugin": plugin_id})


def two_by_two(ready_at=None, load_min=None):
    return Frame(
        nodes=Nodes(
            points=(HOME, OFFICE, FLAT, SHOP),
            order_node={"o1": 2, "o2": 3},
            start_node={"e2": 1, "e1": 0},
            travel={"car": FOUR_NODES},
        ),
        service_min={"o2": 45, "o1": 30},
        modes={"e2": "car", "e1": "car"},
        ready_at=ready_at or {"e1": 0, "e2": 0},
        load_min=load_min or {"e1": 0, "e2": 0},
    )


def engines(*names):
    return (
        ("windows", "constraints", lambda view, nodes: ()),
        *((name, "engine", object()) for name in names),
        ("zones", "objective", lambda view, nodes: ()),
    )


def test_canonical_sorts_orders_routes_and_allowed_by_id():
    given = instance(
        orders=(
            OrderSpec(id="o2", node=1, service_min=30, allowed=("e2", "e1")),
            OrderSpec(id="o1", node=1, service_min=30),
        ),
        routes=(RouteSpec(id="e2", mode="car", start_node=0), RouteSpec(id="e1", mode="car", start_node=0)),
    )

    result = canonical(given)

    assert [spec.id for spec in result.orders] == ["o1", "o2"]
    assert [spec.id for spec in result.routes] == ["e1", "e2"]
    assert result.orders[1].allowed == ("e1", "e2")


def test_rank_is_the_most_important_tier_with_a_drop_price():
    given = instance(
        tiers=("emergency", "coverage", "main"),
        orders=(
            OrderSpec(id="repair", node=1, service_min=30, drop={"coverage": 1000, "main": 5}),
            OrderSpec(id="burst", node=1, service_min=30, drop={"emergency": 1}),
            OrderSpec(id="visit", node=1, service_min=30, drop={"emergency": 0, "main": 7}),
            OrderSpec(id="free", node=1, service_min=30),
        ),
    )

    assert [spec.rank for spec in ranked(given).orders] == [1, 0, 2, 0]


def test_folding_weighs_a_higher_tier_above_every_cost_below():
    given = instance(
        tiers=("coverage", "main"),
        orders=(
            OrderSpec(
                id="o1",
                node=1,
                service_min=30,
                drop={"coverage": 1000},
                soft_upper=SoftBound(at=600, tier="main", per_min=1),
            ),
            OrderSpec(id="o2", node=1, service_min=30, drop={"coverage": 1000}),
        ),
        routes=(RouteSpec(id="e1", mode="car", start_node=0, fixed={"main": 100_000}),),
        pairs=(PairSpec(route="e1", order="o2", price={"coverage": 5}),),
        legs=(LegSpec(tier="coverage", matrix=((0, 2), (2, 0))),),
        per_m={"main": 1},
    )

    result, notes = fold_tiers(given, "rust", EVERYTHING)

    assert result.tiers == ("main",) and notes == ()
    assert [spec.drop for spec in result.orders] == [{"main": 103_441_000}, {"main": 103_441_000}]
    assert result.orders[0].soft_upper == SoftBound(at=600, tier="main", per_min=1)
    assert result.routes[0].fixed == {"main": 100_000}
    assert result.pairs[0].price == {"main": 517_205}
    assert result.legs == (LegSpec(tier="main", matrix=((0, 206_882), (206_882, 0))),)
    assert result.per_m == {"main": 1}


def test_folded_instance_over_an_engine_limit_names_the_limit():
    given = instance(routes=(RouteSpec(id="e1", mode="car", start_node=0, fixed={"main": 100_000}),))

    result = fold_tiers(given, "rust", Supports(features=FEATURES, limits=Limits(total=10)))

    assert result == Message(
        key="kernel.engine.limit", params={"engine": "rust", "limit": "total", "value": 100_000, "max": 10}
    )


def test_weights_beyond_int64_refuse_with_tier_overflow():
    given = instance(
        tiers=("coverage", "main"),
        orders=(OrderSpec(id="o1", node=1, service_min=30, drop={"coverage": 2**40}),),
        routes=(RouteSpec(id="e1", mode="car", start_node=0, fixed={"main": 2**40}),),
    )

    assert fold_tiers(given, "rust", EVERYTHING) == Message(key="kernel.tier.overflow", params={"engine": "rust"})


LADDER = ("pin", "cover", "rate", "fleet", "dist")
MERGES = {"rate": "bounded", "pin": "weighted"}


def ladder(pinned=True):
    """Ярусы закрепления, покрытия (10 и 100), рейтинга пар (30), инженера (1) и метра; строго сумма 81 292 625."""
    pin = {"pin": 1} if pinned else {}
    return instance(
        tiers=LADDER,
        orders=(
            OrderSpec(id="o1", node=1, service_min=30, drop={"cover": 10, **pin}),
            OrderSpec(id="o2", node=1, service_min=30, drop={"cover": 100}),
        ),
        routes=tuple(RouteSpec(id=id, mode="car", start_node=0, fixed={"fleet": 1}) for id in ("e1", "e2")),
        pairs=(
            PairSpec(route="e1", order="o1", price={"rate": 30}),
            PairSpec(route="e2", order="o2", price={"rate": 30}),
        ),
        per_m={"dist": 1},
    )


def capped(total):
    return Supports(features=FEATURES, limits=Limits(total=total))


def test_a_fold_that_fits_keeps_the_strict_weights_and_merges_nothing():
    assert tier_weights(ladder(), 81_292_625, MERGES) == (
        {"dist": 1, "fleet": 2001, "rate": 6003, "cover": 366_183, "pin": 40_646_313},
        (),
    )


def test_a_tier_without_prices_is_not_merged_and_not_noted():
    weights, notes = tier_weights(ladder(pinned=False), 2_000_000, {"pin": "weighted", "rate": "bounded"})

    assert weights["rate"] == 33
    assert notes == (Message(key="kernel.tier.bounded", params={"tier": "rate", "into": "fleet"}),)


def test_an_overflowing_fold_first_weighs_the_bounded_tier_within_one_unit_of_the_tier_below():
    folded, notes = fold_tiers(ladder(), "rust", capped(1_772_225), MERGES)
    weights, _ = tier_weights(ladder(), 1_772_225, MERGES)

    assert weights == {"dist": 1, "fleet": 2001, "rate": 33, "cover": 7983, "pin": 886_113}
    assert cost_bound(folded) == 1_772_225
    assert notes == (Message(key="kernel.tier.bounded", params={"tier": "rate", "into": "fleet"}),)


def test_a_still_overflowing_fold_then_weighs_one_pinned_unit_as_k_units_of_the_tier_below():
    folded, notes = fold_tiers(ladder(), "rust", capped(1_500_000), MERGES)

    assert cost_bound(folded) == 1_444_922
    assert [spec.drop for spec in folded.orders] == [{"dist": 79_830 + 7 * 79_830}, {"dist": 798_300}]
    assert notes == (
        Message(key="kernel.tier.bounded", params={"tier": "rate", "into": "fleet"}),
        Message(key="kernel.tier.weighted", params={"tier": "pin", "into": "cover", "k": 7}),
    )


def test_a_fold_that_overflows_after_every_merge_is_refused_as_before():
    given = instance(
        tiers=("emergency", "coverage", "main"),
        orders=(OrderSpec(id="o1", node=1, service_min=30, drop={"emergency": 2**40, "coverage": 2**40}),),
        routes=(RouteSpec(id="e1", mode="car", start_node=0, fixed={"main": 2**40}),),
    )

    assert fold_tiers(ladder(), "rust", capped(1_000_000), MERGES) == Message(
        key="kernel.engine.limit", params={"engine": "rust", "limit": "total", "value": 1_045_772, "max": 1_000_000}
    )
    assert fold_tiers(given, "rust", EVERYTHING, {"coverage": "weighted"}) == Message(
        key="kernel.tier.overflow", params={"engine": "rust"}
    )


def adjacent():
    """Ярусы a, b, c: четыре пары по 500 в a, две заявки по 1 в b, два маршрута по 1 в c; строго сумма 18 008."""
    return instance(
        tiers=("a", "b", "c"),
        orders=tuple(OrderSpec(id=id, node=1, service_min=30, drop={"b": 1}) for id in ("o1", "o2")),
        routes=tuple(RouteSpec(id=id, mode="car", start_node=0, fixed={"c": 1}) for id in ("e1", "e2")),
        pairs=tuple(
            PairSpec(route=route, order=order, price={"a": 500}) for route in ("e1", "e2") for order in ("o1", "o2")
        ),
    )


def test_a_bounded_tier_raises_the_tier_below_until_the_whole_tier_weighs_one_unit_of_it():
    assert tier_weights(adjacent(), 6002, {"a": "bounded"}) == (
        {"c": 1, "b": 2000, "a": 1},
        (Message(key="kernel.tier.bounded", params={"tier": "a", "into": "b"}),),
    )


def test_a_bounded_tier_merged_into_a_merged_tier_still_weighs_at_most_one_unit_of_it_or_is_refused():
    chained = {"a": "bounded", "b": "bounded"}
    weighted = {"a": "bounded", "b": "weighted"}

    assert tier_weights(adjacent(), 6001, chained)[0] == {"c": 4000, "b": 2000, "a": 1}
    assert tier_weights(adjacent(), 6001, weighted)[0] == {"c": 1000, "b": 2000, "a": 1}
    assert fold_tiers(adjacent(), "rust", capped(6001), chained) == Message(
        key="kernel.engine.limit", params={"engine": "rust", "limit": "total", "value": 14_000, "max": 6001}
    )
    assert fold_tiers(adjacent(), "rust", capped(6001), weighted) == Message(
        key="kernel.engine.limit", params={"engine": "rust", "limit": "total", "value": 8000, "max": 6001}
    )


def test_the_weighted_note_agrees_the_number_of_units_in_russian():
    template = json.loads((KERNEL_I18N / "ru.json").read_text(encoding="utf-8"))["tier.weighted"]
    tails = [render(template, {"tier": "pinned", "into": "coverage", "k": k}).split(": ")[1] for k in (2, 5, 12, 21)]

    assert tails == [
        "одна единица pinned весит как 2 единицы coverage",
        "одна единица pinned весит как 5 единиц coverage",
        "одна единица pinned весит как 12 единиц coverage",
        "одна единица pinned весит как 21 единица coverage",
    ]


def test_frame_builds_nodes_from_starts_and_orders():
    asked = []
    view = FakeView(
        records=(
            Engineer(id="e2", name="Б", mode="foot", vehicle_id="v1"),
            Engineer(id="e1", name="А", mode="car"),
            Vehicle(id="v1", mode="car"),
            Order(id="o2", point=SHOP),
            Order(id="o1", point=FLAT),
            Order(id="later", point=FLAT),
        ),
        day=day({"e2": EngineerState(engineer_id="e2", free_at=600, position=OFFICE, load_min=120)}, ("o2", "o1")),
        services={
            "start_point": lambda engineer: {"e1": StartPoint(HOME, ready_at=480)}[engineer.id],
            "duration": lambda order: {"o1": 30, "o2": 45}[order.id],
            "travel": lambda mode, points, orders: asked.append((mode, tuple(points), tuple(orders))) or square(points),
        },
    )

    result = frame(view)

    assert result.nodes.points == (HOME, OFFICE, FLAT, SHOP)
    assert result.nodes.start_node == {"e1": 0, "e2": 1}
    assert result.nodes.order_node == {"o1": 2, "o2": 3}
    assert asked == [("car", (HOME, OFFICE, FLAT, SHOP), (None, None, "o1", "o2"))]
    assert result.nodes.travel == {"car": square(range(4))}
    assert result.service_min == {"o1": 30, "o2": 45}
    assert result.modes == {"e1": "car", "e2": "car"}
    assert result.ready_at == {"e1": 480, "e2": 600}
    assert result.load_min == {"e1": 0, "e2": 120}
    assert result.notes == ()


def test_frame_leaves_out_what_it_cannot_place_with_a_reason():
    view = FakeView(
        records=(
            Engineer(id="e1", name="А", mode="car"),
            Engineer(id="homeless", name="Б", mode="car"),
            Engineer(id="cyclist", name="В", mode="bike"),
            Engineer(id="sick", name="Г", mode="car"),
            Order(id="o1", point=FLAT),
            Order(id="unknown", point=SHOP),
            Order(id="nowhere", point=None),
        ),
        day=day({"sick": EngineerState(engineer_id="sick", free_at=0, closed=True)}, ("o1", "unknown", "nowhere")),
        services={
            "start_point": lambda engineer: None if engineer.id == "homeless" else StartPoint(HOME),
            "duration": lambda order: 30 if order.id == "o1" else None,
            "travel": lambda mode, points, orders: square(points) if mode == "car" else None,
        },
    )

    result = frame(view)

    assert result.notes == (
        Message(key="kernel.start.missing", params={"engineer": "homeless"}),
        Message(key="kernel.point.missing", params={"order": "nowhere"}),
        Message(key="kernel.duration.missing", params={"order": "unknown"}),
        Message(key="kernel.travel.missing", params={"engineer": "cyclist", "mode": "bike"}),
    )
    assert result.nodes.start_node == {"e1": 1}
    assert result.nodes.order_node == {"o1": 2}
    assert result.modes == {"e1": "car"}


def test_contributions_ask_each_plugin_with_its_own_view_in_config_order():
    nodes_seen = []

    def window(view, nodes):
        nodes_seen.append(nodes)
        return [OrderWindow(order_id=view.settings["plugin"], start=480, end=720)]

    def price(amount):
        return lambda view, nodes: (DropPrice(order_id=view.settings["plugin"], tier="main", amount=amount),)

    given = registry(
        ("windows", "constraints", window),
        ("coverage", "objective", price(1000)),
        ("windows", "objective", price(5)),
        ("coverage", "objective", price(7)),
        ("ignored", "objective", price(1)),
    )

    result = contributions(given, scoped, "nodes", excluded=("ignored",))

    assert result == (
        Terms(
            plugin_id="windows",
            constraints=(OrderWindow(order_id="windows", start=480, end=720),),
            objective=(DropPrice(order_id="windows", tier="main", amount=5),),
        ),
        Terms(
            plugin_id="coverage",
            objective=(
                DropPrice(order_id="coverage", tier="main", amount=1000),
                DropPrice(order_id="coverage", tier="main", amount=7),
            ),
        ),
    )
    assert nodes_seen == ["nodes"]


def test_initial_takes_the_first_answer_in_config_order():
    given = registry(
        ("silent", "initial", lambda view, nodes: None),
        ("urgent", "initial", lambda view, nodes: {"e1": ["o1"], "e2": []}),
        ("late", "initial", lambda view, nodes: {"e1": ["o2"]}),
    )

    assert initial(given, scoped, "nodes", BASE, KernelSettings()) == {"e1": ("o1",), "e2": ()}


def test_initial_without_answers_starts_from_the_base_plan():
    given = registry(("silent", "initial", lambda view, nodes: None))

    assert initial(given, scoped, "nodes", BASE, KernelSettings()) == {"e1": ("o2", "o1")}
    assert initial(given, scoped, "nodes", BASE, KernelSettings(from_scratch=True)) == {}
    assert initial(given, scoped, "nodes", None, KernelSettings()) == {}


def test_merge_without_terms_gives_orders_routes_search_and_known_initial_routes():
    result = merge(two_by_two(), (), {"e1": ("o2", "gone"), "fired": ("o1",)}, KernelSettings(seed=7))

    assert result.instance.orders == (
        OrderSpec(id="o1", node=2, service_min=30),
        OrderSpec(id="o2", node=3, service_min=45),
    )
    assert result.instance.routes == (
        RouteSpec(id="e1", mode="car", start_node=0),
        RouteSpec(id="e2", mode="car", start_node=1),
    )
    assert result.instance.travel == {"car": FOUR_NODES}
    assert result.instance.tiers == ("main",)
    assert result.instance.search == Search(time_limit_s=20, no_improve_s=6, seed=7)
    assert result.instance.initial == {"e1": ("o2",)}
    assert result.nodes == two_by_two().nodes
    assert result.notes == ()


def test_order_windows_intersect_and_an_empty_one_leaves_the_order_out():
    terms = (
        Terms(plugin_id="shift", constraints=(OrderWindow(order_id="o1", start=480, end=1080),)),
        Terms(
            plugin_id="customer",
            constraints=(
                OrderWindow(order_id="o1", start=600, end=720),
                OrderWindow(order_id="o2", start=900, end=1000),
            ),
        ),
        Terms(plugin_id="late", constraints=(OrderWindow(order_id="o2", start=300, end=800),)),
    )

    result = merge(two_by_two(), terms, {"e1": ("o2", "o1")}, KernelSettings())

    assert result.instance.orders == (OrderSpec(id="o1", node=2, service_min=30, window=Window(start=600, end=720)),)
    assert result.instance.initial == {"e1": ("o1",)}
    assert result.notes == (Message(key="kernel.window.empty", params={"order": "o2"}),)


def test_route_window_starts_no_earlier_than_the_engineer_is_ready():
    terms = (
        Terms(plugin_id="shift", constraints=(RouteWindow(engineer_id="e1", start=480, end=1080),)),
        Terms(plugin_id="other", constraints=(RouteWindow(engineer_id="e1", start=500, end=1000),)),
    )

    result = merge(two_by_two(ready_at={"e1": 540, "e2": 0}), terms, {}, KernelSettings())

    assert [spec.window for spec in result.instance.routes] == [Window(start=540, end=1000), None]


def test_constraints_merge_by_the_vocabulary_table():
    terms = (
        Terms(
            plugin_id="skills",
            constraints=(
                Allowed(order_id="o1", engineer_ids=frozenset({"e1", "e2", "fired"})),
                Allowed(order_id="o2", engineer_ids=frozenset({"fired"})),
                ExtraService(engineer_id="e1", order_id="o1", minutes=10),
                Demand(order_id="o1", kind="cable", amount=2),
                Capacity(engineer_id="e1", kind="cable", amount=10),
                Range(engineer_id="e1", max_m=50_000),
                SyncVisit(order_id="o2", max_gap_min=15),
                ForbiddenPair(first="o2", second="o1"),
                Break(engineer_id="e1", earliest=720, latest=900, minutes=30),
            ),
        ),
        Terms(
            plugin_id="stock",
            constraints=(
                Allowed(order_id="o1", engineer_ids=frozenset({"e1", "e2", "other"})),
                ExtraService(engineer_id="e1", order_id="o1", minutes=5),
                ExtraService(engineer_id="e2", order_id="gone", minutes=5),
                Demand(order_id="o1", kind="cable", amount=3),
                Capacity(engineer_id="e1", kind="cable", amount=4),
                Range(engineer_id="e1", max_m=30_000),
                SyncVisit(order_id="o2", max_gap_min=5),
                ForbiddenPair(first="o1", second="o2"),
                ForbiddenPair(first="o1", second="gone"),
                Break(engineer_id="e1", earliest=780, latest=960, minutes=45),
            ),
        ),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings()).instance

    first, second = result.orders
    assert (first.allowed, second.allowed) == (("e1", "e2"), ())
    assert result.extra == (ExtraSpec(route="e1", order="o1", minutes=15),)
    assert first.demand == {"cable": 5}
    assert result.routes[0].capacity == {"cable": 4}
    assert result.routes[0].max_distance_m == 30_000
    assert (first.sync_gap_min, second.sync_gap_min) == (None, 5)
    assert result.forbidden_pairs == (("o1", "o2"),)
    assert result.routes[0].break_rule == BreakRule(earliest=780, latest=900, minutes=45)
    assert result.routes[1].break_rule is None


def test_prices_add_up_by_tier():
    terms = (
        Terms(
            plugin_id="coverage",
            objective=(
                DropPrice(order_id="o1", tier="coverage", amount=1000),
                DropPrice(order_id="o2", tier="main", amount=7),
                PairPrice(engineer_id="e1", order_id="o1", tier="main", amount=40),
                FixedPrice(engineer_id="e1", tier="main", amount=100_000),
                MinutePrice(engineer_id="e2", tier="main", amount=2),
                DistancePrice(tier="main", per_m=1),
                LoadSpread(tier="main", per_min=3),
                LegPrice(tier="main", matrix=((0, 1, 1, 1),) * 4),
            ),
        ),
        Terms(
            plugin_id="rating",
            objective=(
                DropPrice(order_id="o1", tier="main", amount=5),
                DropPrice(order_id="o1", tier="coverage", amount=500),
                PairPrice(engineer_id="e1", order_id="o1", tier="main", amount=2),
                FixedPrice(engineer_id="e1", tier="main", amount=1),
                MinutePrice(engineer_id="e2", tier="main", amount=3),
                DistancePrice(tier="main", per_m=2),
                LoadSpread(tier="main", per_min=4),
                LegPrice(tier="main", matrix=((0, 2, 2, 2),) * 4),
                LegPrice(tier="main", matrix=((5, 5, 5, 5),) * 4, mode="car"),
            ),
        ),
    )

    result = merge(
        two_by_two(load_min={"e1": 0, "e2": 90}), terms, {}, KernelSettings(tiers=("coverage", "main"))
    ).instance

    assert [spec.drop for spec in result.orders] == [{"coverage": 1500, "main": 5}, {"main": 7}]
    assert [spec.rank for spec in result.orders] == [0, 1]
    assert result.pairs == (PairSpec(route="e1", order="o1", price={"main": 42}),)
    assert result.routes[0].fixed == {"main": 100_001}
    assert result.routes[1].per_min == {"main": 5}
    assert result.per_m == {"main": 3}
    assert result.load_spread == {"main": 7}
    assert [spec.initial_load_min for spec in result.routes] == [0, 90]
    assert result.legs == (
        LegSpec(tier="main", matrix=((0, 3, 3, 3),) * 4),
        LegSpec(tier="main", matrix=((5, 5, 5, 5),) * 4, mode="car"),
    )


def test_zone_return_takes_the_first_contribution_in_config_order():
    terms = (
        Terms(plugin_id="zones", objective=(ZoneReturn(zone_of_node=(0, 0, 1, 1), tier="main", amount=500),)),
        Terms(plugin_id="other", objective=(ZoneReturn(zone_of_node=(0, 1, 1, 1), tier="main", amount=9),)),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings()).instance

    assert result.zone_return == ZoneSpec(zone_of_node=(0, 0, 1, 1), price={"main": 500})


def test_first_visit_answers_must_agree():
    terms = (
        Terms(plugin_id="urgent", constraints=(FirstVisit("e1", "o1"), FirstVisit("e2", "o1"))),
        Terms(plugin_id="pins", constraints=(FirstVisit("e1", "o1"), FirstVisit("e2", "o2"))),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings())

    assert [spec.first_visit for spec in result.instance.routes] == ["o1", None]
    assert result.notes == (
        Message(key="kernel.first-visit.conflict", params={"engineer": "e2", "orders": ("o1", "o2")}),
    )


def test_soft_bounds_keep_one_per_side_and_note_the_losers():
    terms = (
        Terms(
            plugin_id="wish",
            objective=(
                SoftStart(order_id="o1", side="upper", at=600, tier="main", per_min=1),
                SoftEnd(engineer_id="e1", at=1080, tier="main", per_min=2),
            ),
        ),
        Terms(
            plugin_id="sla",
            objective=(
                SoftStart(order_id="o1", side="upper", at=660, tier="coverage", per_min=1),
                SoftStart(order_id="o1", side="lower", at=540, tier="main", per_min=1),
                SoftEnd(engineer_id="e1", at=1020, tier="main", per_min=2),
            ),
        ),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings(tiers=("coverage", "main")))

    assert result.instance.orders[0].soft_upper == SoftBound(at=660, tier="coverage", per_min=1)
    assert result.instance.orders[0].soft_lower == SoftBound(at=540, tier="main", per_min=1)
    assert result.instance.routes[0].soft_end == SoftBound(at=1020, tier="main", per_min=2)
    assert result.notes == (
        Message(key="kernel.soft.dropped", params={"plugin": "wish", "id": "o1"}),
        Message(key="kernel.soft.dropped", params={"plugin": "wish", "id": "e1"}),
    )


def test_a_price_in_an_unknown_tier_drops_only_the_objective_of_that_plugin():
    terms = (
        Terms(
            plugin_id="rating",
            constraints=(OrderWindow(order_id="o1", start=600, end=700),),
            objective=(
                DropPrice(order_id="o1", tier="main", amount=1),
                DropPrice(order_id="o1", tier="stars", amount=9),
            ),
        ),
        Terms(plugin_id="coverage", objective=(DropPrice(order_id="o1", tier="main", amount=1000),)),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings())

    assert result.instance.orders[0].window == Window(start=600, end=700)
    assert result.instance.orders[0].drop == {"main": 1000}
    assert result.notes == (Message(key="kernel.tier.plugin", params={"tiers": "stars", "plugin": "rating"}),)


def test_contributions_outside_the_engine_supports_are_dropped_with_a_note():
    terms = (
        Terms(
            plugin_id="shift",
            constraints=(
                OrderWindow(order_id="o1", start=600, end=700),
                Range(engineer_id="e1", max_m=10),
                Range(engineer_id="e2", max_m=10),
            ),
            objective=(SoftStart(order_id="o1", side="lower", at=620, tier="main", per_min=1),),
        ),
    )
    supports = Supports(features=frozenset({"order-window"}))

    result = merge(two_by_two(), terms, {"e1": ("o1",)}, KernelSettings(), supports, "rust")

    assert result.instance.orders[0].window == Window(start=600, end=700)
    assert result.instance.orders[0].soft_lower is None
    assert [spec.max_distance_m for spec in result.instance.routes] == [None, None]
    assert result.instance.initial == {}
    assert result.notes == (
        Message(key="kernel.engine.dropped", params={"plugin": "shift", "feature": "range", "engine": "rust"}),
        Message(
            key="kernel.engine.dropped", params={"plugin": "shift", "feature": "soft-start-lower", "engine": "rust"}
        ),
    )


def test_instance_id_follows_the_content():
    once = merge(two_by_two(), (), {}, KernelSettings()).instance.id
    again = merge(two_by_two(), (), {}, KernelSettings()).instance.id
    other = merge(two_by_two(), (), {}, KernelSettings(seed=1)).instance.id

    assert once == again != other


def test_a_plugin_is_off_for_an_engine_that_lacks_what_it_uses():
    given = registry(
        *engines("rust", "ortools"),
        uses={"windows": ("order-window",), "zones": ("zone-return", "drop-price")},
        supports={"rust": EVERYTHING, "ortools": Supports(features=frozenset({"order-window", "drop-price"}))},
    )

    assert incompatible(given, "rust") == {}
    assert incompatible(given, "ortools") == {
        "zones": Message(
            key="kernel.engine.features", params={"plugin": "zones", "engine": "ortools", "features": "zone-return"}
        )
    }


def test_engine_order_puts_the_chosen_engine_first_and_skips_engines_that_lack_a_mandatory_feature():
    lacking = Supports(features=frozenset({"order-window"}))
    given = registry(
        *engines("ortools", "rust", "vroom"),
        uses={"zones": ("zone-return",)},
        supports={"ortools": lacking, "rust": EVERYTHING, "vroom": EVERYTHING},
    )

    assert engine_order(given, KernelSettings(engine="vroom")) == ("vroom", "rust")
    assert engine_order(given, KernelSettings(engine="ortools")) == ("rust", "vroom")
    assert engine_order(given, KernelSettings(engine="gone")) == ("rust", "vroom")


def test_assembly_for_an_engine_leaves_out_what_it_cannot_take_and_folds_tiers():
    called = []
    rust = Supports(features=FEATURES - {"zone-return", "soft-start-lower"})
    added = (
        (
            "coverage",
            "objective",
            lambda view, nodes: (
                DropPrice(order_id="o1", tier="coverage", amount=1000),
                FixedPrice(engineer_id="e1", tier="main", amount=100),
            ),
        ),
        ("zones", "objective", lambda view, nodes: called.append("zones") or (ZoneReturn((0, 0), "main", 50),)),
        ("wish", "objective", lambda view, nodes: (SoftStart("o1", "lower", 540, "main", 1),)),
        ("rust", "engine", object()),
        ("tiny", "engine", object()),
    )
    supports = {"rust": rust, "tiny": rust.model_copy(update={"limits": Limits(total=10)})}
    given = registry(*added, supports=supports)
    strict = registry(*added, uses={"zones": ("zone-return",)}, supports=supports)
    view = FakeView(
        records=(Engineer(id="e1", name="А", mode="car"), Order(id="o1", point=FLAT)),
        day=day(pool=("o1",)),
        plan=BASE,
        kernel=KernelSettings(tiers=("coverage", "main")),
        services={
            "start_point": lambda engineer: StartPoint(HOME),
            "duration": lambda order: 30,
            "travel": lambda mode, points, orders: square(points),
        },
    )

    whole = assemble(given, view, lambda plugin_id: view)
    for_rust = assemble(given, view, lambda plugin_id: view, "rust")

    assert whole.instance.tiers == ("coverage", "main")
    assert whole.instance.orders[0].drop == {"coverage": 1000}
    assert whole.instance.orders[0].soft_lower == SoftBound(at=540, tier="main", per_min=1)
    assert whole.instance.zone_return == ZoneSpec(zone_of_node=(0, 0), price={"main": 50})
    assert whole.instance.initial == {"e1": ("o1",)}
    assert whole.notes == ()
    assert for_rust.instance.tiers == ("main",)
    assert for_rust.instance.orders[0].drop == {"main": 101_000}
    assert for_rust.instance.orders[0].soft_lower is None
    assert for_rust.instance.zone_return is None
    assert for_rust.notes == (
        Message(key="kernel.engine.dropped", params={"plugin": "zones", "feature": "zone-return", "engine": "rust"}),
        Message(
            key="kernel.engine.dropped", params={"plugin": "wish", "feature": "soft-start-lower", "engine": "rust"}
        ),
    )
    assert assemble(strict, view, lambda plugin_id: view, "rust") == Message(
        key="kernel.engine.features", params={"plugin": "zones", "engine": "rust", "features": "zone-return"}
    )
    assert assemble(given, view, lambda plugin_id: view, "tiny") == Message(
        key="kernel.engine.limit", params={"engine": "tiny", "limit": "total", "value": 101_100, "max": 10}
    )


def test_an_engineer_ready_after_the_route_window_is_left_out_with_a_note():
    shift = Terms(plugin_id="shift", constraints=(RouteWindow(engineer_id="e2", start=480, end=1080),))

    result = merge(two_by_two(ready_at={"e1": 1500, "e2": 1200}), (shift,), {}, KernelSettings())

    assert result.instance.routes == ()
    assert result.notes == (
        Message(key="kernel.window.closed", params={"engineer": "e2"}),
        Message(key="kernel.window.closed", params={"engineer": "e1"}),
    )


def test_terms_outside_the_vocabulary_bounds_are_dropped_with_a_note():
    terms = (
        Terms(plugin_id="price", objective=(DropPrice(order_id="o1", tier="main", amount=-1),)),
        Terms(plugin_id="late", constraints=(OrderWindow(order_id="o1", start=0, end=1500),)),
        Terms(plugin_id="rest", constraints=(Break(engineer_id="e1", earliest=0, latest=100, minutes=0),)),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings(tiers=("main",)))

    assert [spec.window for spec in result.instance.orders] == [None, None]
    assert all(spec.break_rule is None for spec in result.instance.routes)
    assert [note.params for note in result.notes] == [
        {"plugin": "price", "feature": "drop-price"},
        {"plugin": "late", "feature": "order-window"},
        {"plugin": "rest", "feature": "break"},
    ]


def test_break_windows_that_do_not_meet_give_no_break_and_a_note():
    terms = (
        Terms(plugin_id="law", constraints=(Break(engineer_id="e1", earliest=700, latest=800, minutes=30),)),
        Terms(plugin_id="union", constraints=(Break(engineer_id="e1", earliest=820, latest=900, minutes=30),)),
    )

    result = merge(two_by_two(), terms, {}, KernelSettings())

    assert result.instance.routes[0].break_rule is None
    assert result.notes == (Message(key="kernel.break.empty", params={"engineer": "e1"}),)


def test_an_engineer_who_had_the_break_gets_no_new_one():
    view = FakeView(
        records=(Engineer(id="e1", name="А", mode="car"),),
        day=day({"e1": EngineerState(engineer_id="e1", free_at=740, break_span=(720, 750))}),
        services={
            "start_point": lambda engineer: StartPoint(HOME),
            "travel": lambda mode, points, orders: square(points),
        },
    )
    rest = Terms(plugin_id="law", constraints=(Break(engineer_id="e1", earliest=700, latest=800, minutes=30),))

    result = merge(frame(view), (rest,), {}, KernelSettings())

    assert result.instance.routes[0].break_rule is None
