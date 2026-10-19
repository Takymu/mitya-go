import os
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from planner.kernel.manifest import validate_manifest
from planner.kernel.runtime import loader
from planner.kernel.settings import KernelSettings, Layer
from planner.kernel.vocabulary import Instance, OrderSpec, RouteSpec, Search, TravelMatrix
from planner.plugins import engine_external
from planner.plugins.engine_external import HttpEngine, ProcessEngine
from tests.kernel.fakes import FakeView

FAKE = Path(__file__).with_name("fake_vrp.py")
SEARCH = Search(time_limit_s=8, no_improve_s=1, seed=0)


def fake(mode):
    return f"{sys.executable} {FAKE} {mode}"


def view(command="vrp", **settings):
    return FakeView(settings={"command": command, **settings}, kernel=KernelSettings(time_limit_s=8))


def line(*positions):
    time = tuple(tuple(abs(a - b) for b in positions) for a in positions)
    return TravelMatrix(time_min=time, distance_m=tuple(tuple(1000 * value for value in row) for row in time))


def toy(orders=3, search=SEARCH):
    nodes = range(1, orders + 1)
    specs = tuple(OrderSpec(id=f"o{node}", node=node, service_min=10, drop={"main": 1000}) for node in nodes)
    routes = (RouteSpec(id="e1", mode="car", start_node=0), RouteSpec(id="e2", mode="car", start_node=0))
    travel = {"car": line(0, *nodes)}
    return Instance(id="toy", travel=travel, orders=specs, routes=routes, search=search)


def test_the_process_answer_is_the_solution_and_its_lines_are_progress():
    seen = []

    solution = ProcessEngine().solve(toy(), seen.append, view(fake("greedy")))

    assert solution.routes == {"e1": ("o1", "o2", "o3"), "e2": ()}
    assert [item.routes for item in seen] == [solution.routes]


def reason(error):
    found = error.value.args[0]
    return found.key, found.params


def test_an_empty_instance_is_answered_without_starting_the_solver():
    solution = ProcessEngine().solve(toy(orders=0), lambda _: None, view("no-such-vrp"))

    assert solution.routes == {}


def test_the_budget_is_capped_by_the_engine_and_lower_when_replanning():
    assert ProcessEngine().solve(toy(), lambda _: None, view(fake("greedy"))).stats["time_limit_s"] == 8
    assert ProcessEngine().solve(toy(), lambda _: None, view(fake("greedy"), time_cap_s=6)).stats["time_limit_s"] == 6
    replanning = replace(view(fake("greedy")), replanning=True)
    assert ProcessEngine().solve(toy(), lambda _: None, replanning).stats["time_limit_s"] == 5


def test_threads_stay_within_the_processors_of_the_process():
    solution = ProcessEngine().solve(toy(), lambda _: None, view(fake("greedy"), threads=64))

    assert 1 <= solution.stats["threads"] <= len(os.sched_getaffinity(0))


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("exit", ("engine-external.exit", {"code": 3})),
        ("islands", ("engine-external.islands", {})),
        ("silent", ("engine-external.no-answer", {})),
        ("stranger", ("kernel.solution.order", {"order": "stranger"})),
        ("late", ("kernel.solution.order", {"order": "stranger"})),
        ("huge", ("kernel.solution.size", {"max_mb": 16})),
    ],
)
def test_a_failed_or_wrong_answer_raises_a_reason_for_the_kernel(mode, expected):
    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(fake(mode)))

    assert reason(error) == expected


def test_a_line_over_the_size_limit_is_refused_before_it_ends():
    started = time.monotonic()

    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(fake("flood")))

    assert reason(error) == ("kernel.solution.size", {"max_mb": 16})
    assert time.monotonic() - started < 5


def test_the_log_gets_the_tail_of_a_huge_stderr(caplog):
    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(fake("loud")))

    assert reason(error) == ("engine-external.exit", {"code": 3})
    assert caplog.messages[-1].endswith("boom")


def test_cancel_stops_the_solver_and_takes_its_best_answer():
    cancel = threading.Event()

    solution = ProcessEngine().solve(toy(), lambda _: cancel.set(), replace(view(fake("wait")), cancel=cancel))

    assert solution.routes == {"e1": ("o1", "o2", "o3"), "e2": ()}


def test_a_solver_that_ignores_cancel_is_killed_after_its_budget():
    started = time.monotonic()

    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(fake("stuck"), time_cap_s=1, exit_margin_s=0))

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})
    assert time.monotonic() - started < 5


def test_a_line_cut_by_the_kill_after_the_budget_is_not_a_wrong_answer():
    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(fake("cut"), time_cap_s=1, exit_margin_s=0))

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})


@pytest.fixture
def wrapped(tmp_path):
    script = tmp_path / "vrp.sh"
    script.write_text(f'#!/bin/sh\n{sys.executable} {FAKE} "$@"\necho done\n', encoding="utf-8")
    script.chmod(0o755)
    return lambda mode: f"{script} {mode}"


def test_a_solver_behind_a_wrapper_is_killed_after_its_budget(wrapped):
    started = time.monotonic()

    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view(wrapped("stuck"), time_cap_s=1, exit_margin_s=0))

    assert reason(error) == ("engine-external.timeout", {"seconds": 1})
    assert time.monotonic() - started < 5


def test_cancel_reaches_a_solver_behind_a_wrapper(wrapped):
    cancel = threading.Event()
    started = time.monotonic()

    solution = ProcessEngine().solve(toy(), lambda _: cancel.set(), replace(view(wrapped("wait")), cancel=cancel))

    assert solution.routes == {"e1": ("o1", "o2", "o3"), "e2": ()}
    assert time.monotonic() - started < 5


def load(tmp_path, **settings):
    deployer = Layer(name="deployer", settings={"engine-external": settings})
    return loader.load(("engine-external",), deployer, tmp_path / "data", tmp_path / "cache")


def test_the_manifest_is_valid_and_the_loader_enables_the_engine_when_the_solver_is_found(tmp_path):
    registry = load(tmp_path, command=fake("greedy"))

    assert validate_manifest(engine_external.MANIFEST) == ()
    assert registry.statuses["engine-external"].enabled
    assert isinstance(registry.at("engine")[0].value, ProcessEngine)
    assert registry.supports["engine-external"].features == {
        "order-window", "route-window", "allowed", "capacity", "drop-price", "pair-price", "leg-price",
        "distance-price", "fixed-price", "soft-start-upper", "soft-route-end", "break", "load-spread",
        "zone-return", "first-visit", "initial-solution",
    }


def test_without_the_solver_the_plugin_is_off_with_a_reason(tmp_path):
    status = load(tmp_path, command="no-such-vrp --fast").statuses["engine-external"]

    assert not status.enabled
    assert [(item.key, item.params) for item in status.reasons] == [
        ("engine-external.not-found", {"command": "no-such-vrp --fast"})
    ]


def test_with_an_address_the_engine_goes_over_http_and_needs_no_command(tmp_path):
    registry = load(tmp_path, command="no-such-vrp", url="http://solver:8080")

    assert isinstance(registry.at("engine")[0].value, HttpEngine)


@pytest.mark.parametrize(
    "url",
    [
        "htps://solver.example",
        "solver.example:8443",
        "https://",
        "http://solver:port",
        "http://svc:secret@solver:8080",
        "http://solver/api?token=secret",
    ],
)
def test_an_address_other_than_plain_http_or_https_turns_the_plugin_off(tmp_path, url):
    status = load(tmp_path, url=url).statuses["engine-external"]

    assert not status.enabled
    assert [item.key for item in status.reasons] == ["kernel.plugin.settings"]
