"""Контракт предметной области и её поиск (docs/REFACTORING.md §3).

Проверяем то, на чём держится вся затея: ядро находит плагин, не зная
о нём ничего, а плагин отвечает на вопросы ядра текстами своей предметной
области.
"""

from __future__ import annotations

import pytest

from planner.core import registry
from planner.core.domain import Constraint
from planner_beeline.models import Skill, Transport
from planner.core.domain import Break, PriorityClass
from planner.core.texts import Noun, Vocabulary
from planner.core.travel import INF, Segment, TravelPolicy, TravelProfile
from tests.beeline.conftest import make_job, make_worker


@pytest.fixture(scope="module")
def domain():
    return registry.get("beeline")



def test_registry_finds_the_plugin_without_importing_it():
    """Ядро не знает про билайн — оно обходит пакеты planner_* и спрашивает DOMAIN."""
    domains = registry.all_domains()
    assert "beeline" in domains
    assert domains["beeline"].title



def test_domain_declares_its_constraints(domain):
    assert domain.constraints, "без ограничений совместимости планировать нечего"
    for constraint in domain.constraints:
        assert isinstance(constraint, Constraint)
        assert constraint.code and constraint.title



def test_skill_constraint_speaks_the_language_of_the_domain(domain):
    skill_constraint = next(c for c in domain.constraints if c.code == "skill")
    worker = make_worker("E01", [Skill.LOCAL])
    ok = make_job("A", 1, Skill.LOCAL)
    wrong = make_job("B", 1, Skill.EMERGENCY)

    assert skill_constraint.reject(worker, ok) is None
    assert "не владеет навыком" in skill_constraint.reject(worker, wrong)
    assert "Локальные работы" in skill_constraint.explain(worker, ok)
    assert "ни у одного инженера" in skill_constraint.nobody(wrong, [worker])



def test_transport_constraint_only_bites_when_the_job_demands_it(domain):
    transport_constraint = next(c for c in domain.constraints if c.code == "transport")
    walker = make_worker("E01", [Skill.CONNECTION], Transport.FOOT)
    free = make_job("A", 1, Skill.CONNECTION)
    needs_car = make_job("B", 1, Skill.CONNECTION, required_transport=Transport.CAR)

    assert transport_constraint.reject(walker, free) is None
    assert "нужен транспорт" in transport_constraint.reject(walker, needs_car)
    assert "ограничения нет" in transport_constraint.explain(walker, free)
    assert "передвигаются так: пешком" in transport_constraint.nobody(needs_car, [walker])



def test_beeline_priority_reproduces_the_expert_order(domain):
    """Эксперты (п.15): авария → подключение → ремонт и дозаказ."""
    penalties = [c.drop_penalty for c in domain.priority.classes]
    assert penalties == sorted(penalties, reverse=True)
    assert [c.code for c in domain.priority.classes if c.asap] == ["emergency"]
