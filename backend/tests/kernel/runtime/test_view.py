import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

import pytest

from planner.kernel import KERNEL
from planner.kernel.changes import Actor, Block, Put
from planner.kernel.evaluation import Evaluation, Explanation
from pydantic import BaseModel

from planner.kernel.manifest import Manifest, PluginStatus, QuerySpec
from planner.kernel.messages import message
from planner.kernel.api import Arrival, Nodes, Query, StartPoint, query_spec
from planner.kernel.records import Engineer, Event, Order, Plan, Point, Route, StatusFact
from planner.kernel.runtime import assembly, day, loader, validator
from planner.kernel.runtime import store as stores
from planner.kernel.runtime.assembly import Assembled
from planner.kernel.runtime.loader import Contribution, Registry
from planner.kernel.runtime.view import Runtime, open_view
from planner.kernel.settings import KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Instance, Search, TravelMatrix
from tests.kernel.fakes import empty_day

ACTOR = Actor(kind="session", id="dispatcher")
NOW = "2026-10-19T09:00:00+03:00"


@dataclass(frozen=True)
class MemoryRecords:
    """Записи в памяти по протоколу Records."""

    items: tuple[Any, ...]

    def get(self, kind, id):
        return next((record for record in self.all(kind) if record.id == id), None)

    def all(self, kind):
        return tuple(record for record in self.items if isinstance(record, kind))


@dataclass(frozen=True)
class MemoryStore:
    """Хранилище в памяти по протоколу Store: записи дней, global, слои планов и кэш оценок."""

    days: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    shared: tuple[Any, ...] = ()
    layers: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    evaluations: Mapping[tuple[str, int], Any] = field(default_factory=dict)
    lock: Any = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    def transaction(self):
        return self.lock

    def records(self, day_id, plan_id=None, basis=None, changes=()):
        layer = tuple(change.record for change in self.layers.get(plan_id, ()))
        drafts = tuple(change.record for change in changes)
        return MemoryRecords(self.days.get(day_id, ()) + self.shared + layer + drafts)

    def cached(self, plan_id, version):
        return self.evaluations.get((plan_id, version))


def status(plugin_id: str, provides: Sequence[str] = (), queries: Mapping[str, QuerySpec] = MappingProxyType({})):
    manifest = Manifest(id=plugin_id, version="1.0.0", contract="1.0", provides=tuple(provides), queries=dict(queries))
    return PluginStatus(manifest=manifest, enabled=True)


def contribution(plugin_id: str, point: str, value: Any, key: str = "") -> Contribution:
    return Contribution(plugin_id=plugin_id, point=point, key=key, name=f"{plugin_id}.{key}", value=value)


def registry(
    *contributions: Contribution,
    provides: Mapping[str, Sequence[str]] = MappingProxyType({}),
    settings: Mapping[str, Mapping[str, Any]] = MappingProxyType({}),
) -> Registry:
    declared: dict[str, dict[str, QuerySpec]] = {}
    for item in contributions:
        if isinstance(item.value, Query):
            spec = query_spec(item.value.args, item.value.answer, item.value.version)
            declared.setdefault(item.plugin_id, {})[item.key] = spec
    plugins = tuple(dict.fromkeys([*provides, *(item.plugin_id for item in contributions)]))
    points: dict[str, tuple[Contribution, ...]] = {}
    for item in contributions:
        points[item.point] = points.get(item.point, ()) + (item,)
    capabilities: dict[str, tuple[str, ...]] = {}
    for plugin_id, names in provides.items():
        for name in names:
            capabilities[name] = capabilities.get(name, ()) + (plugin_id,)
    return Registry(
        plugins=plugins,
        statuses={
            plugin_id: status(plugin_id, provides.get(plugin_id, ()), declared.get(plugin_id, {}))
            for plugin_id in plugins
        },
        points=points,
        hooks={},
        capabilities=capabilities,
        supports={},
        models={},
        settings=settings,
    )


def fake_at(self, point, key=None):
    return tuple(item for item in self.points.get(point, ()) if key is None or item.key == key)


def fake_provider(self, capability):
    return next(iter(self.capabilities.get(capability, ())), None)


def fake_named(self, point, name):
    return next((item for item in self.points.get(point, ()) if item.name == name), None)


def fake_first(registry, point, scope, ask, key=None, excluded=()):
    asked = (item for item in registry.at(point, key) if item.plugin_id not in excluded)
    answers = (ask(item.value, scope(item.plugin_id)) for item in asked)
    return next((answer for answer in answers if answer is not None), None)


def fake_collect(registry, point, scope, ask, key=None, excluded=()):
    asked = (item for item in registry.at(point, key) if item.plugin_id not in excluded)
    return tuple((item.plugin_id, ask(item.value, scope(item.plugin_id))) for item in asked)


def fake_plugin_settings(registry, params, plugin_id):
    return {**registry.settings.get(plugin_id, {}), **params.settings.get(plugin_id, {})}


def fake_kernel_settings(registry, params):
    return KernelSettings.model_validate(params.settings.get(KERNEL, {}))


@pytest.fixture(autouse=True)
def loader_fakes(monkeypatch):
    monkeypatch.setattr(Registry, "at", fake_at)
    monkeypatch.setattr(Registry, "provider", fake_provider)
    monkeypatch.setattr(Registry, "named", fake_named)
    monkeypatch.setattr(loader, "first", fake_first)
    monkeypatch.setattr(loader, "collect", fake_collect)
    monkeypatch.setattr(loader, "plugin_settings", fake_plugin_settings)
    monkeypatch.setattr(loader, "kernel_settings", fake_kernel_settings)


def runtime(store: MemoryStore | None = None, built: Registry | None = None) -> Runtime:
    def build(plugins: tuple[str, ...]) -> Registry:
        return replace(built or registry(), plugins=plugins)

    return Runtime(store=store or MemoryStore(), registry=build, deployer=Layer(name="deployer"), clock=lambda: NOW)


def view_of(built: Registry, store: MemoryStore | None = None, plan: Plan | None = None, **settings: Any):
    params = VariantParams(plugins=built.plugins, settings=settings)
    return open_view(runtime(store, built), ACTOR, empty_day(), params, plan)


def test_open_view_carries_the_call_data():
    params = VariantParams(plugins=("start-home",), settings={KERNEL: {"time_limit_s": 60}})
    plan = Plan(id="p1", day_id="day", version=1, routes={}, params=params)
    day = empty_day(at=480)

    view = open_view(runtime(), ACTOR, day, params, plan)

    assert (view.actor, view.day, view.plan, view.now) == (ACTOR, day, plan, NOW)
    assert view.registry.plugins == ("start-home",)
    assert view.kernel.time_limit_s == 60
    assert view.events == () and view.replanning is False and view.supports is None
    assert not view.cancel.is_set()


def test_scoped_view_carries_the_plugin_settings_as_a_copy():
    built = registry(settings={"home": {"radius_m": 500, "zones": ["north"]}})
    view = view_of(built, home={"radius_m": 800})

    scoped = view.scoped("home")
    scoped.settings["zones"].append("south")

    assert scoped.settings == {"radius_m": 800, "zones": ["north", "south"]}
    assert view.scoped("home").settings["zones"] == ["north"]
    assert (scoped.actor, scoped.day, scoped.kernel) == (view.actor, view.day, view.kernel)


@dataclass(frozen=True)
class CountingStore(MemoryStore):
    calls: list = field(default_factory=list)

    def records(self, day_id, plan_id=None, basis=None, changes=()):
        self.calls.append(day_id)
        return super().records(day_id, plan_id, basis, changes)


def test_a_view_reads_the_store_once_for_all_its_reads():
    own = Engineer(id="e1", name="Иванов", mode="car")
    store = CountingStore(days={"day": (own,)})
    view = view_of(registry(), store)

    found = (view.get(Engineer, "e1"), tuple(view.all(Engineer)), view.get(Order, "o1"))

    assert found == (own, (own,), None)
    assert store.calls == ["day"]


def test_get_and_all_read_the_day_global_records_and_the_plan_layer():
    own = Engineer(id="e1", name="Иванов", mode="car")
    clone = Engineer(id="e1-clone", name="Иванов 2", mode="car")
    review = Order(id="shared", point=None)
    store = MemoryStore(
        days={"day": (own,), "other": (Engineer(id="e9", name="Петров", mode="car"),)},
        shared=(review,),
        layers={"p1": (Put(clone),)},
    )
    plan = Plan(id="p1", day_id="day", version=1, routes={}, params=VariantParams())

    with_plan = view_of(registry(), store, plan)
    without_plan = view_of(registry(), store)

    assert tuple(with_plan.all(Engineer)) == (own, clone)
    assert with_plan.get(Engineer, "e1-clone") == clone
    assert with_plan.get(Order, "shared") == review
    assert tuple(without_plan.all(Engineer)) == (own,)
    assert without_plan.get(Engineer, "e9") is None


def test_provided_follows_the_capability_graph():
    view = view_of(registry(provides={"parking": ("arrival:car",)}))

    assert view.provided("arrival:car") is True
    assert view.provided("arrival:foot") is False


def test_start_point_takes_the_first_answer_in_config_order_with_the_answering_plugin_settings():
    def silent(engineer, view):
        return None

    def home(engineer, view):
        return StartPoint(point=Point(lat=55.7, lon=37.6), ready_at=view.settings["ready_at"])

    def office(engineer, view):
        return StartPoint(point=Point(lat=0, lon=0))

    built = registry(
        contribution("silent", "start-point", silent),
        contribution("home", "start-point", home),
        contribution("office", "start-point", office),
        settings={"home": {"ready_at": 540}},
    )

    answer = view_of(built).start_point(Engineer(id="e1", name="Иванов", mode="car"))

    assert answer == StartPoint(point=Point(lat=55.7, lon=37.6), ready_at=540)


def test_duration_takes_the_first_answer_in_config_order():
    built = registry(
        contribution("norms", "duration", lambda order, view: None),
        contribution("types", "duration", lambda order, view: 45),
        contribution("flat", "duration", lambda order, view: 30),
    )

    assert view_of(built).duration(Order(id="o1", point=None)) == 45
    assert view_of(registry()).duration(Order(id="o1", point=None)) is None


class NormArgs(BaseModel):
    order_id: str


class Norm(BaseModel):
    order: str
    minutes: int


class Seen(BaseModel):
    seen: list[str]


class Ratings(BaseModel):
    ratings: dict[str, list[int]]


class Nothing(BaseModel):
    pass


def norm_query(handler, version=1):
    return Query(handler, NormArgs, Norm, version)


def test_query_asks_the_first_provider_of_the_capability_that_has_the_query():
    def norm(args, view):
        return {"order": args["order_id"], "minutes": view.settings["minutes"]}

    built = registry(
        contribution("stranger", "queries", norm_query(lambda args, view: pytest.fail("not a provider")), key="norm"),
        contribution("norms-a", "queries", norm_query(lambda args, view: pytest.fail("other query")), key="list"),
        contribution("norms-b", "queries", norm_query(norm), key="norm"),
        provides={"stranger": (), "norms-a": ("normatives",), "norms-b": ("normatives",)},
        settings={"norms-b": {"minutes": 50}},
    )
    view = view_of(built)

    assert view.query("normatives", "norm", {"order_id": "o1"}) == {"order": "o1", "minutes": 50}
    assert view.query("normatives", "missing", {}) is None
    assert view.query("reviews", "norm", {}) is None


def test_query_hands_copies_between_the_two_plugins():
    kept = {"ratings": {"e1": [5, 4]}}

    def ratings(args, view):
        args["seen"].append("provider")
        return kept

    built = registry(
        contribution("rating", "queries", Query(ratings, Seen, Ratings), key="all"), provides={"rating": ("rating",)}
    )
    args = {"seen": []}

    answer = view_of(built).query("rating", "all", args)
    answer["ratings"]["e1"].append(1)

    assert args == {"seen": []}
    assert kept == {"ratings": {"e1": [5, 4]}}


def test_query_accepts_a_keyed_capability_for_a_name_without_key():
    trip = Query(lambda args, view: {}, Nothing, Nothing)
    built = registry(
        contribution("transit", "queries", trip, key="trip"), provides={"transit": ("travel-time:public",)}
    )

    assert view_of(built).query("travel-time", "trip", {}) == {}
    assert view_of(built).query("travel-time:public", "trip", {}) == {}
    assert view_of(built).query("travel-time:car", "trip", {}) is None


def test_query_between_plugins_checks_both_sides_against_the_declared_models():
    built = registry(
        contribution("norms", "queries", norm_query(lambda args, view: {"order": args["order_id"]}), key="norm"),
        provides={"norms": ("normatives",)},
    )
    view = view_of(built)

    with pytest.raises(ValueError) as wrong_args:
        view.query("normatives", "norm", {"order": "o1"})
    with pytest.raises(ValueError) as wrong_answer:
        view.query("normatives", "norm", {"order_id": "o1"})

    assert wrong_args.value.args[0] == message(KERNEL, "query.args", query="norms.norm")
    assert wrong_answer.value.args[0] == message(KERNEL, "query.answer", query="norms.norm")


class Later(BaseModel):
    minutes: int


def test_query_hands_the_handler_the_checked_arguments():
    built = registry(
        contribution("clock", "queries", Query(lambda args, view: args["minutes"] + 1, Later, int), key="later"),
        provides={"clock": ("clock",)},
    )

    assert view_of(built).query("clock", "later", {"minutes": "600"}) == 601


def test_query_skips_an_undeclared_handler_and_another_version():
    built = registry(
        contribution("plain", "queries", lambda args, view: {"order": "o1", "minutes": 1}, key="norm"),
        contribution("old", "queries", norm_query(lambda args, view: {"order": "o1", "minutes": 2}), key="norm"),
        contribution("new", "queries", norm_query(lambda args, view: {"order": "o1", "minutes": 3}, 2), key="norm"),
        provides={"plain": ("normatives",), "old": ("normatives",), "new": ("normatives",)},
    )
    view = view_of(built)

    assert view.query("normatives", "norm", {"order_id": "o1"})["minutes"] == 2
    assert view.query("normatives", "norm", {"order_id": "o1"}, version=2)["minutes"] == 3
    assert view.query("normatives", "norm", {"order_id": "o1"}, version=3) is None


def engineers_instance(view) -> Assembled:
    seen = ",".join(engineer.id for engineer in view.all(Engineer))
    search = Search(time_limit_s=view.kernel.time_limit_s, no_improve_s=1, seed=0)
    instance = Instance(id=seen, travel={}, orders=(), routes=(), search=search)
    return Assembled(instance=instance, nodes=Nodes(points=(), order_node={}, start_node={}, travel={}))


def test_evaluate_assembles_a_draft_copy_and_validates_against_the_day(monkeypatch):
    calls = {}
    previous = Evaluation(routes={}, unassigned=("cached",))

    def assemble(registry, view, scope, engine_id=None):
        calls["assemble"] = (registry, engine_id)
        return engineers_instance(view)

    def evaluate(routes, instance, nodes, state, only=None, previous=None):
        calls["evaluate"] = (routes, instance.id, state, only, previous)
        return Evaluation(routes={})

    def with_plugins(evaluation, registry, scope):
        clone = scope("checker").get(Engineer, "e2")
        return replace(evaluation, unassigned=(clone.id,))

    monkeypatch.setattr(assembly, "assemble", assemble)
    monkeypatch.setattr(validator, "evaluate", evaluate)
    monkeypatch.setattr(validator, "with_plugins", with_plugins)
    plan = Plan(id="p1", day_id="day", version=3, routes={}, params=VariantParams())
    own = Engineer(id="e1", name="Иванов", mode="car")
    store = MemoryStore(days={"day": (own,)}, evaluations={("p1", 3): previous})
    view = view_of(registry(), store, plan)
    clone = Engineer(id="e2", name="Иванов 2", mode="car")

    result = view.evaluate({"e1": ["o1"], "e2": ["o2"]}, [Put(clone)], only=["e2"])

    assert result == Evaluation(routes={}, unassigned=("e2",))
    assert calls["assemble"] == (view.registry, None)
    assert calls["evaluate"] == ({"e1": ["o1"], "e2": ["o2"]}, "e1,e2", view.day, ["e2"], previous)
    assert view.get(Engineer, "e2") is None


def test_instance_assembles_without_an_engine(monkeypatch):
    engines = []

    def assemble(registry, view, scope, engine_id=None):
        engines.append(engine_id)
        return engineers_instance(view)

    monkeypatch.setattr(assembly, "assemble", assemble)
    store = MemoryStore(days={"day": (Engineer(id="e1", name="Иванов", mode="car"),)})

    assert view_of(registry(), store).instance().id == "e1"
    assert engines == [None]


def test_instance_raises_the_assembly_refusal(monkeypatch):
    refusal = message(KERNEL, "tier.unknown", tiers="cover")
    monkeypatch.setattr(assembly, "assemble", lambda registry, view, scope, engine_id=None: refusal)

    with pytest.raises(ValueError) as raised:
        view_of(registry()).instance()

    assert raised.value.args[0] == refusal


@dataclass(frozen=True)
class FixedTravel:
    """Поставщик travel-time с заданной матрицей и линиями."""

    matrix_answer: TravelMatrix | None = None
    lines: tuple[Any, ...] | None = None

    def matrix(self, points, view):
        return self.matrix_answer

    def path(self, points, view):
        return self.lines


@dataclass(frozen=True)
class FixedArrival:
    """Поставщик arrival: минуты у точек заявок и исход sample."""

    arrive_min: int = 0
    leave_min: int = 0
    outcome: Arrival = Arrival()

    def expected(self, points, orders, view):
        return tuple(Arrival(self.arrive_min, self.leave_min) if order else Arrival() for order in orders)

    def sample(self, point, at, seed, view):
        return self.outcome


THREE = (Point(lat=55.70, lon=37.60), Point(lat=55.71, lon=37.61), Point(lat=55.71, lon=37.61))
CAR = TravelMatrix(
    time_min=((0, 10, 20), (10, 0, 5), (20, 5, 0)),
    distance_m=((0, 1000, 2000), (1000, 0, 0), (2000, 0, 0)),
)


def test_travel_adds_arrival_minutes_only_between_distinct_distant_points():
    built = registry(
        contribution("walk", "travel-time", FixedTravel(TravelMatrix(time_min=(), distance_m=())), key="foot"),
        contribution("roads", "travel-time", FixedTravel(CAR), key="car"),
        contribution("parking", "arrival", FixedArrival(arrive_min=3, leave_min=2), key="car"),
        contribution("lift", "arrival", FixedArrival(arrive_min=1), key="car"),
        contribution("stairs", "arrival", FixedArrival(arrive_min=100), key="foot"),
    )

    matrix = view_of(built).travel("car", THREE, [None, "o1", "o2"])

    assert matrix == TravelMatrix(time_min=((0, 14, 24), (12, 0, 5), (22, 5, 0)), distance_m=CAR.distance_m)
    assert view_of(built).travel("bike", THREE) is None


def test_path_fills_silent_legs_with_straight_lines():
    road = ((55.70, 37.60), (55.705, 37.62), (55.71, 37.61))
    built = registry(
        contribution("quiet", "travel-time", FixedTravel(), key="car"),
        contribution("roads", "travel-time", FixedTravel(lines=(road, None)), key="car"),
    )

    lines = view_of(built).path("car", THREE)
    straight = view_of(registry()).path("car", THREE[:2])

    assert lines == (road, ((55.71, 37.61), (55.71, 37.61)))
    assert straight == (((55.70, 37.60), (55.71, 37.61)),)


def test_arrival_sums_sampled_minutes_and_keeps_the_first_parking():
    spot, tried, other = THREE
    built = registry(
        contribution("parking", "arrival", FixedArrival(outcome=Arrival(4, 1, park=spot, tried=(tried,))), key="car"),
        contribution("lift", "arrival", FixedArrival(outcome=Arrival(2, park=other)), key="car"),
        contribution("stairs", "arrival", FixedArrival(outcome=Arrival(100)), key="foot"),
    )

    assert view_of(built).arrival("car", spot, 600, 7) == Arrival(6, 1, park=spot, tried=(tried,))
    assert view_of(registry()).arrival("car", spot, 600, 7) == Arrival()


def test_replan_runs_the_day_calculation_on_a_copy(monkeypatch):
    calls = []
    blocked = Block(message(KERNEL, "cancelled"))

    def replan(view, events, changes=(), time_limit_s=None):
        calls.append((view, tuple(events), tuple(changes), time_limit_s))
        return blocked

    monkeypatch.setattr(day, "replan", replan)
    view = view_of(registry())
    event = Event(id="ev1", at=600, kind="order-cancelled", data={"order_id": "o1"})
    clone = Put(Engineer(id="e2", name="Иванов 2", mode="car"))

    assert view.replan([event], [clone], time_limit_s=3) == blocked
    assert calls == [(view, (event,), (clone,), 3)]


def test_explain_joins_every_plugin_in_config_order_with_its_own_view():
    def coverage(evaluation, view):
        return [Explanation(message(view.settings["ns"], "missed"), order_id=order) for order in evaluation.unassigned]

    def distance(evaluation, view):
        return (Explanation(message(view.settings["ns"], "km"), engineer_id=engineer) for engineer in evaluation.routes)

    built = registry(
        contribution("coverage", "explanations", coverage),
        contribution("distance", "explanations", distance),
        settings={"coverage": {"ns": "coverage"}, "distance": {"ns": "distance"}},
    )
    evaluation = Evaluation(routes={"e1": Route(engineer_id="e1")}, unassigned=("o1",))

    lines = view_of(built).explain(evaluation)

    assert lines == (
        Explanation(message("coverage", "missed"), order_id="o1"),
        Explanation(message("distance", "km"), engineer_id="e1"),
    )


def test_explain_hands_the_evaluation_read_only():
    def meddler(evaluation, view):
        evaluation.routes.pop("e1")
        return ()

    built = registry(contribution("meddler", "explanations", meddler))
    routes = {"e1": Route(engineer_id="e1")}

    with pytest.raises((TypeError, AttributeError)):
        view_of(built).explain(Evaluation(routes=routes))

    assert routes == {"e1": Route(engineer_id="e1")}


def test_actual_builds_the_fact_schedule_up_to_the_day_second(monkeypatch):
    fact = StatusFact(engineer_id="e1", order_id="o1", status="departed", at_s=30_000)
    calls = []

    def actual_routes(records, until_s):
        calls.append((tuple(records.all(StatusFact)), until_s))
        return {"e1": Route(engineer_id="e1")}

    monkeypatch.setattr(stores, "actual_routes", actual_routes)
    view = replace(view_of(registry(), MemoryStore(days={"day": (fact,)})), day=empty_day(at=540))

    routes = view.actual()

    assert routes == {"e1": Route(engineer_id="e1")}
    assert calls == [((fact,), 540 * 60)]
    with pytest.raises(TypeError):
        routes["e2"] = Route(engineer_id="e2")


DICTIONARIES = {
    "ru": {"kernel": {"engine.failed": "Движок {engine} не ответил"}, "home": {"start": "Выезд в {at, time, short}"}},
    "en": {"kernel": {"engine.failed": "Engine {engine} did not answer"}, "home": {"team": "Team: {names}"}},
}


def test_text_translates_in_the_caller_language(monkeypatch):
    monkeypatch.setattr(loader, "dictionaries", lambda registry, lang: DICTIONARIES[lang])
    view = view_of(registry())
    english = replace(view, lang="en")

    assert view.text(message(KERNEL, "engine.failed", engine="rust")) == "Движок rust не ответил"
    assert english.text(message(KERNEL, "engine.failed", engine="rust")) == "Engine rust did not answer"
    assert view.text(message("home", "start", at=545)) == "Выезд в 09:05"
    assert english.text(message("home", "team", names=("Иванов", "Петров"))) == "Team: Иванов, Петров"
    assert english.text(message("home", "start", at=545)) == "home.start"


def test_text_picks_the_select_and_plural_branch(monkeypatch):
    words = {
        "limit": "Много {limit, select, routes {инженеров} other {{limit}}}: {value}",
        "count": "{count, plural, =0 {нет заявок} one {# заявка} other {# заявок}}",
    }
    monkeypatch.setattr(loader, "dictionaries", lambda registry, lang: {"kernel": words})
    view = view_of(registry())

    assert view.text(message(KERNEL, "limit", limit="routes", value=12)) == "Много инженеров: 12"
    assert view.text(message(KERNEL, "limit", limit="zones", value=3)) == "Много zones: 3"
    assert view.text(message(KERNEL, "count", count=0)) == "нет заявок"
    assert view.text(message(KERNEL, "count", count=7)) == "7 заявок"


def test_note_reaches_the_current_calculation_only():
    notes = []
    note = message("parking", "fallback")
    view = view_of(registry())

    view.note(note)
    replace(view, on_note=notes.append).scoped("parking").note(note)

    assert notes == [note]


def test_report_reaches_the_running_operation_only():
    reports = []
    step = message("import", "rows", count=10)
    view = view_of(registry())

    view.report(0.1)
    replace(view, on_report=lambda fraction, text: reports.append((fraction, text))).report(0.5, step)

    assert reports == [(0.5, step)]


def test_a_plugin_sees_only_the_view_protocol_and_a_copy_of_the_plan():
    params = VariantParams(settings={"b": {"x": 1}})
    stored = Plan(id="p1", day_id="d1", version=1, routes={"e1": ("o1",)}, params=params)
    seen = []

    def first(order, view):
        view.plan.params.settings["b"]["x"] = 999
        seen.append([hasattr(view, name) for name in ("store", "registry", "params", "scoped")])

    def second(order, view):
        return view.plan.params.settings["b"]["x"]

    built = registry(contribution("a", "duration", first), contribution("b", "duration", second))
    view = open_view(runtime(built=built), ACTOR, empty_day(), stored.params, stored)

    assert view.duration(Order(id="o1", point=None)) == 1
    assert seen == [[False, False, False, False]] and stored.params.settings == {"b": {"x": 1}}
