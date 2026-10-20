from dataclasses import replace

from planner.kernel.records import Day, Point, PositionFact
from planner.kernel.runtime import commands
from tests.kernel.runtime.world import DAY, PLAN


def test_each_selected_running_day_gets_facts_and_automatic_processing(world, monkeypatch):
    first = replace(DAY, fields={"clock_s": 30000})
    second = Day(id="d2", date="2026-10-18", fields={"clock_s": 35000})
    old = Day(id="old", date=first.date)
    future = Day(id="future", date="2026-10-20")
    first = replace(first, run_of=old.id)
    world.store.day_list = (old, first, second, future)
    for item in world.store.day_list:
        world.store.put(item.id, item, replace(PLAN, id=f"plan-{item.id}", day_id=item.id, status="selected"))
    world.store.put(second.id, PositionFact("e1", 32000, Point(55.75, 37.6)))
    pulled, automatic = [], []

    def source(since_s, until_s, view):
        pulled.append((view.day.day_id, since_s, until_s))
        return [PositionFact("e1", until_s - 1, Point(55.75, 37.6))]

    world.add("field-sources", "edit.field", source)
    monkeypatch.setattr(commands, "_automatic", lambda runtime, runner, day, plan, at_s: automatic.append((day.id, plan.id, at_s)))
    runner = commands.operations(world.runtime)
    since = commands.tick(world.runtime, {}, runner)

    assert since == {first.id: 30000, second.id: 35000}
    assert pulled == [(first.id, 0, 30000), (second.id, 32001, 35000)]
    assert automatic == [(first.id, f"plan-{first.id}", 30000), (second.id, f"plan-{second.id}", 35000)]
    assert world.store.records(first.id).all(PositionFact)[0].at_s == 29999
    assert world.store.records(second.id).all(PositionFact)[-1].at_s == 34999
    world.store.put(second.id, replace(second, fields={"clock_s": 36000}))
    world.store.day_list = (old, first, replace(second, fields={"clock_s": 36000}), future)

    assert commands.tick(world.runtime, since, runner) == {first.id: 30000, second.id: 36000}
    assert pulled[-1] == (second.id, 35000, 36000)
    assert len(pulled) == 3
