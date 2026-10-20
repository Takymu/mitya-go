import threading
import time
from dataclasses import replace

import pytest
from planner.kernel import KERNEL
from planner.kernel.changes import Put
from planner.kernel.messages import message
from planner.kernel.records import Event, Order, Point, Route, StatusFact, Visit
from planner.kernel.runtime import day
from planner.kernel.runtime.commands import Rejected
from planner.kernel.runtime.read import answer

from tests.kernel.runtime import test_end_to_end as toys
from tests.kernel.runtime.test_end_to_end import CLOCK, DISPATCHER

runtime = toys.runtime
selected = toys.selected


def day_at(runtime, minute=None, day_id="d1"):
    at_s = None if minute is None else minute * 60
    return answer(runtime, DISPATCHER, "kernel.day", {"day_id": day_id, "at_s": at_s})


def record(runtime, *items):
    runtime.store.apply("d1", DISPATCHER, "test.record", [Put(item) for item in items], CLOCK)


def queued(runtime, *items):
    with day.QUEUE:
        record(runtime, *items)


def occupation(view):
    return {key: (now.status, now.order_id, now.until) for key, now in view.engineers.items()}


def test_unknown_day_is_rejected_as_missing(runtime):
    assert day_at(runtime, day_id="nope") == Rejected(reasons=(message(KERNEL, "day.missing", day="nope"),))


def test_without_a_selected_plan_the_day_clock_shows_every_order_in_the_pool(runtime):
    view = day_at(runtime)

    assert (view.at_s, view.clock_s, view.plan, view.basis) == (8 * 3600, 8 * 3600, None, 1)
    assert view.pool == ("o1", "o2", "o3", "o4")
    assert occupation(view) == {"e1": ("idle", None, None), "e2": ("idle", None, None)}
    assert (view.actual, view.events) == ({}, ())


def test_pool_keeps_planned_orders_until_they_freeze_and_the_view_sees_the_last_journal_entry(runtime, selected):
    view = day_at(runtime, 550)

    assert (view.plan.id, view.plan.version, view.pool) == (selected.id, selected.version, ("o3", "o4"))
    assert view.basis == runtime.store.journal("d1")[-1].seq


@pytest.mark.parametrize(
    ("minute", "expected"),
    [
        (None, {"e1": ("idle", "o1", 540), "e2": ("idle", "o2", 540)}),
        (541, {"e1": ("moving", "o1", 543), "e2": ("moving", "o2", 545)}),
        (550, {"e1": ("onsite", "o1", 573), "e2": ("onsite", "o2", 575)}),
        (574, {"e1": ("moving", "o3", 578), "e2": ("onsite", "o2", 575)}),
        (609, {"e1": ("done", None, None), "e2": ("onsite", "o4", 610)}),
    ],
)
def test_occupation_follows_the_planned_schedule_of_the_selected_plan(runtime, selected, minute, expected):
    assert occupation(day_at(runtime, minute)) == expected


def test_facts_and_events_are_shown_only_up_to_the_moment(runtime, selected):
    added = Event(id="ev-1", at=545, kind="order-added", data={"order_id": "o5"})
    later = Event(id="ev-2", at=600, kind="order-added", data={"order_id": "o6"})
    record(runtime, added, later)
    record(runtime, StatusFact("e1", "o1", "departed", 541 * 60), StatusFact("e1", "o1", "arrived", 544 * 60))
    record(runtime, StatusFact("e1", "o1", "started", 552 * 60))

    view = day_at(runtime, 550)

    assert (view.events, view.pool) == ((added,), ("o3", "o4", "o5"))
    assert list(view.actual) == ["e1"]
    assert [(visit.order_id, visit.depart, visit.arrive) for visit in view.actual["e1"].visits] == [("o1", 541, 544)]


def test_order_added_by_a_later_event_waits_outside_the_pool_until_its_minute(runtime, selected):
    added = Event(id="ev-9", at=600, kind="order-added", data={"order_id": "o9"})
    record(runtime, Order(id="o9", point=Point(55.8, 37.6)), added)

    assert (day_at(runtime, 550).pool, day_at(runtime, 600).pool) == (("o3", "o4"), ("o9",))

@pytest.mark.parametrize(
    ("at", "minute", "expected"),
    [
        (541, 542, {"e1": ("unavailable", "o1", None), "e2": ("delayed", "o2", 571)}),
        (541, 545, {"e1": ("unavailable", "o1", None), "e2": ("delayed", "o2", 571)}),
        (541, 571, {"e1": ("unavailable", "o1", None), "e2": ("onsite", "o2", 575)}),
        (541, 590, {"e1": ("unavailable", "o3", None), "e2": ("onsite", "o4", 610)}),
        (550, 560, {"e1": ("onsite", "o1", 573), "e2": ("onsite", "o2", 575)}),
        (550, 576, {"e1": ("unavailable", "o3", None), "e2": ("delayed", "o4", 580)}),
        (550, 590, {"e1": ("unavailable", "o3", None), "e2": ("onsite", "o4", 610)}),
    ],
)
def test_unavailable_and_delayed_engineers_keep_only_the_work_already_on_site(runtime, selected, at, minute, expected):
    record(
        runtime,
        Event(id="ev-1", at=at, kind="engineer-unavailable", data={"engineer_id": "e1"}),
        Event(id="ev-2", at=at, kind="engineer-delayed", data={"engineer_id": "e2", "minutes": 30}),
    )

    assert occupation(day_at(runtime, minute)) == expected


def test_planned_break_replaces_the_idle_time_around_it(runtime, selected, monkeypatch):
    schedule = runtime.store.cached(selected.id, selected.version)
    visits = (Visit("o1", 540, 543, 543, 573), Visit("o3", 603, 608, 608, 638))
    routes = {**schedule.routes, "e1": Route("e1", visits=visits, break_span=(573, 603))}
    monkeypatch.setattr(runtime.store, "cached", lambda plan_id, version: replace(schedule, routes=routes))

    assert occupation(day_at(runtime, 580))["e1"] == ("break", "o3", 603)


def test_delay_minutes_stored_as_text_are_read_through_the_event_schema(runtime, selected):
    record(runtime, Event(id="ev-2", at=541, kind="engineer-delayed", data={"engineer_id": "e2", "minutes": "10"}))

    assert occupation(day_at(runtime, 542))["e2"] == ("delayed", "o2", 551)


@pytest.mark.parametrize(
    ("minute", "expected"),
    [(486, ("delayed", "o1", 515)), (514, ("delayed", "o1", 515)), (515, ("idle", "o1", 540))],
)
def test_overlapping_delays_last_until_the_latest_end(runtime, selected, minute, expected):
    record(
        runtime,
        Event(id="ev-1", at=481, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 10}),
        Event(id="ev-2", at=485, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30}),
    )

    assert occupation(day_at(runtime, minute))["e1"] == expected


def test_a_delay_chained_to_the_previous_one_keeps_holding_back_the_planned_visit(runtime, selected):
    record(
        runtime,
        Event(id="ev-1", at=541, kind="engineer-delayed", data={"engineer_id": "e2", "minutes": 5}),
        Event(id="ev-2", at=546, kind="engineer-delayed", data={"engineer_id": "e2", "minutes": 20}),
    )

    assert occupation(day_at(runtime, 550))["e2"] == ("delayed", "o2", 566)


def test_a_command_queued_while_the_view_is_read_lands_after_the_whole_view(runtime, selected, monkeypatch):
    basis = runtime.store.journal("d1")[-1].seq
    sos = Event(id="ev-sos", at=545, kind="order-added", data={"order_id": "SOS"})
    writer = threading.Thread(target=queued, args=(runtime, Order(id="SOS", point=Point(55.8, 37.6)), sos))
    state_at = day.state_at

    def command_between_snapshots(*args, **kwargs):
        writer.start()
        writer.join(0.2)
        return state_at(*args, **kwargs)

    monkeypatch.setattr(day, "state_at", command_between_snapshots)
    view = day_at(runtime, 550)
    writer.join()

    assert (view.basis, view.events, view.pool) == (basis, (), ("o3", "o4"))


def test_the_view_waits_for_a_command_to_cache_the_schedule_of_its_new_plan_version(runtime, selected):
    schedule = runtime.store.cached(selected.id, selected.version)
    later = Route("e1", visits=(Visit("o1", 550, 553, 553, 583), Visit("o3", 583, 588, 588, 618)))
    edited = replace(schedule, routes={**schedule.routes, "e1": later})
    version = replace(toys.stored(runtime, selected.id), version=selected.version + 1)
    applied = threading.Event()

    def command():
        with day.QUEUE:
            record(runtime, version)
            applied.set()
            time.sleep(0.2)
            runtime.store.cache(selected.id, version.version, edited)

    writer = threading.Thread(target=command)
    writer.start()
    applied.wait()
    view = day_at(runtime, 545)
    writer.join()

    assert (view.plan.version, occupation(view)["e1"]) == (version.version, ("idle", "o1", 550))
    assert runtime.store.cached(selected.id, version.version) is edited


@pytest.mark.parametrize("minute", [600, 610])
def test_current_occupation_uses_the_fact_adjusted_active_visit(runtime, selected, minute):
    record(
        runtime,
        StatusFact("e1", "o1", "departed", 590 * 60),
        StatusFact("e1", "o1", "arrived", 600 * 60),
        StatusFact("e1", "o1", "started", 600 * 60),
    )

    engineer = day_at(runtime, minute).engineers["e1"]

    assert engineer.state.done[0].finish == 630
    assert (engineer.status, engineer.order_id, engineer.until) == ("onsite", "o1", 630)
