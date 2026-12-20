import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date

import pytest
from planner.kernel.changes import UNDO, Actor, Committed, Delete, Put
from planner.kernel.evaluation import Evaluation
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
    RecordType,
    Route,
    StatusFact,
    Visit,
)
from planner.kernel.runtime.store import actual_routes, day_state, migrate, open_store
from planner.kernel.settings import VariantParams

DISPATCHER = Actor(kind="session", id="s1")
AT = "2026-10-19T09:00:00+03:00"


@dataclass(frozen=True)
class Binding:
    id: str
    engineer_id: str


BINDING = RecordType(kind="device-link.binding", cls=Binding, scope="global")


@dataclass(frozen=True)
class Note:
    id: str
    text: str


NOTE = RecordType(kind="notes.note", cls=Note)


def test_applied_put_is_readable_and_journaled_with_its_undo(tmp_path):
    store = open_store(tmp_path, ())
    order = Order(id="o1", point=Point(55.7, 37.6))

    entry = store.apply("d1", DISPATCHER, "import", (Put(Day(id="d1", date="2026-10-19")), Put(order)), AT)

    assert store.records("d1").get(Order, "o1") == order
    assert entry.seq == 1 and entry.undo == (Delete(Order, "o1"), Delete(Day, "d1"))
    assert store.journal("d1") == (entry,)


def test_global_record_is_seen_in_every_day_and_remembers_its_last_change(tmp_path):
    store = open_store(tmp_path, (BINDING,))
    store.apply("d1", DISPATCHER, "bind", (Put(Binding("phone", "e1")),), AT)

    entry = store.apply("d2", DISPATCHER, "bind", (Put(Binding("phone", "e2")),), AT)

    assert store.records("d1").get(Binding, "phone") == Binding("phone", "e2")
    assert store.last_change(Binding, "phone") == ("d2", entry.seq)
    assert store.last_change(Order, "o1") is None


def test_change_of_a_kind_without_type_is_refused_and_nothing_is_applied(tmp_path):
    store = open_store(tmp_path, ())

    with pytest.raises(ValueError) as refused:
        store.apply("d1", DISPATCHER, "bind", (Put(Order("o1", None)), Put(Binding("phone", "e1"))), AT)

    assert refused.value.args[0].key == "kernel.store.kind"
    assert store.records("d1").get(Order, "o1") is None and store.journal("d1") == ()


def test_records_at_a_basis_show_the_day_before_later_entries(tmp_path):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "import", (Put(Order("o1", None)),), AT)
    store.apply("d1", DISPATCHER, "edit", (Put(Order("o1", Point(1, 2))), Put(Order("o2", None))), AT)
    store.apply("d1", DISPATCHER, "cancel", (Delete(Order, "o1"),), AT)

    at_first = store.records("d1", basis=1)

    assert at_first.all(Order) == (Order("o1", None),)
    assert store.records("d1").all(Order) == (Order("o2", None),)


def _plan(id, parent_id=None):
    return Plan(id=id, day_id="d1", version=1, routes={}, params=VariantParams(), parent_id=parent_id)


def test_plan_layer_is_seen_by_the_plan_and_its_descendants_only(tmp_path):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "plan", (Put(_plan("p1")), Put(_plan("p2", "p1")), Put(_plan("p3"))), AT)
    clone = Engineer("e1~2", "Clone", "car")
    store.set_layer("p1", (Put(clone),))
    draft = Order("o9", None)

    child = store.records("d1", plan_id="p2", changes=(Put(draft),))

    assert store.layer("p1") == (Put(clone),)
    assert child.get(Engineer, "e1~2") == clone and child.get(Order, "o9") == draft
    assert store.records("d1", plan_id="p3").get(Engineer, "e1~2") is None
    assert store.records("d1").get(Engineer, "e1~2") is None


def test_entry_keeps_cause_request_digest_and_reverted_seq(tmp_path):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "edit", (Put(Order("o1", None)),), AT, request_id="r1", digest="abc")

    undo = store.apply("d1", DISPATCHER, UNDO, (Delete(Order, "o1"),), AT, cause=None, request_id="r2", reverts=1)

    assert store.journal("d1")[0].request_id == "r1" and store.journal("d1")[0].digest == "abc"
    assert undo.reverts == 1 and store.journal("d1", since=1) == (undo,)


def test_reply_is_found_by_actor_and_request_id(tmp_path):
    store = open_store(tmp_path, ())
    committed = Committed(seq=1, plan_id="p1", version=2)
    other = Actor(kind="session", id="s2")

    store.remember("r1", committed, actor=DISPATCHER)

    assert store.reply("r1", actor=DISPATCHER) == committed
    assert store.reply("r1", actor=other) is None


def test_days_are_listed_by_date(tmp_path):
    store = open_store(tmp_path, ())
    later, earlier = Day(id="b", date="2026-10-20"), Day(id="a", date="2026-10-19")
    store.apply("b", DISPATCHER, "import", (Put(later),), AT)
    store.apply("a", DISPATCHER, "import", (Put(earlier),), AT)

    assert store.days() == (earlier, later)


def test_planned_schedule_is_cached_per_plan_version(tmp_path):
    store = open_store(tmp_path, ())
    evaluation = Evaluation(routes={}, unassigned=("o1",))

    store.cache("p1", 2, evaluation)

    assert store.cached("p1", 2) == evaluation and store.cached("p1", 3) is None


def test_migrate_runs_each_step_up_to_the_target_without_touching_the_input():
    data = {"id": "x", "names": ["a"]}
    steps = {1: lambda d: d | {"kind": "repair"}, 2: lambda d: {**d, "names": d["names"] + ["b"]}}

    assert migrate(data, 1, 3, steps) == {"id": "x", "names": ["a", "b"], "kind": "repair"}
    assert data == {"id": "x", "names": ["a"]}


@pytest.mark.parametrize(
    ("version", "target", "key"), [(1, 3, "kernel.store.migration"), (4, 3, "kernel.store.version")]
)
def test_migrate_refuses_a_missing_step_and_a_newer_record(version, target, key):
    with pytest.raises(ValueError) as refused:
        migrate({"id": "x"}, version, target, {2: dict})

    assert refused.value.args[0].key == key


def test_saved_store_reopens_with_records_journal_layers_and_replies(tmp_path):
    store = open_store(tmp_path, (BINDING,))
    event = Event("ev1", 600, "order-added", {"order_id": "o1"})
    mark = PositionFact("e1", 36000, Point(55.7, 37.6))
    store.apply("d1", DISPATCHER, "import", (Put(Day("d1", "2026-10-19")), Put(_plan("p1")), Put(event), Put(mark)), AT)
    entry = store.apply("d1", DISPATCHER, "bind", (Put(Binding("phone", "e1")), Delete(Event, "ev1")), AT, digest="x")
    store.set_layer("p1", (Put(Engineer("e1~2", "Clone", "car")),))
    store.remember("r1", Committed(seq=2, result={"ok": True}), actor=DISPATCHER)
    store.save()

    store.close()
    reopened = open_store(tmp_path, (BINDING,))

    assert reopened.days() == store.days()
    assert reopened.journal("d1") == store.journal("d1")
    assert reopened.records("d1", plan_id="p1").all(Engineer) == (Engineer("e1~2", "Clone", "car"),)
    assert reopened.records("d1").get(PositionFact, "e1:person:36000") == PositionFact("e1", 36000, Point(55.7, 37.6))
    assert reopened.last_change(Binding, "phone") == ("d1", entry.seq)
    assert reopened.reply("r1", actor=DISPATCHER) == Committed(seq=2, result={"ok": True})


def test_old_record_is_migrated_on_load_and_a_kind_without_type_survives_a_save(tmp_path):
    store = open_store(tmp_path, (BINDING, NOTE))
    store.apply("d1", DISPATCHER, "bind", (Put(Binding("phone", "e1")), Put(Note("o1", "gate code 12"))), AT)
    store.save()
    upper = {1: lambda data: data | {"engineer_id": data["engineer_id"].upper()}}

    store.close()
    without_notes = open_store(tmp_path, (RecordType("device-link.binding", Binding, 2, upper, "global"),))
    without_notes.apply("d1", DISPATCHER, "import", (Put(Order("o1", None)),), AT)
    without_notes.save()

    assert without_notes.records("d1").get(Binding, "phone") == Binding("phone", "E1")
    without_notes.close()
    reopened = open_store(tmp_path, (BINDING, NOTE))
    assert reopened.records("d1").get(Note, "o1") == Note("o1", "gate code 12")
    assert reopened.records("d1").get(Order, "o1") == Order("o1", None)
    day_file = json.loads((tmp_path / "days" / "d1.json").read_text())
    assert {item["kind"] for item in day_file["records"]} == {"notes.note"}
    log = (tmp_path / "days" / "d1.journal.jsonl").read_text().splitlines()
    assert [json.loads(line)["action"] for line in log] == ["import"]


def test_marks_appended_after_the_day_snapshot_are_read_back(tmp_path):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "import", (Put(Day(id="d1", date="2026-10-19")),), AT)
    store.save()
    mark = PositionFact("e1", 36000, Point(55.7, 37.6))
    store.apply("d1", DISPATCHER, "fact", (Put(mark),), AT)
    store.save()

    store.close()
    reopened = open_store(tmp_path, ())

    assert reopened.journal("d1") == store.journal("d1")
    assert reopened.records("d1").get(PositionFact, mark.id) == mark
    assert (tmp_path / "days" / "d1.journal.jsonl").exists()


@pytest.mark.parametrize("tail", [b'{"seq":', b'{"seq": "\xc3'])
def test_damaged_jsonl_tails_are_repaired_before_new_writes(tmp_path, tail):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "import", (Put(Day("d1", "2026-10-19")),), AT)
    store.save()
    first = PositionFact("e1", 36000, A)
    store.apply("d1", DISPATCHER, "fact", (Put(first),), AT)
    store.remember("r1", Committed(seq=2, day_id="d1"), DISPATCHER)
    store.save()
    for path in (tmp_path / "days" / "d1.journal.jsonl", tmp_path / "replies.jsonl"):
        with path.open("ab") as file:
            file.write(tail)

    store.close()
    repaired = open_store(tmp_path, ())
    second = PositionFact("e1", 36100, B)
    repaired.apply("d1", DISPATCHER, "fact", (Put(second),), AT)
    repaired.remember("r2", Committed(seq=3, day_id="d1"), DISPATCHER)
    repaired.save()

    repaired.close()
    reopened = open_store(tmp_path, ())
    assert reopened.records("d1").all(PositionFact) == (first, second)
    assert [entry.seq for entry in reopened.journal("d1")] == [1, 2, 3]
    assert reopened.reply("r1", DISPATCHER) == Committed(seq=2, day_id="d1")
    assert reopened.reply("r2", DISPATCHER) == Committed(seq=3, day_id="d1")


def test_legacy_day_snapshot_can_be_read_written_and_read_again(tmp_path):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "import", (Put(Day("d1", "2026-10-19")),), AT)
    store.save()

    store.close()
    legacy = open_store(tmp_path, ())
    mark = PositionFact("e1", 36000, A)
    legacy.apply("d1", DISPATCHER, "fact", (Put(mark),), AT)
    legacy.save()

    legacy.close()
    reopened = open_store(tmp_path, ())
    assert reopened.records("d1").get(PositionFact, mark.id) == mark
    assert [entry.seq for entry in reopened.journal("d1")] == [1, 2]


def test_store_written_by_a_newer_base_is_refused(tmp_path):
    (tmp_path / "store.json").write_text(json.dumps({"schema": 99, "records": []}))

    with pytest.raises(ValueError) as refused:
        open_store(tmp_path, ())

    assert refused.value.args[0].key == "kernel.store.version"


@pytest.mark.parametrize("day_id", ["../escape", ".hidden", "a/b", ""])
def test_day_id_that_is_not_a_safe_file_name_is_refused(tmp_path, day_id):
    store = open_store(tmp_path / "store", ())

    with pytest.raises(ValueError) as refused:
        store.apply(day_id, DISPATCHER, "import", (Put(Day(day_id, "2026-10-19")),), AT)

    assert refused.value.args[0].key == "kernel.store.day"
    assert not (tmp_path / "store" / "days").exists()


def _day_with(tmp_path, *facts):
    store = open_store(tmp_path, ())
    store.apply("d1", DISPATCHER, "facts", tuple(Put(fact) for fact in facts), AT)
    return store.records("d1")


def _status(engineer_id, order_id, status, hh, mm):
    return StatusFact(engineer_id, order_id, status, hh * 3600 + mm * 60)


def test_actual_route_is_built_from_status_and_position_facts_up_to_the_second(tmp_path):
    records = _day_with(
        tmp_path,
        _status("e1", "o1", "departed", 9, 0),
        _status("e1", "o1", "arrived", 9, 20),
        _status("e1", "o1", "started", 9, 25),
        _status("e1", "o1", "finished", 10, 5),
        _status("e1", "o2", "departed", 10, 10),
        _status("e1", "o2", "arrived", 10, 40),
        PositionFact("e1", 9 * 3600, Point(55.70, 37.60)),
        PositionFact("e1", 9 * 3600 + 1200, Point(55.71, 37.60)),
        PositionFact("e1", 11 * 3600, Point(55.80, 37.60)),
    )

    routes = actual_routes(records, until_s=10 * 3600 + 10 * 60)

    assert routes == {
        "e1": Route(
            engineer_id="e1",
            visits=(
                Visit("o1", depart=540, arrive=560, start=565, finish=605, travel_min=20, travel_m=1112, frozen=True),
                Visit("o2", depart=610, arrive=610, start=610, finish=610, frozen=True),
            ),
            end=610,
            distance_m=1112,
            travel_min=20,
            work_min=40,
            wait_min=5,
        )
    }


def test_indexed_routes_match_rebuilt_routes_after_backdated_position_changes(tmp_path):
    store = open_store(tmp_path, ())
    statuses = (
        _status("e1", "o1", "departed", 9, 0),
        _status("e1", "o1", "arrived", 9, 20),
        _status("e1", "o1", "finished", 9, 30),
    )
    first = PositionFact("e1", 9 * 3600, A)
    middle = PositionFact("e1", 9 * 3600 + 600, B)
    last = PositionFact("e1", 9 * 3600 + 1200, C)
    store.apply("d1", DISPATCHER, "facts", tuple(Put(fact) for fact in (*statuses, first, last)), AT)

    for changes in ((Put(middle),), (Put(PositionFact("e1", middle.at_s, A)),), (Delete(PositionFact, middle.id),)):
        store.apply("d1", DISPATCHER, "fact", changes, AT)
        for at_s in (first.at_s - 1, first.at_s, middle.at_s, last.at_s, last.at_s + 1):
            indexed = actual_routes(store.records("d1"), at_s)
            rebuilt = actual_routes(store.records("d1", basis=store.last_seq("d1")), at_s)
            assert indexed == rebuilt


def test_interrupted_attempt_is_a_visit_of_its_own_and_is_not_frozen(tmp_path):
    records = _day_with(
        tmp_path,
        _status("e1", "o1", "departed", 9, 0),
        _status("e1", "o1", "interrupted", 9, 10),
        _status("e1", "o1", "departed", 12, 0),
    )

    visits = actual_routes(records, until_s=13 * 3600)["e1"].visits

    assert visits == (
        Visit("o1", depart=540, arrive=550, start=550, finish=550, travel_min=10, frozen=False),
        Visit("o1", depart=720, arrive=720, start=720, finish=720, frozen=True),
    )


A, B, C = Point(55.70, 37.60), Point(55.72, 37.62), Point(55.74, 37.64)


def _planned_visit(order_id, depart, travel, work):
    return Visit(order_id, depart, depart + travel, depart + travel, depart + travel + work, travel, travel * 200)


def test_day_state_takes_visits_with_facts_from_facts_and_the_rest_from_the_selected_plan(tmp_path):
    records = _day_with(
        tmp_path,
        Day("d1", "2026-10-19"),
        Engineer("e1", "Ivanov", "car"),
        Engineer("e2", "Petrov", "car"),
        Order("o1", A),
        Order("o2", B),
        Order("o3", C),
        Order("o4", None),
        _status("e1", "o1", "departed", 8, 45),
        _status("e1", "o1", "arrived", 9, 5),
        _status("e1", "o1", "finished", 10, 10),
        _status("e2", "o3", "departed", 10, 5),
        _status("e2", "o3", "arrived", 10, 25),
    )
    planned = {
        "e1": Route("e1", (_planned_visit("o1", 520, 20, 60), _planned_visit("o2", 600, 20, 60))),
        "e2": Route("e2", (_planned_visit("o3", 600, 20, 80), _planned_visit("o4", 700, 10, 30))),
    }

    state = day_state(records, planned, at_s=10 * 3600 + 30 * 60, basis=7)

    assert state == DayState(
        day_id="d1",
        at=630,
        basis=7,
        pool=("o4",),
        engineers={
            "e1": EngineerState(
                engineer_id="e1",
                free_at=690,
                position=B,
                done=(
                    Visit("o1", 525, 545, 545, 610, travel_min=20, frozen=True),
                    Visit("o2", 610, 630, 630, 690, travel_min=20, travel_m=4000, frozen=True),
                ),
                load_min=165,
                distance_m=4000,
            ),
            "e2": EngineerState(
                engineer_id="e2",
                free_at=705,
                position=C,
                done=(Visit("o3", 605, 625, 625, 705, travel_min=20, frozen=True),),
                load_min=100,
            ),
        },
        at_s=37800,
    )


def test_interrupted_visit_is_unfrozen_and_the_engineer_continues_from_the_mark_at_that_second(tmp_path):
    records = _day_with(
        tmp_path,
        Engineer("e1", "Ivanov", "car"),
        Engineer("e2", "Petrov", "car"),
        Order("o1", A),
        _status("e1", "o1", "departed", 9, 0),
        _status("e1", "o1", "interrupted", 9, 10),
        PositionFact("e1", 9 * 3600 + 600, C),
    )
    planned = {"e1": Route("e1", (_planned_visit("o1", 540, 20, 60),))}

    state = day_state(records, planned, at_s=9 * 3600 + 600, basis=3)

    assert state.pool == ("o1",)
    assert state.engineers["e1"] == EngineerState(engineer_id="e1", free_at=550, position=C, load_min=10)
    assert state.engineers["e2"] == EngineerState(engineer_id="e2", free_at=550)


def test_day_state_keeps_the_spent_part_of_an_interrupted_trip(tmp_path):
    records = _day_with(
        tmp_path,
        Engineer("e1", "Ivanov", "car"),
        Order("o1", A),
        Order("o2", B),
        _status("e1", "o2", "departed", 8, 0),
        _status("e1", "o2", "arrived", 8, 20),
        _status("e1", "o2", "finished", 8, 50),
        _status("e1", "o1", "departed", 9, 0),
        PositionFact("e1", 9 * 3600, Point(55.70, 37.60)),
        PositionFact("e1", 9 * 3600 + 900, Point(55.71, 37.60)),
        _status("e1", "o1", "interrupted", 9, 15),
    )

    state = day_state(records, {}, at_s=9 * 3600 + 900, basis=3)

    assert state.pool == ("o1",)
    assert [visit.order_id for visit in state.engineers["e1"].done] == ["o2"]
    assert state.engineers["e1"].load_min == 20 + 30 + 15
    assert state.engineers["e1"].distance_m == 1112


def test_a_trip_under_way_keeps_the_planned_road_until_the_engineer_arrives(tmp_path):
    records = _day_with(
        tmp_path,
        Engineer("e1", "Ivanov", "car"),
        Order("o1", A),
        _status("e1", "o1", "departed", 9, 0),
        PositionFact("e1", 9 * 3600, Point(55.70, 37.60)),
        PositionFact("e1", 9 * 3600 + 600, Point(55.75, 37.60)),
    )
    planned = {"e1": Route("e1", (_planned_visit("o1", 540, 30, 30),))}

    state = day_state(records, planned, at_s=9 * 3600 + 600, basis=1)

    assert state.engineers["e1"].done == (Visit("o1", 540, 570, 570, 600, 30, 6000, frozen=True),)


@pytest.mark.parametrize(("mark_minute", "position"), [(620, C), (570, A)])
def test_position_is_the_last_mark_only_when_it_is_later_than_the_last_frozen_work(tmp_path, mark_minute, position):
    records = _day_with(
        tmp_path,
        Engineer("e1", "Ivanov", "car"),
        Order("o1", A),
        _status("e1", "o1", "departed", 9, 0),
        _status("e1", "o1", "finished", 10, 0),
        PositionFact("e1", mark_minute * 60, C),
    )

    state = day_state(records, {}, at_s=630 * 60, basis=1)

    assert state.engineers["e1"].position == position and state.pool == ()


def test_entries_applied_from_many_threads_get_distinct_numbers(tmp_path):
    store = open_store(tmp_path, ())

    def write(n):
        with store.transaction():
            store.apply("d1", DISPATCHER, "edit", (Put(Order(f"o{n}", None)),), AT)
            store.save()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(400)))

    assert [entry.seq for entry in store.journal("d1")] == list(range(1, 401))
    assert len(store.records("d1").all(Order)) == 400


def test_a_reply_with_a_non_json_result_is_saved_in_its_json_form(tmp_path):
    store = open_store(tmp_path, ())
    store.remember("r1", Committed(seq=1, result={"when": date(2026, 10, 19)}), actor=DISPATCHER)

    store.save()

    store.close()
    assert open_store(tmp_path, ()).reply("r1", actor=DISPATCHER).result == {"when": "2026-10-19"}


def test_day_state_keeps_the_planned_break_once_it_has_begun(tmp_path):
    records = _day_with(tmp_path, Engineer("e1", "Ivanov", "car"), Engineer("e2", "Petrov", "car"))
    planned = {"e1": Route("e1", break_span=(720, 750)), "e2": Route("e2", break_span=(760, 790))}

    state = day_state(records, planned, at_s=740 * 60, basis=1)

    assert (state.engineers["e1"].break_span, state.engineers["e2"].break_span) == ((720, 750), None)


@pytest.mark.parametrize(
    ("departed", "stages"),
    [((9, 50), (590, 610, 620, 680)), ((10, 30), (630, 650, 650, 710))],
    ids=["window-still-closed", "after-the-planned-finish"],
)
def test_a_late_departure_keeps_the_planned_travel_window_wait_and_work(tmp_path, departed, stages):
    records = _day_with(
        tmp_path, Engineer("e1", "Ivanov", "car"), Order("o1", A), _status("e1", "o1", "departed", *departed)
    )
    planned = {"e1": Route("e1", (Visit("o1", 540, 560, 620, 680, travel_min=20, travel_m=4000),))}

    state = day_state(records, planned, at_s=stages[0] * 60 + 60, basis=1)

    assert state.engineers["e1"].done == (Visit("o1", *stages, travel_min=20, travel_m=4000, frozen=True),)
