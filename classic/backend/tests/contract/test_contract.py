"""Контракт предметной области: одни и те же проверки для всех (docs/REFACTORING.md §6).

Эти тесты не знают ни одной области по имени. Они берут все, что нашло
ядро, и спрашивают с каждой одно и то же: описана ли она целиком, умеет ли
отвечать на вопросы ядра и строится ли по её сценариям допустимый план.

Новая область считается подключённой, когда эти тесты на ней зелёные.
"""

from __future__ import annotations

import pytest

from planner.core import registry, solver
from planner.core.domain import Constraint, Consumable
from planner.core.models import PlanParams
from planner.core.texts import Vocabulary, for_domain
from planner.core.validate import Geo, evaluate
from planner.infra import scenario_store as store
from tests.core.conftest import TOY

# Игрушечная область регистрируется только на время тестов ядра — здесь
# её добавляем явно, чтобы контракт проверялся и на ней.
DOMAINS = sorted({**registry.all_domains(), TOY.id: TOY}.items())
FAST = PlanParams(objective="min_distance", time_limit_s=3)


@pytest.fixture(scope="module")
def scenarios():
    return store.load_all()


@pytest.mark.parametrize("domain_id,domain", DOMAINS)
def test_domain_is_described_completely(domain_id, domain):
    assert domain.id == domain_id and domain.title
    assert issubclass(domain.job_model, object) and issubclass(domain.worker_model, object)

    for constraint in domain.constraints:
        assert isinstance(constraint, Constraint)
        assert constraint.code and constraint.title and constraint.missing
    for consumable in domain.consumables:
        assert isinstance(consumable, Consumable)
        assert consumable.kind and consumable.title

    assert domain.travel.profiles, "без профилей движения нечем считать время"
    for mode in domain.travel.profiles:
        assert domain.travel.title(mode), f"режиму {mode} нужно название для пользователя"

    codes = [c.code for c in domain.priority.classes]
    assert codes and len(codes) == len(set(codes)), "классы очерёдности должны быть различимы"
    assert all(c.drop_penalty > 0 for c in domain.priority.classes)

    assert isinstance(for_domain(domain).vocabulary, Vocabulary)


@pytest.mark.parametrize("domain_id,domain", DOMAINS)
def test_universal_worker_fits_any_job(domain_id, domain, scenarios):
    """На нём держится оценка «нужно ещё +N»: он обязан подходить всему."""
    own = [s for s in scenarios if s.domain == domain_id]
    if not own:
        pytest.skip(f"у области «{domain_id}» нет сохранённых сценариев")
    for scenario in own:
        worker = domain.universal_worker(scenario)
        assert worker.mode in domain.travel.profiles
        for job in scenario.jobs:
            for constraint in domain.constraints:
                assert constraint.reject(worker, job) is None, (
                    f"{domain_id}: универсал не проходит «{constraint.title}» по заданию {job.id}"
                )


@pytest.mark.parametrize("domain_id,domain", DOMAINS)
def test_answers_about_every_worker_and_job(domain_id, domain, scenarios):
    """Ограничения и расходники отвечают по любому сочетанию, не падая."""
    own = [s for s in scenarios if s.domain == domain_id]
    if not own:
        pytest.skip(f"у области «{domain_id}» нет сохранённых сценариев")
    scenario = own[0]
    for worker in scenario.workers[:3]:
        for job in scenario.jobs[:10]:
            for constraint in domain.constraints:
                if constraint.reject(worker, job) is None:
                    assert constraint.explain(worker, job), "пройденную проверку надо назвать"
            assert domain.priority.of(job) in domain.priority.classes
            for consumable in domain.consumables:
                assert consumable.demand(job) >= 0
                assert consumable.capacity(worker) >= 0


@pytest.mark.parametrize("domain_id,domain", DOMAINS)
def test_every_saved_scenario_gives_a_valid_plan(domain_id, domain, scenarios):
    own = [s for s in scenarios if s.domain == domain_id and s.workers]
    if not own:
        pytest.skip(f"у области «{domain_id}» нет сохранённых сценариев с исполнителями")
    for scenario in own:
        geo = Geo(scenario)
        plan = solver.plan(scenario, geo, FAST)
        _, violations = evaluate(geo, {r.worker_id: r.job_ids for r in plan.routes})
        assert not violations, f"{scenario.id}: {[v.text for v in violations[:3]]}"
        covered = set(plan.assignment) | {u.job_id for u in plan.unassigned}
        assert covered == {job.id for job in scenario.jobs}, "каждое задание либо в плане, либо объяснено"
