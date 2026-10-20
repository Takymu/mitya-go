import pytest

from planner.kernel.changes import Actor, Delete, Put
from planner.kernel.records import Day, Engineer, Order, Point, PositionFact, StatusFact
from planner.kernel.runtime.store import actual_routes, day_state, open_store


ACTOR = Actor("session", "s1")
AT = "2026-10-20T09:00:00+03:00"
A = Point(55.70, 37.60)
B = Point(55.71, 37.60)


@pytest.mark.parametrize("indexed", [True, False])
def test_person_track_drives_distance_and_position_with_a_reporting_parked_car(tmp_path, indexed):
    store = open_store(tmp_path, ())
    facts = (
        Day("d1", "2026-10-20"),
        Engineer("e1", "Иван", "car"),
        Order("o1", B),
        StatusFact("e1", "o1", "departed", 100),
        StatusFact("e1", "o1", "arrived", 300),
        PositionFact("e1", 100, A),
        PositionFact("e1", 100, A, "car"),
        PositionFact("e1", 200, B),
        PositionFact("e1", 250, A, "car"),
        PositionFact("e1", 300, B),
        PositionFact("e1", 350, A, "car"),
    )
    store.apply("d1", ACTOR, "facts", tuple(map(Put, facts)), AT)
    records = store.records("d1", basis=None if indexed else store.last_seq("d1"))

    route = actual_routes(records, 400)["e1"]

    assert route.distance_m == 1112
    assert route.visits[0].travel_m == 1112
    assert day_state(records, {}, 400, 1).engineers["e1"].position == B
    store.close()


@pytest.mark.parametrize("indexed", [True, False])
def test_car_track_is_used_until_a_person_track_exists(tmp_path, indexed):
    store = open_store(tmp_path, ())
    person = PositionFact("e1", 300, A)
    facts = (
        Day("d1", "2026-10-20"),
        Engineer("e1", "Иван", "car"),
        PositionFact("e1", 100, A, "car"),
        PositionFact("e1", 200, B, "car"),
        person,
    )
    store.apply("d1", ACTOR, "facts", tuple(map(Put, facts)), AT)

    for changes in ((), (Delete(PositionFact, person.id),)):
        if changes:
            store.apply("d1", ACTOR, "facts", changes, AT)
        records = store.records("d1", basis=None if indexed else store.last_seq("d1"))
        route = actual_routes(records, 250)["e1"]
        assert route.distance_m == 1112
        assert day_state(records, {}, 250, 1).engineers["e1"].position == B
    store.close()


@pytest.mark.parametrize("indexed", [True, False])
def test_latest_non_car_position_keeps_emergency_marks_without_combining_distances(tmp_path, indexed):
    store = open_store(tmp_path, ())
    c = Point(55.72, 37.60)
    facts = (
        Day("d1", "2026-10-20"),
        Engineer("e1", "Иван", "car"),
        PositionFact("e1", 100, A),
        PositionFact("e1", 200, B, "emergency-dispatch"),
        PositionFact("e1", 300, A, "car"),
        PositionFact("e1", 400, c),
        PositionFact("e1", 400, A, "emergency-dispatch"),
        PositionFact("e1", 450, A, "car"),
    )
    store.apply("d1", ACTOR, "facts", tuple(map(Put, facts)), AT)
    records = store.records("d1", basis=None if indexed else store.last_seq("d1"))

    assert day_state(records, {}, 350, 1).engineers["e1"].position == B
    assert actual_routes(records, 350)["e1"].distance_m == 0
    assert day_state(records, {}, 450, 1).engineers["e1"].position == c
    assert actual_routes(records, 450)["e1"].distance_m == 2224
    store.close()
