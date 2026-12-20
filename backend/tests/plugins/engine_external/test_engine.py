import os
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from planner.kernel.manifest import validate_manifest
from planner.kernel.runtime import loader
from planner.kernel.settings import KernelSettings, Layer, deployer_keys, merge_layers
from planner.kernel.vocabulary import Instance, OrderSpec, RouteSpec, Search, Supports, TravelMatrix, exceeded_limit
from planner.plugins import engine_external
from planner.plugins.engine_external import HttpEngine, ProcessEngine, engine
from tests.kernel.fakes import FakeView
from tests.plugins.engine_external import fake_vrp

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


LONG = toy(search=Search(time_limit_s=60, no_improve_s=1, seed=0))


def budget(settings, replanning=False):
    view_ = replace(view(fake("greedy"), **settings), replanning=replanning)
    return ProcessEngine().solve(LONG, lambda _: None, view_).stats["time_limit_s"]


def test_without_a_cap_the_solver_gets_the_whole_kernel_budget():
    assert budget({}) == 60
    assert budget({}, replanning=True) == 60


def test_a_deployer_cap_limits_the_budget_and_the_replan_cap_applies_after_an_event():
    caps = {"time_cap_s": 25, "replan_cap_s": 7}

    assert budget(caps) == 25
    assert budget(caps, replanning=True) == 7
    assert budget({"time_cap_s": 90}) == 60


def test_a_variant_cannot_lift_the_deployer_caps():
    locked = {"engine-external": deployer_keys(engine.Settings.model_json_schema())}
    caps = {"time_cap_s": 30, "replan_cap_s": 10}
    layers = [
        Layer(name="deployer", settings={"engine-external": caps}),
        Layer(name="plan", settings={"engine-external": {"time_cap_s": 600, "replan_cap_s": 600, "threads": 2}}),
    ]

    assert merge_layers(layers, locked).settings == {"engine-external": {"threads": 2}}


def test_threads_stay_within_the_processors_of_the_process():
    solution = ProcessEngine().solve(toy(), lambda _: None, view(fake("greedy"), threads=64))

    available = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    assert 1 <= solution.stats["threads"] <= available


@pytest.mark.parametrize(
    ("own", "quotas"),
    [
        ("0::/docker/abc\n", {"cpu.max": "max 100000", "docker/abc/cpu.max": "100000 100000"}),
        (
            "4:cpu,cpuacct:/docker/abc\n0::/\n",
            {"cpu,cpuacct/docker/cpu.cfs_quota_us": "150000", "cpu,cpuacct/docker/cpu.cfs_period_us": "100000"},
        ),
    ],
)
def test_threads_stay_within_the_cpu_quota_of_the_own_cgroup_and_its_parents(tmp_path, monkeypatch, own, quotas):
    for name, text in quotas.items():
        (tmp_path / "cgroup" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "cgroup" / name).write_text(text, encoding="utf-8")
    (tmp_path / "own").write_text(own, encoding="utf-8")
    monkeypatch.setattr(engine, "OWN_CGROUP", tmp_path / "own")
    monkeypatch.setattr(engine, "CGROUP_ROOT", tmp_path / "cgroup")

    solution = ProcessEngine().solve(toy(), lambda _: None, view(fake("greedy"), threads=64))

    assert solution.stats["threads"] == 1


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


def test_cancel_drains_stdout_while_the_solver_finishes(tmp_path):
    script = tmp_path / "solver.py"
    script.write_text(
        "import signal\n"
        "import sys\n"
        "import time\n"
        "def finish(*args):\n"
        "    sys.stdout.write('progress\\n' * (1 << 17) + 'finished\\n')\n"
        "    sys.stdout.flush()\n"
        "    raise SystemExit(0)\n"
        "signal.signal(signal.SIGTERM, finish)\n"
        "print('ready', flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    cancel = threading.Event()
    seen = []

    def read(raw):
        if raw in (b"ready\n", b"finished\n"):
            seen.append(raw)
        if raw == b"ready\n":
            cancel.set()

    engine.run([sys.executable, "-u", str(script)], tmp_path, 2, 0, cancel, read)

    assert seen == [b"ready\n", b"finished\n"]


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


def test_the_manifest_is_valid_and_the_engine_supports_what_the_solver_reports(tmp_path):
    registry = load(tmp_path, command=fake("greedy"))
    emergency_drop = OrderSpec(id="o1", node=1, service_min=10, drop={"main": 12 * 10**11})
    emergency = toy(orders=1).model_copy(update={"orders": (emergency_drop,)})

    assert validate_manifest(engine_external.MANIFEST) == ()
    assert registry.statuses["engine-external"].enabled
    assert isinstance(registry.at("engine")[0].value, ProcessEngine)
    assert registry.supports["engine-external"] == Supports.model_validate(fake_vrp.SUPPORTS)
    assert exceeded_limit("engine-external", emergency, registry.supports["engine-external"]) is None


def test_a_solver_that_does_not_report_its_support_keeps_the_manifest_support(tmp_path):
    registry = load(tmp_path, command=fake("exit"))

    assert registry.statuses["engine-external"].enabled
    assert registry.supports["engine-external"] == engine_external.MANIFEST.supports


def test_a_feature_this_kernel_does_not_know_is_dropped_from_the_reported_support(tmp_path):
    registry = load(tmp_path, command=fake("newer"))

    assert registry.statuses["engine-external"].enabled
    assert registry.supports["engine-external"] == Supports.model_validate(fake_vrp.SUPPORTS)


def test_a_flood_from_supports_is_cut_without_waiting_for_the_timeout(tmp_path):
    started = time.monotonic()

    registry = load(tmp_path, command=fake("flood"))

    assert registry.supports["engine-external"] == engine_external.MANIFEST.supports
    assert time.monotonic() - started < 5


def test_a_hung_supports_behind_a_wrapper_is_killed_with_the_wrapper(tmp_path, monkeypatch, wrapped):
    alive = tmp_path / "alive"
    monkeypatch.setenv("FAKE_VRP_ALIVE", str(alive))
    monkeypatch.setattr(engine_external, "SUPPORTS_TIMEOUT_S", 0.5)

    registry = load(tmp_path, command=wrapped("stuck"))
    time.sleep(1.5)

    assert registry.supports["engine-external"] == engine_external.MANIFEST.supports
    assert not alive.exists()


def test_without_the_solver_the_plugin_is_off_with_a_kernel_reason(tmp_path):
    status = load(tmp_path, command="no-such-vrp --fast").statuses["engine-external"]

    assert not status.enabled
    assert [(item.key, item.params) for item in status.reasons] == [
        ("kernel.plugin.missing", {"plugin": "engine-external"})
    ]


def test_a_solver_path_with_a_space_from_the_environment_is_found(tmp_path, monkeypatch):
    solver = tmp_path / "my solvers" / "vrp"
    solver.parent.mkdir()
    solver.write_text("#!/bin/sh\n")
    solver.chmod(0o755)
    monkeypatch.setenv("PLANNER_VRP_BIN", str(solver))

    assert engine.found(engine.solver_command("vrp"))


def test_a_solver_gone_after_the_load_gives_the_kernel_a_reason():
    with pytest.raises(ValueError) as error:
        ProcessEngine().solve(toy(), lambda _: None, view("no-such-vrp --fast"))

    assert reason(error) == ("engine-external.not-found", {"command": "no-such-vrp --fast"})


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
