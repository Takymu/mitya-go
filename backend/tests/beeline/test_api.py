"""HTTP API (DESIGN.md §13) — полный путь сценария защиты через сеть."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from planner.api.app import app
from planner.infra import scenario_store
from planner_beeline.paths import SCENARIOS_DIR

FAST = {"objective": "min_workers", "time_limit_s": 3}


@pytest.fixture(scope="module")
def client():
    if not scenario_store.load_all(SCENARIOS_DIR):
        pytest.skip("сценарии ещё не собраны")
    return TestClient(app)


@pytest.fixture(scope="module")
def plan(client):
    response = client.post("/api/plans", json={"scenario_id": "demo", "params": FAST})
    assert response.status_code == 200, response.text
    return response.json()


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["scenarios"] >= 3


def test_scenarios_list_puts_demo_first(client):
    body = client.get("/api/scenarios").json()
    assert body[0]["id"] == "demo", "с демо начинается защита"
    for item in body:
        assert item["jobs"] > 0 and item["workers"] > 0
        assert item["base"]


def test_scenario_has_coordinates_and_workers(client):
    scenario = client.get("/api/scenarios/demo").json()
    assert scenario["base"]["lat"] and scenario["base"]["lon"]
    assert all(job["lat"] and job["lon"] for job in scenario["jobs"])
    assert len(scenario["workers"]) >= 10
    assert scenario["events"], "у демо-сценария должны быть заготовки событий"


def test_unknown_scenario_gives_readable_error(client):
    response = client.get("/api/scenarios/нет-такого")
    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


def test_unknown_api_path_is_not_swallowed_by_the_spa(client):
    """Опечатка в адресе должна дать понятный 404, а не страницу интерфейса."""
    response = client.get("/api/нет-такого-метода")
    assert response.status_code == 404
    assert "application/json" in response.headers.get("content-type", "")


def test_domains_describe_what_the_core_found(client):
    """Ядро перечисляет предметные области и их возможности, не зная о них заранее."""
    domains = {item["id"]: item for item in client.get("/api/domains").json()}
    beeline = domains["beeline"]
    assert beeline["modes"] == {
        "car": "автомобиль",
        "bike": "велосипед",
        "foot": "пешком",
        "public": "общественный транспорт",
    }
    assert beeline["vocabulary"]["job"]["nom"] == "заявка"
    assert [c["code"] for c in beeline["priority_classes"] if c["asap"]] == ["emergency"]
    assert all(beeline["features"].values()), "у билайна есть все необязательные возможности"
    assert "км/ч" in beeline["travel_model"]

    assert client.get("/api/domains/beeline").json()["id"] == "beeline"
    missing = client.get("/api/domains/плиточники")
    assert missing.status_code == 404 and "нет предметной области" in missing.json()["detail"]


# ---------------------------------------------------------------- планы


def test_plan_returns_both_variants_and_comparison(plan):
    assert plan["optimized"]["kind"] == "optimized"
    assert plan["baseline"]["kind"] == "baseline"
    keys = [row["key"] for row in plan["comparison"]]
    # Две обязательные метрики ТЗ §2.3 идут первыми.
    assert keys[:2] == ["workers_used", "distance_total_km"]


def test_plan_beats_baseline_on_demo(plan):
    """Ради этого демо-набор и подбирался: выигрыш по обеим обязательным метрикам."""
    ours = plan["optimized"]["metrics"]
    base = plan["baseline"]["metrics"]
    assert ours["assigned"] > base["assigned"]
    assert ours["workers_used"] <= base["workers_used"]
    assert ours["distance_per_job_km"] < base["distance_per_job_km"]


def test_plan_has_explanations(plan):
    optimized = plan["optimized"]
    assert optimized["plan_explanation"]
    assert len(optimized["explanations"]) == optimized["metrics"]["assigned"]
    assert optimized["route_explanations"]


def test_every_job_is_assigned_or_explained(plan):
    optimized = plan["optimized"]
    assigned = {s["job_id"] for r in optimized["routes"] for s in r["stops"]}
    explained = {u["job_id"] for u in optimized["unassigned"]}
    all_jobs = {o["id"] for o in plan["scenario"]["jobs"]}
    assert assigned | explained == all_jobs


def test_plan_can_be_fetched_again(client, plan):
    plan_id = plan["optimized"]["id"]
    again = client.get(f"/api/plans/{plan_id}").json()
    assert again["optimized"]["metrics"] == plan["optimized"]["metrics"]


def test_unknown_plan_gives_readable_error(client):
    response = client.get("/api/plans/нет-такого")
    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


def test_unknown_scenario_in_plan_request(client):
    response = client.post("/api/plans", json={"scenario_id": "zzz", "params": FAST})
    assert response.status_code == 404


# -------------------------------------------------------------- события


def test_cancel_event_produces_diff(client, plan):
    plan_id = plan["optimized"]["id"]
    target = next(
        s["job_id"]
        for r in plan["optimized"]["routes"]
        for s in r["stops"]
        if s["arrival"] > "11:10"
    )
    response = client.post(
        f"/api/plans/{plan_id}/events",
        json={"type": "job_cancelled", "time": "11:10", "job_id": target},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan"]["id"] != plan_id, "перепланирование создаёт новый план"
    assert body["plan"]["parent_plan_id"] == plan_id
    assert target in body["diff"]["removed"]
    assert body["diff"]["summary"]
    assert body["diff"]["locked_stops"] > 0


def test_urgent_event_is_scheduled(client, plan):
    plan_id = plan["optimized"]["id"]
    anchor = plan["scenario"]["jobs"][0]
    payload = {
        "type": "job_added",
        "time": "12:30",
        "job": {
            "id": "API-SOS-1",
            "address": "тестовая авария",
            "lat": anchor["lat"],
            "lon": anchor["lon"],
            "skill": "emergency",
            "service_min": 80,
            "window_start": "12:30",
            "window_end": "23:59",
            "priority": "urgent",
        },
    }
    response = client.post(f"/api/plans/{plan_id}/events", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert "API-SOS-1" in body["diff"]["added"]


def test_urgent_job_stays_usable_after_replanning(client):
    """Регрессия: заявка, добавленная событием, должна быть полноценной.

    Индексация точек строится по составу сценария; если переиспользовать
    ту, что была до события, новая заявка окажется «неизвестной» —
    ручное переназначение вернёт 404, а проверка плана молча её выбросит.
    """
    created = client.post("/api/plans", json={"scenario_id": "demo", "params": FAST}).json()
    plan_id = created["optimized"]["id"]
    anchor = created["scenario"]["jobs"][0]
    payload = {
        "type": "job_added",
        "time": "12:30",
        "job": {
            "id": "REGRESS-1",
            "address": "авария после события",
            "lat": anchor["lat"],
            "lon": anchor["lon"],
            "skill": "emergency",
            "service_min": 80,
            "window_start": "12:30",
            "window_end": "23:59",
            "priority": "urgent",
        },
    }
    replanned = client.post(f"/api/plans/{plan_id}/events", json=payload)
    assert replanned.status_code == 200, replanned.text
    new_plan = replanned.json()["plan"]
    new_id = new_plan["id"]

    assigned = {s["job_id"] for r in new_plan["routes"] for s in r["stops"]}
    explained = {u["job_id"] for u in new_plan["unassigned"]}
    assert "REGRESS-1" in assigned | explained, "новая заявка не должна пропадать из плана"

    card = client.get(f"/api/plans/{new_id}/explain/REGRESS-1")
    assert card.status_code == 200, card.text

    response = client.post(
        f"/api/plans/{new_id}/manual", json={"job_id": "REGRESS-1", "worker_id": None}
    )
    assert response.status_code == 200, response.text
    body = response.json()["optimized"]
    assert any(u["job_id"] == "REGRESS-1" for u in body["unassigned"])
    covered = {s["job_id"] for r in body["routes"] for s in r["stops"]} | {
        u["job_id"] for u in body["unassigned"]
    }
    assert len(covered) == len(response.json()["scenario"]["jobs"])


def test_worker_unavailable_event(client, plan):
    plan_id = plan["optimized"]["id"]
    victim = max(plan["optimized"]["routes"], key=lambda r: len(r["stops"]))["worker_id"]
    response = client.post(
        f"/api/plans/{plan_id}/events",
        json={"type": "worker_unavailable", "time": "13:00", "worker_id": victim},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    route = next((r for r in body["plan"]["routes"] if r["worker_id"] == victim), None)
    if route:
        assert all(stop["arrival"] <= "13:00" for stop in route["stops"])


def test_impossible_event_gives_conflict(client, plan):
    plan_id = plan["optimized"]["id"]
    started = next(
        s["job_id"]
        for r in plan["optimized"]["routes"]
        for s in r["stops"]
        if s["arrival"] <= "11:10"
    )
    response = client.post(
        f"/api/plans/{plan_id}/events",
        json={"type": "job_cancelled", "time": "11:10", "job_id": started},
    )
    assert response.status_code == 409
    assert "уже выполняется" in response.json()["detail"]


# ------------------------------------------------ ручное переназначение


def test_manual_move_to_another_worker(client):
    created = client.post("/api/plans", json={"scenario_id": "demo", "params": FAST}).json()
    plan_id = created["optimized"]["id"]
    route = next(r for r in created["optimized"]["routes"] if r["stops"])
    job_id = route["stops"][0]["job_id"]
    card = client.get(f"/api/plans/{plan_id}/explain/{job_id}").json()
    alternative = next(
        (
            worker["id"]
            for worker in created["scenario"]["workers"]
            if worker["name"] in " ".join(card["alternatives"]) and "+" in " ".join(card["alternatives"])
        ),
        None,
    )
    if alternative is None:
        pytest.skip("у заявки нет допустимых альтернатив")

    response = client.post(
        f"/api/plans/{plan_id}/manual",
        json={"job_id": job_id, "worker_id": alternative, "position": "best"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["optimized"]["metrics"]["assigned"] >= 1


def test_manual_move_to_unsuitable_worker_is_refused(client, plan):
    plan_id = plan["optimized"]["id"]
    scenario = plan["scenario"]
    job = next(o for o in scenario["jobs"] if o["skill"] == "emergency")
    wrong = next(
        (e for e in scenario["workers"] if "emergency" not in e["skills"]),
        None,
    )
    if wrong is None:
        pytest.skip("все инженеры умеют аварийные работы")
    response = client.post(
        f"/api/plans/{plan_id}/manual",
        json={"job_id": job["id"], "worker_id": wrong["id"], "position": "best"},
    )
    assert response.status_code == 422
    assert response.json()["detail"]


def test_manual_unassign(client):
    created = client.post("/api/plans", json={"scenario_id": "demo", "params": FAST}).json()
    plan_id = created["optimized"]["id"]
    job_id = next(r for r in created["optimized"]["routes"] if r["stops"])["stops"][0]["job_id"]
    response = client.post(
        f"/api/plans/{plan_id}/manual", json={"job_id": job_id, "worker_id": None}
    )
    assert response.status_code == 200, response.text
    body = response.json()["optimized"]
    assert job_id not in {s["job_id"] for r in body["routes"] for s in r["stops"]}
    removed = next(u for u in body["unassigned"] if u["job_id"] == job_id)
    assert removed["reason_code"] == "MANUAL"


def test_manual_unknown_ids(client, plan):
    plan_id = plan["optimized"]["id"]
    assert client.post(f"/api/plans/{plan_id}/manual", json={"job_id": "ZZZ"}).status_code == 404
    job_id = next(r for r in plan["optimized"]["routes"] if r["stops"])["stops"][0]["job_id"]
    response = client.post(
        f"/api/plans/{plan_id}/manual", json={"job_id": job_id, "worker_id": "E99"}
    )
    assert response.status_code == 404


# ------------------------------------------------------- объяснения и вывод


def test_explain_assigned_and_unassigned(client, plan):
    plan_id = plan["optimized"]["id"]
    assigned_id = next(r for r in plan["optimized"]["routes"] if r["stops"])["stops"][0]["job_id"]
    card = client.get(f"/api/plans/{plan_id}/explain/{assigned_id}").json()
    assert card["assigned"] is True
    assert card["checks"] and card["why"]

    if plan["optimized"]["unassigned"]:
        missing_id = plan["optimized"]["unassigned"][0]["job_id"]
        card = client.get(f"/api/plans/{plan_id}/explain/{missing_id}").json()
        assert card["assigned"] is False
        assert card["reason"]


def test_explain_unknown_job(client, plan):
    plan_id = plan["optimized"]["id"]
    assert client.get(f"/api/plans/{plan_id}/explain/ZZZ").status_code == 404


def test_export_matches_the_specification_format(client, plan):
    """ТЗ §2.4.2 перечисляет, что обязано быть в результате."""
    plan_id = plan["optimized"]["id"]
    body = client.get(f"/api/plans/{plan_id}/export").json()

    assert body["исполнители"], "по каждому исполнителю — упорядоченный список заявок"
    first = body["исполнители"][0]
    assert {"исполнитель", "пробег_км", "заявки"} <= set(first)
    visit = first["заявки"][0]
    assert {"заявка", "прибытие", "начало_работ", "пробег_км"} <= set(visit)

    итого = body["итого"]
    assert {
        "задействовано_исполнителей",
        "пробег_по_исполнителям_км",
        "суммарный_пробег_км",
    } <= set(итого)
    assert body["сравнение_с_базовым_вариантом"]
    assert body["объяснение"]
    for item in body["не_назначены"]:
        assert item["причина"]


# ------------------------------------------- число бригад (эксперты, п.12)


def test_scenarios_report_the_minimum_brigade_count(client):
    body = {
        item["id"]: item
        for item in client.get("/api/scenarios").json()
        if item["domain"] == "beeline"
    }
    assert body["demo"]["workers_min"] == 6
    assert body["yugo-vostok"]["workers_min"] > body["vostok"]["workers_min"]
    for item in body.values():
        assert item["workers_min"] <= item["workers"]


def test_plan_with_custom_brigade_count(client):
    response = client.post(
        "/api/plans", json={"scenario_id": "demo", "params": FAST, "worker_count": 8}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["scenario"]["workers"]) == 8
    assert body["optimized"]["metrics"]["workers_total"] == 8
    assert body["baseline"]["metrics"]["workers_total"] == 8, "сравнение на одном составе"
    assert body["optimized"]["metrics"]["workers_used"] <= 8


def test_custom_brigade_count_does_not_change_the_saved_scenario(client):
    before = client.get("/api/scenarios/demo").json()
    client.post("/api/plans", json={"scenario_id": "demo", "params": FAST, "worker_count": 7})
    after = client.get("/api/scenarios/demo").json()
    assert len(after["workers"]) == len(before["workers"])


def test_too_few_brigades_is_a_readable_error(client):
    response = client.post(
        "/api/plans", json={"scenario_id": "yugo-vostok", "params": FAST, "worker_count": 7}
    )
    assert response.status_code == 422
    assert "не меньше 9" in response.json()["detail"]


def test_reschedule_flag_passes_through_the_api(client):
    response = client.post(
        "/api/plans",
        json={"scenario_id": "demo", "params": {**FAST, "allow_reschedule": True}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["optimized"]["params"]["allow_reschedule"] is True
    assert body["optimized"]["metrics"]["rescheduled"] == 0, "первичный план окно не двигает"
