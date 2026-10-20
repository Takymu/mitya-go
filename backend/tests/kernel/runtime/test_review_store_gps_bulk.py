from planner.kernel.changes import Actor, Put
from planner.kernel.records import Day, Point, PositionFact
from planner.kernel.runtime import store as storage


ACTOR = Actor("session", "s1")
AT = "2026-10-20T09:00:00+03:00"


def test_reverse_ordered_gps_batches_and_restart_build_distances_once(tmp_path, monkeypatch):
    calls = 0
    original = storage._haversine_m

    def measured(a, b):
        nonlocal calls
        calls += 1
        return original(a, b)

    monkeypatch.setattr(storage, "_haversine_m", measured)
    store = storage.open_store(tmp_path, ())
    count = 200
    facts = [PositionFact("e1", at, Point(55.7 + at / 100_000, 37.6)) for at in range(count)]
    store.apply("d1", ACTOR, "import", (Put(Day("d1", "2026-10-20")),), AT)

    for batch in (facts[count // 2 :], facts[: count // 2]):
        calls = 0
        store.apply("d1", ACTOR, "gps", tuple(Put(fact) for fact in reversed(batch)), AT)
        route = storage.actual_routes(store.records("d1"), count)["e1"]
        assert calls <= count
        assert route.distance_m > 0
    expected = storage.actual_routes(store.records("d1"), count)
    store.save()
    store.close()
    calls = 0

    reopened = storage.open_store(tmp_path, ())

    assert storage.actual_routes(reopened.records("d1"), count) == expected
    assert calls <= count
    reopened.close()
