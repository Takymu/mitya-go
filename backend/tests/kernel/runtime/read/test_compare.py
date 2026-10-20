import json
from dataclasses import replace
from pathlib import Path
from threading import Thread

from planner.kernel.evaluation import Evaluation, Metric, Violation
from planner.kernel.messages import message
from planner.kernel.records import Day, Engineer, Route, Visit
from planner.kernel.runtime import day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.read import answer
from planner.kernel.runtime.view import Runtime
from planner.kernel.settings import Layer
from planner.kernel.views import CompareView
from tests.kernel.runtime.world import CLOCK, DISPATCHER, PLAN, MemoryStore

FIXTURE = Path(__file__).parents[5] / "frontend" / "src" / "kernel" / "fixtures" / "compare-view.json"
DEMO = Day(id="demo", date="2026-08-17")
ENGINEERS = tuple(Engineer(id=id, name=id, mode="car") for id in ("E01", "E02", "E07", "E10"))


def no_registry(plugins):
    raise AssertionError("сравнение берёт сохранённые расписания")


def runtime_of(store):
    return Runtime(store=store, registry=no_registry, deployer=Layer(name="deployer"), clock=lambda: CLOCK)


def test_compare_rejects_an_unknown_plan():
    store = MemoryStore()
    store.put("d1", PLAN)

    rejected = answer(runtime_of(store), DISPATCHER, "kernel.compare", {"a": PLAN.id, "b": "p-gone"})

    assert rejected == Rejected(reasons=(message("kernel", "plan.missing", plan="p-gone"),))


def visit(order_id, start):
    return Visit(order_id=order_id, depart=start - 20, arrive=start - 10, start=start, finish=start + 40)


def schedule(routes, given=(), unassigned=(), metrics=(), violations=()):
    """Расписание по маршрутам: визит из given, иначе час на заявку от 9:00."""
    known = {item.order_id: item for item in given}
    visits = {
        engineer_id: tuple(known.get(id) or visit(id, 540 + 60 * index) for index, id in enumerate(orders))
        for engineer_id, orders in routes.items()
    }
    return Evaluation(
        routes={engineer_id: Route(engineer_id=engineer_id, visits=items) for engineer_id, items in visits.items()},
        unassigned=tuple(unassigned),
        metrics=tuple(metrics),
        violations=tuple(violations),
    )


def compared(before, after, refs=(("p-a", 1), ("p-b", 2)), **args):
    a, b = (replace(PLAN, id=plan_id, day_id=DEMO.id, version=version) for plan_id, version in refs)
    store = MemoryStore(day_list=(DEMO,))
    store.put(DEMO.id, a, b, *ENGINEERS)
    store.cache(a.id, a.version, before)
    store.cache(b.id, b.version, after)
    return answer(runtime_of(store), DISPATCHER, "kernel.compare", {"a": a.id, "b": b.id, **args})


def test_compare_of_the_demo_emergency_replan_matches_the_contract_example():
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
    spec = CompareView.model_validate(expected)
    labels = {row.key: Metric(row.key, 0.0, row.label, row.better, row.unit) for row in spec.metrics}
    before = schedule(
        {"E07": ("V-009", "V-045", "V-047"), "E10": ("V-010", "V-013"), "E02": ("V-012", "V-008", "V-002", "V-038")},
        given=(row.before for row in spec.visits if row.before),
        unassigned=("V-039",),
        metrics=(replace(labels[row.key], value=row.a) for row in spec.metrics),
    )
    after = schedule(
        {
            "E07": ("V-009", "V-045", "V-047", "SOS-1407"),
            "E10": ("V-010", "V-013", "V-002"),
            "E02": ("V-012", "V-008", "V-038"),
        },
        given=(row.after for row in spec.visits if row.after),
        unassigned=("V-039",),
        metrics=(replace(labels[row.key], value=row.b) for row in spec.metrics),
    )

    view = compared(before, after, refs=((spec.a.id, spec.a.version), (spec.b.id, spec.b.version)))

    assert view.model_dump(mode="json") == expected


def test_a_reorder_below_the_shift_threshold_is_listed_but_not_counted():
    before = schedule({"E01": ("o1", "o2", "o3")}, given=(visit("o1", 540), visit("o2", 550), visit("o3", 700)))
    after = schedule({"E01": ("o2", "o1", "o3")}, given=(visit("o2", 540), visit("o1", 550), visit("o3", 700)))

    view = compared(before, after)

    assert [(item.order_id, item.kind) for item in view.visits] == [("o1", "reordered"), ("o2", "reordered")]
    assert (view.changes, view.touched) == (0, ())


def test_the_shift_threshold_comes_from_the_request():
    before = schedule({"E01": ("o1", "o2", "o3")}, given=(visit("o1", 540), visit("o2", 550), visit("o3", 700)))
    after = schedule({"E01": ("o2", "o1", "o3")}, given=(visit("o2", 540), visit("o1", 550), visit("o3", 700)))

    view = compared(before, after, shift_min=10)

    assert [(item.order_id, item.kind) for item in view.visits] == [("o1", "shifted"), ("o2", "shifted")]
    assert (view.changes, view.touched) == (2, ("E01",))


def test_a_dropped_order_counts_and_violations_and_metrics_are_compared_both_ways():
    late = Violation(message("time-windows", "violation.late"), order_id="o3")
    skill = Violation(message("skills-equipment", "violation.skill"), order_id="o2")
    distance = Metric("kernel.distance", 1000.0, message("kernel", "metric.distance"), "lower", "m")
    share = Metric("plugin.share", 0.5, message("plugin", "metric.share"), None, "share")
    before = schedule({"E01": ("o1", "o2", "o3")}, metrics=(distance,), violations=(late,))
    after = schedule(
        {"E01": ("o2", "o3")},
        given=(visit("o2", 600), visit("o3", 660)),
        unassigned=("o1",),
        metrics=(replace(distance, value=800.0), share),
        violations=(skill,),
    )

    view = compared(before, after)

    assert [(item.order_id, item.kind, item.source, item.target) for item in view.visits] == [
        ("o1", "dropped", "E01", None)
    ]
    assert (view.changes, view.orders, view.engineers, view.touched) == (1, 3, 4, ("E01",))
    assert [(flow.source, flow.target, flow.orders) for flow in view.flows] == [
        ("E01", "E01", ("o2", "o3")),
        ("E01", None, ("o1",)),
    ]
    assert (view.violations_added, view.violations_resolved) == ((skill,), (late,))
    assert [(row.key, row.a, row.b, row.delta, row.verdict) for row in view.metrics] == [
        ("kernel.distance", 1000.0, 800.0, -200.0, "better"),
        ("plugin.share", None, 0.5, None, None),
    ]


def test_a_violation_in_both_plans_is_matched_by_what_it_names_not_by_its_numbers():
    def late(start):
        found = message("kernel", "violation.order-window", order_id="o1", start=start, late_min=start - 690)
        return Violation(found, order_id="o1", engineer_id="E01")

    def short(kind):
        found = message("kernel", "violation.capacity", order_id="o2", engineer_id="E01", kind=kind, need=2, have=1)
        return Violation(found, order_id="o2", engineer_id="E01")

    before = schedule({"E01": ("o1", "o2")}, violations=(late(700), short("cable")))
    after = schedule({"E01": ("o1", "o2")}, violations=(late(705), short("modem")))

    view = compared(before, after)

    assert (view.violations_added, view.violations_resolved) == ((short("modem"),), (short("cable"),))


def test_moving_one_order_to_the_front_reorders_only_that_order():
    starts = (540, 543, 546, 549)
    before = schedule({"E01": ("o1", "o2", "o3", "o4")}, given=map(visit, ("o1", "o2", "o3", "o4"), starts))
    after = schedule({"E01": ("o4", "o1", "o2", "o3")}, given=map(visit, ("o4", "o1", "o2", "o3"), starts))

    view = compared(before, after)

    assert [(item.order_id, item.kind) for item in view.visits] == [("o4", "reordered")]


def test_a_done_visit_at_its_actual_time_is_not_a_change_of_the_replan():
    before = schedule({"E01": ("o1", "o2")}, given=(visit("o1", 540),))
    after = schedule({"E01": ("o1", "o2")}, given=(replace(visit("o1", 560), frozen=True),))

    view = compared(before, after)

    assert (view.visits, view.changes, view.touched) == ((), 0, ())


def test_compare_waits_for_a_command_that_has_not_stored_its_schedule_yet():
    before, after = schedule({"E01": ("o1",)}), schedule({"E01": ("o1",)}, given=(visit("o1", 600),))
    a, b = (replace(PLAN, id=plan_id, day_id=DEMO.id) for plan_id in ("p-a", "p-b"))
    store = MemoryStore(day_list=(DEMO,))
    store.put(DEMO.id, a, b, *ENGINEERS)
    store.cache(a.id, a.version, before)
    views = []
    args = {"a": a.id, "b": b.id}
    reader = Thread(target=lambda: views.append(answer(runtime_of(store), DISPATCHER, "kernel.compare", args)))

    with day.QUEUE:
        reader.start()
        reader.join(timeout=0.2)
        store.cache(b.id, b.version, after)
    reader.join()

    assert [view.changes for view in views] == [1]
