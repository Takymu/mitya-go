import csv
import importlib.util
import json
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "run_budgets.py"
spec = importlib.util.spec_from_file_location("run_budgets", TOOL)
run_budgets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_budgets)

LABEL = {"key": "kernel.metric", "params": {}}
COMPUTE = "/api/operations/kernel.compute"


def plan_view(metrics, notes=()):
    return {
        "metrics": [{"key": key, "value": value, "label": LABEL} for key, value in metrics.items()],
        "plan": {"engine": "engine-ortools@1", "seed": 42, "time_limit_s": 20, "notes": [{"key": n} for n in notes]},
    }


def test_rows_keep_budget_measured_time_and_lexicographic_metrics(tmp_path):
    first = plan_view(
        {"kernel.distance": 9000, "kernel.engineers": 3, "kernel.placed": 10, "coverage-tiers.emergency": 2},
        notes=("travel-roads.fallback", "kernel.window.closed"),
    )
    second = plan_view({"kernel.distance": 8000, "kernel.engineers": 3, "kernel.placed": 11})

    rows = [
        run_budgets.build_row("demo", 20, 42, 21.456, first),
        run_budgets.build_row("demo", 60, 42, 61.0, second) | {"plan_time_limit_s": 60},
    ]

    assert list(rows[0])[5:] == [
        "elapsed_s",
        "emergency",
        "placed",
        "engineers",
        "distance_m",
        "engine",
        "plan_seed",
        "plan_time_limit_s",
        "notes",
    ]
    assert rows[0]["elapsed_s"] == 21.46 and rows[0]["notes"] == "travel-roads.fallback kernel.window.closed"
    assert "emergency" not in rows[1] and rows[1]["placed"] == 11
    assert all(row["time_limit_s"] == row["no_improve_s"] == row["budget_s"] for row in rows)
    run_budgets.write_table(tmp_path, rows)
    table = list(csv.DictReader((tmp_path / "budgets.csv").open(encoding="utf-8")))
    assert [row["emergency"] for row in table] == ["2", ""]


def operation(operation_id, result, state="done"):
    return {"id": operation_id, "state": state, "message": None, "result": json.dumps(result)}


@pytest.fixture
def server(monkeypatch):
    calls = []
    busy = set()

    def handle(request):
        calls.append(request)
        path = request.url.path
        computes = sum(call.url.path == COMPUTE for call in calls)
        if path.startswith("/api/imports/"):
            return httpx.Response(200, json=operation("import", {"day_id": "day"}))
        if path == COMPUTE and computes in busy:
            return httpx.Response(422, json={"reasons": []})
        if path == COMPUTE:
            return httpx.Response(200, json=operation(f"compute-{computes}", {"plan_id": f"plan-{computes}"}))
        if path == "/api/queries/kernel.plan":
            return httpx.Response(200, json=plan_view({"kernel.placed": 10}))
        if path == "/api/plugins":
            return httpx.Response(200, json=[{"manifest": {"id": "engine-ortools"}, "enabled": True}])
        return httpx.Response(200, json={})

    monkeypatch.setattr(run_budgets.httpx, "Client", partial(httpx.Client, transport=httpx.MockTransport(handle)))
    return SimpleNamespace(calls=calls, busy=busy)


def run(out, *extra):
    run_budgets.main(["--url", "http://budget.test", "--days", "demo", "--env", "host", "--out", str(out), *extra])


def run_throwaway(out, *extra):
    run(out, "--throwaway-store", *extra)


def test_finished_rows_and_env_stay_on_disk_when_a_later_compute_fails(server, tmp_path):
    server.busy.add(3)

    with pytest.raises(httpx.HTTPStatusError):
        run_throwaway(tmp_path, "--budgets", "20,60,120")

    table = list(csv.DictReader((tmp_path / "budgets.csv").open(encoding="utf-8")))
    assert [row["budget_s"] for row in table] == ["20", "60"]
    assert len(json.loads((tmp_path / "budgets.json").read_text(encoding="utf-8"))) == 2
    assert "env: host" in (tmp_path / "env.txt").read_text(encoding="utf-8").splitlines()


def test_repeated_budget_starts_a_new_compute_instead_of_replaying_the_earlier_one(server, tmp_path):
    run_throwaway(tmp_path, "--budgets", "60,60")

    request_ids = [json.loads(call.content)["request_id"] for call in server.calls if call.url.path == COMPUTE]
    assert len(request_ids) == len(set(request_ids)) == 2


def test_timed_out_operation_is_cancelled_on_the_server(server):
    with run_budgets.httpx.Client(base_url="http://budget.test") as client, pytest.raises(TimeoutError):
        run_budgets.finished(client, operation("compute-1", None, state="running"), -1)

    assert [(call.method, call.url.path) for call in server.calls] == [("POST", "/api/operations/compute-1/cancel")]


def test_env_marks_commit_cpus_and_scenario_hashes_as_client_side(server, tmp_path):
    run_throwaway(tmp_path, "--budgets", "20")

    env = dict(line.split(": ", 1) for line in (tmp_path / "env.txt").read_text(encoding="utf-8").splitlines())
    assert {"client commit", "client cpus", "client sha256 demo.json"} <= env.keys()
    assert env["client dirty"] in ("yes", "no") and env["plugins"] == "engine-ortools=on"
    assert not {"commit", "cpus", "sha256 demo.json"} & env.keys()


def test_second_run_into_the_same_folder_keeps_the_earlier_evidence(server, tmp_path):
    (tmp_path / "env.txt").write_text("env: host\n", encoding="utf-8")

    with pytest.raises(SystemExit):
        run_throwaway(tmp_path, "--budgets", "20", "--env", "docker")

    assert (tmp_path / "env.txt").read_text(encoding="utf-8") == "env: host\n"
    assert not (tmp_path / "budgets.csv").exists() and server.calls == []


def test_benchmark_days_go_only_into_a_store_named_throwaway(server, tmp_path):
    with pytest.raises(SystemExit):
        run(tmp_path, "--budgets", "20")

    assert server.calls == [] and not any(tmp_path.iterdir())
