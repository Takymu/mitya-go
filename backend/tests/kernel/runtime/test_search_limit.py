import json
import sys
import threading
import time
from dataclasses import dataclass

import pytest

from planner.kernel.vocabulary import Supports
from tests.kernel.runtime import test_end_to_end as end_to_end
from tests.kernel.runtime.test_compute_operation import serve
from tests.kernel.runtime.test_end_to_end import DAY, PLUGINS, Greedy, module

runtime = end_to_end.runtime
STEPS = (0.2, 0.6, 0.4, 0.8)
LIMITED = {"key": "kernel.search.limited", "params": {"seconds": 1}}
SLOW_PLUGINS = [*(plugin for plugin in PLUGINS if plugin != "toy-engine"), "toy-slow"]


@dataclass(frozen=True)
class Slow:
    started: threading.Event

    def solve(self, instance, progress, view):
        """Ищет весь бюджет, ход скачет назад на третьем шаге."""
        self.started.set()
        pause = instance.search.time_limit_s / len(STEPS)
        for fraction in STEPS:
            view.report(fraction)
            if view.cancel.wait(pause):
                break
        return Greedy().solve(instance, progress, view)


@pytest.fixture
def searching(monkeypatch):
    started = threading.Event()
    slow = module(
        "toy-slow",
        lambda api: api.add("engine", Slow(started)),
        provides=("engine",),
        requires=("instance", "travel-time"),
        supports=Supports(features=frozenset({"order-window", "route-window", "drop-price"})),
    )
    monkeypatch.setitem(sys.modules, slow.__name__, slow)
    return started


@pytest.fixture
def client(runtime):
    return serve(runtime)


def compute(client, plugins, seconds, while_running=None):
    """Состояния операции kernel.compute от запуска до конца."""
    args = {"plugins": plugins, "settings": {"kernel": {"time_limit_s": seconds}}}
    body = {"name": "kernel.compute", "day_id": DAY.id, "request_id": "c1", "args": args}
    states = [client.post("/api/operations/kernel.compute", json=body).json()]
    if while_running:
        while_running(states[0]["id"])
    deadline = time.monotonic() + seconds + 5
    while states[-1]["state"] == "running" and time.monotonic() < deadline:
        time.sleep(0.005)
        states.append(client.get(f"/api/operations/{states[0]['id']}").json())
    return states


def plan_notes(client, state):
    plan_id = json.loads(state["result"])["plan_id"]
    shown = client.post("/api/queries/kernel.plan", json={"day_id": DAY.id, "plan_id": plan_id}).json()
    return shown["plan"]["notes"]


def test_a_search_that_runs_to_the_deadline_is_noted_in_the_plan_and_the_operation(client, searching):
    end = compute(client, SLOW_PLUGINS, 1)[-1]

    assert end["state"] == "done"
    assert LIMITED in plan_notes(client, end)
    assert end["message"] == LIMITED


def test_a_compute_replayed_after_a_restart_keeps_the_limit_note(runtime, client, searching):
    first = compute(client, SLOW_PLUGINS, 1)[-1]

    replayed = compute(serve(runtime), SLOW_PLUGINS, 1)[-1]

    assert replayed["state"] == "done" and replayed["result"] == first["result"]
    assert replayed["message"] == LIMITED


def test_the_limit_note_states_only_the_time_limit(client):
    words = {lang: client.get(f"/api/i18n/{lang}").json()["kernel"]["search.limited"] for lang in ("ru", "en")}

    assert words == {
        "ru": "Поиск остановлен по пределу времени {seconds} с",
        "en": "The search stopped at the time limit of {seconds} s",
    }


def test_a_search_that_ends_early_has_no_limit_note(client):
    end = compute(client, list(PLUGINS), 1)[-1]

    assert end["state"] == "done"
    assert all(note["key"] != "kernel.search.limited" for note in plan_notes(client, end))
    assert end["message"]["key"] == "kernel.operation.done"


def test_operation_progress_never_goes_back_and_ends_at_one(client, searching):
    states = compute(client, SLOW_PLUGINS, 1)

    progress = [state["progress"] or 0 for state in states]
    assert 0.6 in progress
    assert progress == sorted(progress) and progress[-1] == 1


def test_a_cancel_during_the_search_ends_cancelled_without_a_commit(runtime, client, searching):
    def cancel(operation_id):
        searching.wait(5)
        client.post(f"/api/operations/{operation_id}/cancel")

    end = compute(client, SLOW_PLUGINS, 5, while_running=cancel)[-1]

    assert end["state"] == "cancelled"
    assert all(entry.action != "kernel.commit" for entry in runtime.store.journal(DAY.id))
