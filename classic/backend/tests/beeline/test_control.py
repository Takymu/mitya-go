"""Справочное сопоставление с фактическим ручным распределением (planner_beeline/reference.py)."""

from __future__ import annotations

import pytest

from planner.core import solver
from planner_beeline import reference as control
from planner.core.models import PlanParams
from planner_beeline.models import Transport
from planner.core.validate import Geo
from planner.infra import scenario_store as store
from planner_beeline.paths import SCENARIOS_DIR

REGIONS = ("vostok", "yugo-vostok", "yugocentr")


@pytest.fixture(scope="module")
def scenarios():
    data = {s.id: s for s in store.load_all(SCENARIOS_DIR)}
    if not data:
        pytest.skip("сценарии ещё не собраны")
    return data


@pytest.mark.parametrize("region", REGIONS)
def test_control_is_available_for_every_region(scenarios, region):
    assert control.has_control(scenarios[region])


def test_scenario_without_control_is_handled():
    from tests.beeline.conftest import make_worker, make_job, make_scenario

    scenario = make_scenario([make_job("A", 1)], [make_worker("E01")])
    assert not control.has_control(scenario)
    reference = control.build(scenario)
    assert reference.brigades == []
    assert reference.covered_jobs == 0
    assert "нет контрольного распределения" in reference.summary()


@pytest.mark.parametrize("region", REGIONS)
def test_brigades_match_the_control_file(scenarios, region):
    from planner_beeline.ingest import control_brigades

    reference = control.build(scenarios[region])
    assert reference.brigades == control_brigades(scenarios[region])
    assert reference.metrics.workers_used == len(reference.brigades)


@pytest.mark.parametrize("region", REGIONS)
def test_every_control_job_is_placed(scenarios, region):
    scenario = scenarios[region]
    reference = control.build(scenario)
    expected = sum(1 for o in scenario.jobs if o.attributes.get("control_engineer"))
    assert reference.covered_jobs == expected
    assigned = {stop.job_id for route in reference.plan.routes for stop in route.stops}
    assert len(assigned) == expected


def test_brigade_profiles_are_deliberately_generous(scenarios):
    """Нарушение, найденное при щедром профиле, тем более было в реальности."""
    scenario = scenarios["vostok"]
    reference = control.build(scenario)
    workers = control.brigade_workers(scenario, reference.brigades)
    for worker in workers:
        assert len(worker.skills) == 3
        assert worker.mode == Transport.CAR
        assert worker.available_from <= "06:00" or worker.available_from == "06:00"
        assert worker.available_to >= "23:00"


def test_manual_distribution_misses_windows(scenarios):
    """Факт не укладывается в собственные нормативы — постановщик это подтверждал."""
    total_late = sum(control.build(scenarios[r]).late_starts for r in REGIONS)
    assert total_late > 0


@pytest.mark.parametrize("region", REGIONS)
def test_our_plan_never_misses_a_window(scenarios, region):
    """В отличие от факта, наш план не нарушает окон ни разу."""
    scenario = scenarios[region]
    geo = Geo(scenario)
    plan = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=4))
    jobs = scenario.jobs_by_id
    for route in plan.routes:
        for stop in route.stops:
            job = jobs[stop.job_id]
            assert job.window_start <= stop.start <= job.window_end


@pytest.mark.parametrize("region", ["vostok", "yugocentr"])
def test_compact_regions_beat_the_manual_plan_on_mileage(scenarios, region):
    """На компактных московских участках маршруты короче фактических."""
    scenario = scenarios[region]
    geo = Geo(scenario)
    ours = solver.plan(scenario, geo, PlanParams(time_limit_s=20))
    reference = control.build(scenario)
    assert ours.metrics.distance_per_job_km < reference.metrics.distance_per_job_km


def test_yugo_vostok_pays_for_stricter_constraints(scenarios):
    """На Юго-Востоке мы проигрываем факту по километрам — и это осознанная цена.

    Наша модель строже фактического распределения сразу в трёх местах:
    запас оборудования ограничен утренней выдачей (эксперты, п.4), аварии
    возникают в течение дня и требуют отклонения от маршрута (п.5), а окно,
    обещанное клиенту, не нарушается ни разу. Ручное распределение этих
    ограничений не соблюдало: только нарушений окна там десяток.

    Тест фиксирует и проигрыш, и его величину: если разрыв вырастет
    существенно, это будет означать, что сломался оптимизатор, а не что
    ограничения дорого стоят.
    """
    scenario = scenarios["yugo-vostok"]
    geo = Geo(scenario)
    ours = solver.plan(scenario, geo, PlanParams(time_limit_s=25))
    reference = control.build(scenario)

    assert reference.late_starts >= 5, "факт нарушает окна, мы — нет"
    jobs = scenario.jobs_by_id
    for route in ours.routes:
        for stop in route.stops:
            assert stop.start <= jobs[stop.job_id].window_end

    served = set(ours.assignment)
    fact_km = sum(
        stop.travel_km
        for route in reference.plan.routes
        for stop in route.stops
        if stop.job_id in served
    )
    overhead = ours.metrics.distance_total_km / max(fact_km, 1e-6)
    assert overhead < 1.3, (
        f"на тех же заявках мы проезжаем в {overhead:.2f} раза больше факта — "
        "допустимая плата за ограничения не должна превышать треть"
    )


def test_our_plan_breaks_no_windows_unlike_the_manual_one(scenarios):
    scenario = scenarios["yugo-vostok"]
    geo = Geo(scenario)
    ours = solver.plan(scenario, geo, PlanParams(objective="min_workers", time_limit_s=6))
    jobs = scenario.jobs_by_id
    for route in ours.routes:
        for stop in route.stops:
            assert stop.start <= jobs[stop.job_id].window_end


def test_comparison_rows_are_limited_to_comparable_metrics(scenarios):
    scenario = scenarios["vostok"]
    reference = control.build(scenario)
    ours = solver.plan(scenario, Geo(scenario), PlanParams(time_limit_s=3))
    rows = control.comparison_rows(ours.metrics, reference.metrics)
    assert [title for title, _, _ in rows] == [
        "Задействовано исполнителей",
        "Суммарный пробег, км",
        "Пробег на заявку, км",
    ]


def test_control_does_not_leak_into_optimization():
    """Контроль нигде не влияет на расчёт: в солвере его не должно быть упомянуто."""
    import inspect

    from planner.core import baseline, metrics, reasons

    for module in (solver, baseline, metrics, reasons):
        source = inspect.getsource(module)
        assert "control_engineer" not in source, module.__name__
        assert "control.build" not in source, module.__name__


def test_summary_is_readable(scenarios):
    text = control.build(scenarios["yugo-vostok"]).summary()
    assert "бригад" in text
    assert "км" in text
    for jargon in ("None", "Violation", "Metrics"):
        assert jargon not in text
