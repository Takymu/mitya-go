import threading
from dataclasses import dataclass, replace
from typing import Any

from planner.kernel.evaluation import Evaluation
from planner.kernel.records import Event
from planner.kernel.runtime import day
from planner.kernel.runtime.store import open_store
from tests.kernel.runtime.test_calculation import computed, runtime, stored  # noqa: F401
from tests.kernel.runtime.test_end_to_end import DAY, DISPATCHER


@dataclass
class Forgetful:
    """Хранилище, у которого нет оценки плана forget: так проверяется промах кэша."""

    store: Any
    forget: str

    def cached(self, plan_id, version):
        return None if plan_id == self.forget else self.store.cached(plan_id, version)

    def __getattr__(self, name):
        return getattr(self.store, name)


def preview_of(runtime):
    selected = computed(runtime)
    day.select(runtime, DISPATCHER, selected.id)
    delay = Event(id="late-e1", at=600, kind="engineer-delayed", data={"engineer_id": "e1", "minutes": 30})
    return computed(runtime, base_id=selected.id, events=(delay,))


def test_a_cache_miss_gives_the_schedule_that_was_cached_at_commit(runtime):
    preview = preview_of(runtime)
    forgetful = replace(runtime, store=Forgetful(runtime.store, preview.id))

    again = day.schedule(forgetful, runtime.store.records(DAY.id, preview.id), preview)

    assert [visit.order_id for visit in again.routes["e1"].visits if visit.frozen] == ["o1", "o3"]
    assert again == runtime.store.cached(preview.id, preview.version)


def test_a_cache_miss_waits_for_a_command_that_holds_the_queue(runtime):
    preview = preview_of(runtime)
    forgetful = replace(runtime, store=Forgetful(runtime.store, preview.id))
    held, release, done = threading.Event(), threading.Event(), []

    def command():
        with day.QUEUE:
            held.set()
            release.wait(5)

    threading.Thread(target=command).start()
    held.wait(5)
    reader = threading.Thread(
        target=lambda: done.append(day.schedule(forgetful, runtime.store.records(DAY.id), preview))
    )
    reader.start()
    reader.join(0.3)
    waited = list(done)
    release.set()
    reader.join(5)

    assert waited == [] and len(done) == 1


def test_a_cached_schedule_is_never_replaced_by_another(tmp_path):
    store = open_store(tmp_path, ())
    first, other = Evaluation(routes={}, unassigned=("o1",)), Evaluation(routes={}, unassigned=("o2",))

    store.cache("p1", 1, first)
    store.cache("p1", 1, other)
    store.save()

    assert store.cached("p1", 1) == first
    store.close()
    assert open_store(tmp_path, ()).cached("p1", 1) == first
