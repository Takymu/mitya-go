import threading
import time
from dataclasses import dataclass, field, replace
from types import MappingProxyType

import pytest
from planner.kernel import KERNEL
from planner.kernel.api import Moment, Nodes, Outcome
from planner.kernel.changes import Actor, Block, Entry, Put
from planner.kernel.evaluation import Evaluation
from planner.kernel.manifest import Manifest, PluginStatus
from planner.kernel.messages import message
from planner.kernel.records import (
    Day,
    DayState,
    Engineer,
    EngineerState,
    Event,
    Order,
    Plan,
    Point,
    PositionFact,
    Route,
    StatusFact,
    Visit,
)
from planner.kernel.runtime import assembly, day, loader, store, validator
from planner.kernel.runtime.assembly import Assembled
from planner.kernel.runtime.loader import Contribution, Registry
from planner.kernel.runtime.view import Runtime, RuntimeView
from planner.kernel.settings import KernelSettings, Layer, VariantParams
from planner.kernel.vocabulary import Instance, OrderSpec, RouteSpec, Search, Solution, Supports, solution_problem

KERNEL_ACTOR = Actor(kind="kernel", id="test")
NOW = "2026-10-19T08:00:00+03:00"


class MemoryRecords:
    def __init__(self, data):
        self.data = data

    def get(self, kind, id):
        return self.data.get((kind, id))

    def all(self, kind):
        return tuple(record for record in self.data.values() if isinstance(record, kind))


def applied(data, changes):
    result = dict(data)
    for change in changes:
        if isinstance(change, Put):
            result[(type(change.record), change.record.id)] = change.record
        else:
            result.pop((change.kind, change.id), None)
    return result


class MemoryStore:
    def __init__(self, *records):
        self.data = applied({}, [Put(record) for record in records])
        self.entries = []
        self.layers = {}
        self.evaluations = {}
        self.lock = threading.RLock()

    def transaction(self):
        return self.lock

    def days(self):
        return MemoryRecords(self.data).all(Day)

    def records(self, day_id, plan_id=None, basis=None, changes=()):
        return MemoryRecords(applied(self.data, (*self.layers.get(plan_id, ()), *changes)))

    def journal(self, day_id, since=0):
        return tuple(entry for entry in self.entries if entry.seq > since)

    def apply(self, day_id, actor, action, changes, at, cause=None, request_id=None, layers=None):
        self.data = applied(self.data, changes)
        entry = Entry(
            len(self.entries) + 1, day_id, actor, action, tuple(changes), (), at, cause, request_id,
            layers=dict(layers or {}),
        )
        self.entries.append(entry)
        return entry

    def layer(self, plan_id):
        return self.layers.get(plan_id, ())

    def set_layer(self, plan_id, changes):
        self.layers[plan_id] = tuple(changes)

    def cached(self, plan_id, version):
        return self.evaluations.get((plan_id, version))

    def cache(self, plan_id, version, evaluation):
        self.evaluations[(plan_id, version)] = evaluation

    def save(self):
        pass


def contribution(plugin_id, point, value, key=""):
    return Contribution(plugin_id, point, key, f"{plugin_id}.{key}" if key else plugin_id, value)


def registry(points=(), hooks=(), supports=None):
    grouped = {}
    for item in points:
        grouped[item.point] = (*grouped.get(item.point, ()), item)
    hooked = {}
    for item in hooks:
        hooked[item.point] = (*hooked.get(item.point, ()), item)
    return Registry((), {}, grouped, hooked, {}, supports or {}, {}, {})


@dataclass(frozen=True)
class StubView(RuntimeView):
    def scoped(self, plugin_id):
        return replace(self, plugin_id=plugin_id)

    def get(self, kind, id):
        return self.store.records(self.day.day_id, None, None, self.changes).get(kind, id)

    def all(self, kind):
        return self.store.records(self.day.day_id, None, None, self.changes).all(kind)

    def evaluate(self, routes, changes=(), only=None):
        placed = {order_id for orders in routes.values() for order_id in orders}
        return Evaluation(routes={}, unassigned=tuple(order for order in self.day.pool if order not in placed))


def stub_view(store=None, reg=None, state=None, **fields):
    given = {"params": VariantParams(), "settings": {}, "kernel": KernelSettings(), "now": NOW, **fields}
    return StubView(
        registry=reg or registry(), store=store or MemoryStore(), actor=KERNEL_ACTOR, day=state or MORNING, **given
    )


@pytest.fixture(autouse=True)
def loader_rules(monkeypatch):
    def collect(reg, point, scope, ask, key=None):
        found = reg.points.get(point, ())
        return tuple(
            (item.plugin_id, ask(item.value, scope(item.plugin_id))) for item in found if key is None or item.key == key
        )

    def first(reg, point, scope, ask, key=None):
        return next((answer for _, answer in collect(reg, point, scope, ask, key) if answer is not None), None)

    monkeypatch.setattr(loader, "collect", collect)
    monkeypatch.setattr(loader, "first", first)


MORNING = DayState(
    day_id="d1",
    at=600,
    basis=0,
    pool=("o1", "o2"),
    engineers=MappingProxyType({"e1": EngineerState("e1", free_at=480), "e2": EngineerState("e2", free_at=600)}),
    at_s=36000,
)


def event(kind, at=540, **data):
    return Event(id=f"{kind}-{at}", at=at, kind=kind, data=data)


def test_events_change_the_pool_and_engineer_availability():
    events = (
        event("order-added", order_id="o3"),
        event("order-cancelled", order_id="o1"),
        event("order-postponed", order_id="o2", until=900),
        event("engineer-unavailable", engineer_id="e2"),
        event("engineer-delayed", engineer_id="e1", minutes=90),
    )

    state = day.apply_events(MORNING, events)

    assert state.pool == ("o3",)
    assert state.engineers["e1"].free_at == 630
    assert state.engineers["e2"].closed
    assert MORNING.pool == ("o1", "o2") and not MORNING.engineers["e2"].closed


@pytest.mark.parametrize(("minute", "pool"), [(600, ("o1",)), (840, ("o1", "o2")), (900, ("o1", "o2"))])
def test_a_stored_order_enters_the_pool_only_when_its_arrival_is_due(minute, pool):
    arrival = event("order-added", at=840, order_id="o2")
    state = replace(MORNING, at=minute, at_s=minute * 60)

    assert day.apply_events(state, (arrival,)).pool == pool


def test_an_arrival_does_not_restore_a_finished_or_later_cancelled_order():
    arrival = event("order-added", at=540, order_id="o2")
    cancelled = event("order-cancelled", at=560, order_id="o2")
    engineer = replace(MORNING.engineers["e1"], done=(Visit("o2", 480, 500, 500, 530, frozen=True),))
    state = replace(MORNING, pool=("o1",), engineers={"e1": engineer})

    assert day.apply_events(state, (arrival,)).pool == ("o1",)
    assert day.apply_events(MORNING, (cancelled, arrival)).pool == ("o1",)


def hook(plugin_id, name, answer):
    return contribution(plugin_id, name, lambda moment, view: answer(moment, view) if callable(answer) else answer)


def test_before_hooks_answer_changes_in_config_order_until_a_block():
    stop = Block(message("guard", "stop"))
    order = Order(id="o9", point=None)
    reg = registry(
        hooks=(
            hook("first", "before:event", [Put(order)]),
            hook("quiet", "before:event", None),
            hook("guard", "before:event", stop),
            hook("late", "before:event", lambda moment, view: pytest.fail("ran after a block")),
        )
    )
    view = stub_view(reg=reg)

    assert day.run_hooks(view, "before:event", Moment("before:event")) == stop
    assert day.run_hooks(
        replace(view, registry=registry(hooks=reg.hooks["before:event"][:2])), "before:event", Moment("before:event")
    ) == (("first", (Put(order),)),)


@dataclass(frozen=True)
class Badge:
    id: str


def test_a_hook_change_to_a_record_it_does_not_own_is_refused():
    reg = registry(hooks=(hook("thief", "before:event", [Put(Badge(id="b1"))]),))

    answer = day.run_hooks(stub_view(reg=reg), "before:event", Moment("before:event"))

    assert answer == Block(message(KERNEL, "change.foreign", plugin="thief", kind="Badge", id="b1"))


def test_a_block_from_an_after_hook_is_a_plugin_error():
    reg = registry(hooks=(hook("bad", "after:event", Block(message("bad", "no"))),))

    with pytest.raises(RuntimeError) as error:
        day.run_hooks(stub_view(reg=reg), "after:event", Moment("after:event"))

    assert error.value.args[0].key == "kernel.hook.after-block"


def test_events_go_to_the_journal_and_after_event_changes_stay_drafts():
    crew = Engineer(id="e9", name="Crew", mode="car")
    sent = event("p22.emergency", order_id="o1")
    added = event("order-added", order_id="o3")
    seen = []
    reg = registry(hooks=(hook("p22", "after:event", lambda moment, view: seen.append(moment.event) or [Put(crew)]),))
    store = MemoryStore()

    entry, drafted = day.take_events(stub_view(store=store, reg=reg), (added, sent))

    assert entry.changes == (Put(added), Put(sent)) and entry.actor == KERNEL_ACTOR
    assert seen == [added, sent]
    assert drafted == (Put(crew), Put(crew))
    assert store.entries == [entry]


def test_bad_event_data_or_a_before_hook_block_writes_nothing():
    stop = Block(message("guard", "stop"))
    store = MemoryStore()
    guarded = stub_view(store=store, reg=registry(hooks=(hook("guard", "before:event", stop),)))

    bad = day.take_events(stub_view(store=store), (event("order-postponed", order_id="o1", until=2000),))

    assert bad.reason.key == "kernel.event.data"
    assert day.take_events(guarded, (event("order-cancelled", order_id="o1"),)) == stop
    assert store.entries == []


NODES = Nodes(points=(), order_node={}, start_node={}, travel={})


def instance_for(view, engine_id=""):
    return Instance(
        id=f"i-{engine_id}",
        travel={},
        orders=tuple(OrderSpec(id=order_id, node=0, service_min=10) for order_id in view.day.pool),
        routes=tuple(
            RouteSpec(id=key, mode="car", start_node=0) for key, state in view.day.engineers.items() if not state.closed
        ),
        search=Search(time_limit_s=view.kernel.time_limit_s, no_improve_s=1, seed=0),
    )


@dataclass
class StubEngine:
    routes: dict = field(default_factory=lambda: {"e1": ("o1", "o2")})
    failure: Exception | None = None
    calls: list = field(default_factory=list)

    def solve(self, instance, progress, view):
        self.calls.append((instance, view))
        if self.failure is not None:
            raise self.failure
        progress(Solution(instance_id="other", routes={}))
        answer = Solution(instance_id=instance.id, routes=self.routes)
        progress(answer)
        return answer


def engines(**by_id):
    return tuple(contribution(engine_id, "engine", engine) for engine_id, engine in by_id.items())


@pytest.fixture
def assembly_fakes(monkeypatch):
    assembled = []

    def assemble(reg, view, scope, engine_id=None):
        assembled.append((engine_id, view.supports))
        refused = view.settings.get("refuse", {}).get(engine_id)
        return refused or Assembled(instance_for(view, engine_id), NODES, (message("kernel", "engine.dropped"),))

    monkeypatch.setattr(assembly, "assemble", assemble)
    monkeypatch.setattr(
        assembly, "engine_order", lambda reg, kernel: tuple(item.plugin_id for item in reg.points["engine"])
    )
    monkeypatch.setattr(
        validator, "admit", lambda solution, instance: solution_problem(solution, instance) or solution.routes
    )
    return assembled


def test_solve_falls_back_to_the_next_engine_and_assembles_again(assembly_fakes):
    broken = StubEngine(failure=RuntimeError("boom"))
    good = StubEngine()
    progress = []
    view = stub_view(reg=registry(points=engines(broken=broken, good=good)))

    solved = day.solve(view, progress.append)

    assert solved.engine_id == "good" and solved.solution.routes == {"e1": ("o1", "o2")}
    assert [engine_id for engine_id, _ in assembly_fakes] == ["broken", "good"]
    assert [note.key for note in solved.notes] == [
        "kernel.engine.failed",
        "kernel.engine.fallback",
        "kernel.engine.dropped",
    ]
    assert solved.notes[1].params == {"engine": "broken", "next": "good"}
    assert progress == [solved.solution]
    assert good.calls[0][1].plugin_id == "good"


def test_solve_notes_the_engine_that_runs_when_the_chosen_engine_is_off(assembly_fakes):
    good = StubEngine()
    off = engine_status("off", "1.0.0").model_copy(
        update={"enabled": False, "reasons": (message("kernel", "plugin.missing", plugin="off"),)}
    )
    reg = replace(registry(points=engines(good=good)), statuses={"off": off})
    view = stub_view(reg=reg, kernel=KernelSettings(engine="off"))

    solved = day.solve(view)

    assert solved.engine_id == "good"
    assert solved.notes[0] == message("kernel", "engine.unavailable", engine="off", next="good")


def test_solve_rejects_a_wrong_answer_and_blocks_when_no_engine_fits(assembly_fakes):
    wrong = StubEngine(routes={"ghost": ("o1",)})
    failing = StubEngine(failure=RuntimeError(message("engine-x", "binary.missing")))
    view = stub_view(reg=registry(points=engines(wrong=wrong, failing=failing)))

    assert day.solve(view) == Block(message("kernel", "engine.none"))


def test_solve_reports_tier_overflow_when_no_engine_takes_the_costs(assembly_fakes):
    overflow = message("kernel", "tier.overflow", engine="a")
    view = replace(stub_view(reg=registry(points=engines(a=StubEngine()))), settings={"refuse": {"a": overflow}})

    assert day.solve(view) == Block(overflow)


def engine_status(engine_id, version):
    manifest = Manifest(
        id=engine_id, version=version, contract="1.0", provides=("engine",), supports=Supports(features=frozenset())
    )
    return PluginStatus(manifest=manifest, enabled=True)


def test_without_strategies_one_attempt_takes_the_whole_budget(assembly_fakes):
    engine = StubEngine()
    reg = replace(registry(points=engines(good=engine)), statuses={"good": engine_status("good", "1.2.0")})
    view = stub_view(reg=reg, kernel=KernelSettings(time_limit_s=30, tiers=("main", "km")), plan=None)

    outcome = day.run_strategy(view, day.make_attempt(view, time.monotonic() + 30))

    assert engine.calls[0][0].search.time_limit_s == 30
    assert outcome.plan.routes == {"e1": ("o1", "o2")} and outcome.solution.routes == outcome.plan.routes
    assert outcome.plan.tiers == ("main", "km") and outcome.plan.engine == "good@1.2.0"
    assert (outcome.plan.planned_from, outcome.plan.basis, outcome.plan.day_id) == (600, 0, "d1")
    assert outcome.evaluation.unassigned == () and outcome.changes == ()


def test_a_strategy_runs_attempts_within_the_budget_and_its_changes_reach_assembly(assembly_fakes):
    clone = Engineer(id="clone-1", name="Clone", mode="car")
    seen = []

    def strategy(attempt, view):
        first = attempt([Put(clone)], time_limit_s=500)
        seen.append(first)
        return attempt([Put(clone)], initial={"e1": ("o2",)}, time_limit_s=5)

    engine = StubEngine()
    reg = registry(points=(*engines(good=engine), contribution("p14", "strategy", strategy)))
    view = stub_view(reg=reg, kernel=KernelSettings(time_limit_s=20))

    outcome = day.run_strategy(view, day.make_attempt(view, time.monotonic() + 20))

    assert [call[0].search.time_limit_s for call in engine.calls] == [20, 5]
    assert outcome.changes == (Put(clone),) and seen[0].changes == (Put(clone),)
    assert all(call[1].get(Engineer, "clone-1") == clone for call in engine.calls)


def test_an_attempt_after_cancel_or_past_the_deadline_is_blocked(assembly_fakes):
    cancel = threading.Event()
    cancel.set()
    view = stub_view(reg=registry(points=engines(good=StubEngine())), cancel=cancel)

    assert day.make_attempt(view, time.monotonic() + 20)() == Block(message("kernel", "cancelled"))
    assert day.make_attempt(stub_view(), time.monotonic() - 1)().reason.key == "kernel.budget.spent"


PLANNED = Evaluation(routes={"e1": Route("e1")})


def plan(plan_id="p1", status="draft", **fields):
    return Plan(
        id=plan_id, day_id="d1", version=1, routes={"e1": ("o1",)}, params=VariantParams(), status=status, **fields
    )


@pytest.fixture
def opened(monkeypatch):
    states = []

    def day_state(records, planned, at_s, basis):
        states.append(planned)
        engineers = {item.id: EngineerState(item.id, free_at=at_s // 60) for item in records.all(Engineer)}
        pool = tuple(item.id for item in records.all(Order))
        return DayState("d1", at_s // 60, basis, pool, MappingProxyType(engineers), at_s)

    def open_view(runtime, actor, state, params, base=None):
        kernel = KernelSettings(**params.settings.get("kernel", {}))
        return StubView(
            registry=runtime.registry(params.plugins),
            store=runtime.store,
            actor=actor,
            day=state,
            params=params,
            settings={},
            kernel=kernel,
            now=runtime.clock(),
            plan=base,
        )

    monkeypatch.setattr(store, "day_state", day_state)
    monkeypatch.setattr(day, "open_view", open_view)
    return states


def runtime_with(*records, reg=None):
    return Runtime(
        store=MemoryStore(Day(id="d1", date="2026-10-19"), *records),
        registry=lambda plugins: reg or registry(),
        deployer=Layer(name="deployer"),
        clock=lambda: NOW,
    )


def test_state_at_uses_the_selected_plan_schedule_and_the_day_events(opened):
    runtime = runtime_with(
        Order("o1", None),
        Order("o2", None),
        Engineer("e1", "E", "car"),
        plan(status="selected"),
        plan("p0"),
        event("order-cancelled", at=540, order_id="o2"),
        event("engineer-unavailable", at=700, engineer_id="e1"),
    )
    runtime.store.apply("d1", KERNEL_ACTOR, "kernel.test", (), NOW)
    runtime.store.cache("p1", 1, PLANNED)

    state = day.state_at(runtime, "d1", 36000)

    assert opened == [PLANNED.routes]
    assert (state.at, state.basis, state.pool) == (600, 1, ("o1",))
    assert not state.engineers["e1"].closed


def test_state_at_asks_the_validator_when_the_schedule_is_not_cached(opened):
    runtime = runtime_with(Order("o1", None), plan(status="selected"))

    day.state_at(runtime, "d1", 36000)

    assert runtime.store.cached("p1", 1).unassigned == ()
    assert opened[-1] == {}


def engine_runtime(engine, *records):
    reg = registry(points=engines(good=engine))
    return runtime_with(Order("o1", None), Order("o2", None), Engineer("e1", "E", "car"), *records, reg=reg)


def test_compute_takes_the_events_and_plans_on_the_state_after_them(opened, assembly_fakes):
    engine = StubEngine(routes={"e1": ("o1",)})
    runtime = engine_runtime(engine)
    cancelled = event("order-cancelled", at=540, order_id="o2")
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams(), events=(cancelled,))

    outcome = day.compute(runtime, request)

    instance, engine_view = engine.calls[0]
    assert [order.id for order in instance.orders] == ["o1"]
    assert engine_view.events == (cancelled,) and engine_view.replanning and engine_view.day.at == 540
    assert runtime.store.entries == []
    assert Put(cancelled) in outcome.changes
    assert outcome.plan.routes == {"e1": ("o1",)} and outcome.plan.planned_from == 540
    assert MemoryRecords(runtime.store.data).all(Plan) == ()


def test_compute_from_a_missing_base_plan_is_blocked(opened, assembly_fakes):
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams(), base_id="nope")

    assert day.compute(engine_runtime(StubEngine()), request) == Block(message("kernel", "plan.missing", plan="nope"))


def draft_outcome(changes=()):
    draft = plan("", notes=(message("kernel", "engine.dropped"),), tiers=("main", "km"), engine="good@1.0.0", basis=4)
    instance = Instance(id="i", travel={}, orders=(), routes=(), search=Search(time_limit_s=1, no_improve_s=1, seed=0))
    return Outcome(draft, instance, Solution(instance_id="i", routes={}), PLANNED, tuple(changes))


def test_commit_writes_a_new_plan_with_its_history_layer_and_schedule(opened):
    clone = Engineer(id="clone-1", name="Clone", mode="car")
    runtime = runtime_with(plan("base", status="selected"))
    sent = event("order-cancelled", order_id="o1")
    personal = VariantParams(plugins=("a",), settings={"a": {"x": 1}})
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=personal, events=(sent,), base_id="base")

    committed = day.commit(runtime, request, draft_outcome([Put(clone)]))

    assert committed.id not in ("", "base") and committed.group_id == committed.id
    assert (committed.parent_id, committed.events, committed.params, committed.status) == (
        "base",
        (sent.id,),
        personal,
        "draft",
    )
    assert (committed.tiers, committed.engine, committed.basis) == (("main", "km"), "good@1.0.0", 4)
    assert committed.notes == (message("kernel", "engine.dropped"),)
    assert runtime.store.entries[-1].changes == (Put(committed),)
    assert runtime.store.layer(committed.id) == (Put(clone),)
    assert runtime.store.cached(committed.id, committed.version) == PLANNED


def test_before_commit_hook_sees_the_committed_plan_id(opened):
    clone = Engineer(id="clone-1", name="Clone", mode="car")
    seen = []

    def note(moment, view):
        seen.append(moment.plan)
        return [Put(clone)]

    runtime = runtime_with(reg=registry(hooks=(hook("toy-id", "before:commit", note),)))
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams())

    committed = day.commit(runtime, request, draft_outcome())

    assert seen == [committed]
    assert runtime.store.layer(committed.id) == (Put(clone),)


def test_commit_notifies_prefetch_after_the_plan_and_schedule_are_saved(opened):
    seen = []

    def saved(runtime, plan):
        assert runtime.store.records(plan.day_id).get(Plan, plan.id) == plan
        assert runtime.store.cached(plan.id, plan.version) == PLANNED
        seen.append(plan)

    runtime = replace(runtime_with(), on_plan_commit=saved)
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams())

    committed = day.commit(runtime, request, draft_outcome())

    assert seen == [committed]


def test_a_before_commit_block_writes_nothing(opened):
    stop = Block(message("guard", "stop"))
    runtime = runtime_with(reg=registry(hooks=(hook("guard", "before:commit", stop),)))
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams(), group_id="g1")

    assert day.commit(runtime, request, draft_outcome()) == stop
    assert runtime.store.entries == [] and runtime.store.evaluations == {}


def test_select_marks_the_plan_and_moves_its_lineage_layers_into_the_day(opened):
    first = Engineer(id="clone-1", name="Clone", mode="car")
    second = Engineer(id="clone-2", name="Clone", mode="car")
    old, parent, chosen = plan("old", status="selected"), plan("parent"), plan("chosen", parent_id="parent")
    runtime = runtime_with(old, parent, chosen)
    runtime.store.set_layer("parent", (Put(first),))
    runtime.store.set_layer("chosen", (Put(second),))

    entry = day.select(runtime, KERNEL_ACTOR, "chosen")

    assert entry.changes == (
        Put(first),
        Put(second),
        Put(replace(old, status="draft")),
        Put(replace(chosen, status="selected")),
    )
    assert len(runtime.store.entries) == 1 and runtime.store.layer("chosen") == ()
    assert runtime.store.layer("parent") == ()
    assert MemoryRecords(runtime.store.data).get(Engineer, "clone-2") == second


def test_selecting_a_missing_plan_is_blocked(opened):
    assert day.select(runtime_with(), KERNEL_ACTOR, "nope") == Block(message("kernel", "plan.missing", plan="nope"))


@pytest.fixture
def checked(monkeypatch):
    problems = {}
    monkeypatch.setattr(loader, "locked_keys", lambda reg: {"a": frozenset({"secret"}), "kernel": frozenset({"tiers"})})
    monkeypatch.setattr(loader, "check_params", lambda reg, params: problems.get(params.plugins, ()))
    return problems


def settings_runtime():
    deployer = Layer(
        name="deployer",
        plugins=("a",),
        required=("guard",),
        settings={"a": {"x": 2, "secret": "s"}, "kernel": {"tiers": ["main", "km"]}},
    )
    asked = []
    reg = replace(registry(), settings={"a": {"x": 1, "y": 5, "secret": "s"}, "guard": {}})
    runtime = Runtime(MemoryStore(), lambda plugins: asked.append(plugins) or reg, deployer, lambda: NOW)
    return runtime, asked


def test_params_merge_defaults_deployer_and_given_layers_without_deployer_keys(checked):
    runtime, asked = settings_runtime()
    personal = Layer(name="personal", plugins=("a",), settings={"a": {"y": 7}, "kernel": {"time_limit_s": 40}})
    forged = Layer(name="deployer", plugins=(), settings={"a": {"x": 99}})

    params = day.params_for(runtime, (personal, forged))

    kernel = {
        key: value for key, value in KernelSettings(time_limit_s=40).model_dump(mode="json").items() if key != "tiers"
    }
    assert params == VariantParams(
        plugins=("a", "guard"), settings={"a": {"x": 2, "y": 7}, "guard": {}, "kernel": kernel}
    )
    assert asked == [("a", "guard")]


def test_params_that_fail_the_settings_check_are_blocked(checked):
    runtime, _ = settings_runtime()
    checked[("a", "guard")] = (message("kernel", "plugin.settings", plugin="a"),)

    assert day.params_for(runtime, ()) == Block(message("kernel", "plugin.settings", plugin="a"))


def test_variants_share_one_group_and_take_the_events_once(opened, assembly_fakes, checked):
    runtime = engine_runtime(StubEngine(routes={"e1": ("o1",)}))
    cancelled = event("order-cancelled", at=540, order_id="o2")
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams(), events=(cancelled,))
    fast, slow = VariantParams(settings={"kernel": {"time_limit_s": 5}}), VariantParams(settings={"kernel": {}})

    plans = day.variants(runtime, request, (fast, slow))

    assert [item.params for item in plans] == [fast, slow]
    assert len({item.group_id for item in plans}) == 1 and len({item.id for item in plans}) == 2
    assert [entry.action for entry in runtime.store.entries] == ["kernel.event", "kernel.commit", "kernel.commit"]


def test_a_variant_with_bad_params_blocks_before_any_calculation(opened, assembly_fakes, checked):
    runtime = engine_runtime(StubEngine())
    bad = VariantParams(plugins=("bad",))
    checked[("bad",)] = (message("kernel", "plugin.settings", plugin="bad"),)
    request = day.PlanRequest(day_id="d1", actor=KERNEL_ACTOR, params=VariantParams())

    assert day.variants(runtime, request, (VariantParams(), bad)) == Block(checked[("bad",)][0])
    assert runtime.store.entries == []


def test_replan_calculates_on_a_copy_at_the_first_event_without_writing(opened, assembly_fakes):
    engine = StubEngine(routes={"e1": ("o1",)})
    added, urgent = Order("o3", None), Order("o4", None)
    reg = registry(points=engines(good=engine), hooks=(hook("p22", "after:event", [Put(urgent)]),))
    store = MemoryStore(Order("o1", None), Order("o2", None), Engineer("e1", "E", "car"))
    before = dict(store.data)
    cancelled = event("order-cancelled", at=700, order_id="o2")

    outcome = day.replan(stub_view(store=store, reg=reg), (cancelled,), (Put(added),))

    instance, engine_view = engine.calls[0]
    assert [order.id for order in instance.orders] == ["o1", "o3", "o4"]
    assert engine_view.day.at == 700 and engine_view.events == (cancelled,) and engine_view.replanning
    assert outcome.plan.routes == {"e1": ("o1",)}
    assert store.entries == [] and store.data == before


def test_field_sources_write_their_facts_as_one_kernel_entry():
    first = PositionFact("e1", 36010, Point(55.7, 37.6), source="sim")
    second = StatusFact("e1", "o1", "departed", 36020, source="sim")
    asked = []

    def source(facts):
        return lambda since_s, until_s, view: asked.append((since_s, until_s)) or facts

    reg = registry(
        points=(
            contribution("sim", "field-sources", source([first]), "sim"),
            contribution("quiet", "field-sources", source([]), "off"),
            contribution("phone", "field-sources", source([second]), "phone"),
        )
    )
    store = MemoryStore()

    entry = day.pull_facts(stub_view(store=store, reg=reg), 36000, 36060)

    assert entry.changes == (Put(first), Put(second)) and entry.actor.kind == "kernel"
    assert asked == [(36000, 36060)] * 3
    assert day.pull_facts(stub_view(store=store, reg=registry()), 36060, 36120) is None
    assert len(store.entries) == 1


def test_an_attempt_keeps_the_frozen_visits_at_the_head_of_each_route(assembly_fakes):
    started = MappingProxyType({
        "e1": EngineerState("e1", free_at=600, done=(Visit("o1", 480, 500, 500, 560, frozen=True),)),
        "e2": EngineerState("e2", free_at=600, done=(Visit("o3", 480, 500, 500, 560, frozen=True),)),
    })
    engine = StubEngine(routes={"e1": ("o2",)})
    view = stub_view(reg=registry(points=engines(good=engine)), state=replace(MORNING, pool=("o2",), engineers=started))

    outcome = day.make_attempt(view, time.monotonic() + 20)()

    assert outcome.plan.routes == {"e1": ("o1", "o2"), "e2": ("o3",)}
    assert outcome.solution.routes == {"e1": ("o2",)}
